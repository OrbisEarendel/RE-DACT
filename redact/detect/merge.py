"""RE-DACT entity overlap merger.

Conforms to AGENTS.md section 5:
    def merge(ents: list[Entity]) -> list[Entity]: ...
    # higher score wins, then longer span; no overlaps out
"""

from __future__ import annotations

from collections.abc import Iterator
from math import isnan

from redact.entity import Entity


def _overlap_groups(ents: list[Entity]) -> Iterator[list[Entity]]:
    """Yield independent groups of overlapping spans in document order."""
    # Preserve the original candidate order for spans or scores that break grouping.
    if any(e.start >= e.end or isnan(e.score) for e in ents):
        yield ents
        return

    group: list[Entity] = []
    for e in sorted(ents, key=lambda e: e.start):
        if not group or e.start >= group_end:
            if group:
                yield group
            group, group_end = [e], e.end
        else:
            group.append(e)
            group_end = max(group_end, e.end)
    if group:
        yield group


def _overlaps(e1: Entity, e2: Entity) -> bool:
    """Return True if two entity spans overlap (i.e. share at least one character)."""
    return max(e1.start, e2.start) < min(e1.end, e2.end)


def merge(ents: list[Entity]) -> list[Entity]:
    """Resolve overlapping entity spans.

    Rules (AGENTS.md section 5 & 7):
      1. Higher score wins.
      2. If scores are tied, longer span wins.
      3. No overlapping entities in the returned list.
      4. Returned entities are ordered by start character offset.
    """
    accepted: list[Entity] = []
    for group in _overlap_groups(ents):
        if len(group) == 1:
            accepted.extend(group)
            continue
        candidates = sorted(group, key=lambda e: (-e.score, -(e.end - e.start), e.start))
        kept: list[Entity] = []
        for cand in candidates:
            if not any(_overlaps(cand, acc) for acc in kept):
                kept.append(cand)
        accepted.extend(sorted(kept, key=lambda e: (e.start, e.end)))
    return accepted
