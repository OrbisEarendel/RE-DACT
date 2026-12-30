"""Private, in-memory replacement state. Discard the mapping at the end of a job."""
from __future__ import annotations

import hmac
import re
import secrets
from collections.abc import Iterable

from faker import Faker

from redact.detect.regex_rules import normalize
from . import fakers


def _normal(value: str) -> str:
    value = " ".join(normalize(value).casefold().split())
    if re.fullmatch(r"[+0-9][0-9 ()-]+", value):
        digits = re.sub(r"\D", "", value)
        if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
            return digits[2:]
        return digits
    return value


class _Session:
    """Only fingerprints of source values are retained for reuse and collision checks."""

    def __init__(self):
        self.key = secrets.token_bytes(32)
        self.originals: set[bytes] = set()
        self.generated: set[bytes] = set()
        self.aliases: dict[tuple[str, bytes], str] = {}
        self.fake = Faker("en_IN")
        self.fake.seed_instance(int.from_bytes(self.key))

    def fingerprint(self, value: str) -> bytes:
        return hmac.digest(self.key, _normal(value).encode(), "sha256")

    def replace(self, kind: str, value: str, level: int) -> str:
        identity = (kind, self.fingerprint(value))
        if level == 3 and identity in self.aliases:
            return self.aliases[identity]

        # Prefer a distinct value. Bounded categories such as blood group can
        # run out of unused alternatives, but an original is never eligible.
        candidate = "[REDACTED]"
        for _ in range(32):
            draw = fakers.generate(self.fake, kind)
            digest = self.fingerprint(draw)
            if digest in self.originals or any(
                self.fingerprint(part) in self.originals for part in draw.split() if len(part) > 3
            ):
                continue
            candidate = draw
            if digest not in self.generated:
                self.generated.add(digest)
                break
        if level == 3:
            self.aliases[identity] = candidate
        return candidate


def _session(mapping: dict) -> _Session:
    if _Session not in mapping:
        mapping[_Session] = _Session()
    return mapping[_Session]


def reserve_originals(mapping: dict, values: Iterable[str]) -> None:
    """Reserve every detected value before processing a multi-cell or multi-file job."""
    session = _session(mapping)
    for value in values:
        digest = session.fingerprint(value)
        if digest in session.generated:
            # An unreserved later input coincides with an already issued value.
            # Invalidate this job rather than silently returning a real identifier.
            raise ValueError("Original collides with an issued replacement")
        session.originals.add(digest)


def is_generated(mapping: dict, value: str) -> bool:
    """True for an entire normalized synthetic value issued in this job."""
    session = mapping.get(_Session)
    return session is not None and session.fingerprint(value) in session.generated
