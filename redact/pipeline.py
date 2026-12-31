"""Shared, in-memory redaction path for HTTP and command-line jobs."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from itertools import chain
from pathlib import Path

from redact import datasets
from redact.detect import detect
from redact.entity import Entity
from redact.feedback import adjust, validate_rules
from redact.gate import Format, RoutePlan, UnsupportedFormat, route
from redact.policy import ALL_PII_TYPES, LEVEL_TABLE, select
from redact.transform import apply, reserve_originals
from redact.verify import build_report

TABLES = {"csv", "tsv", "json", "xlsx"}
SUPPORTED = TABLES | {"txt", "log", "png", "jpg", "jpeg", "pdf", "mp4"}


@dataclass
class Output:
    data: bytes
    ext: str
    report: dict
    previews: list[str] | None = None


@dataclass(repr=False)
class _PreparedInput:
    data: bytes
    ext: str
    plan: RoutePlan
    cache: dict[tuple[str, str], list[Entity]] | None = None
    uncorrected_text_hits: list[Entity] | None = None


def _active_correction(rule, level, enabled_types):
    kind = rule["type"]
    return kind == "IGNORE" or (
        LEVEL_TABLE.get(kind, 99) <= level and (enabled_types is None or kind in enabled_types)
    )


def _validate_corrections(rules, level, enabled_types):
    validate_rules(rules)
    if any(not _active_correction(rule, level, enabled_types) for rule in rules):
        raise ValueError("Choose a correction category enabled at the selected level")


def options_for(options: dict) -> dict:
    if not isinstance(options, dict):
        raise ValueError("Invalid job settings")
    level = options.get("level", 1)
    if type(level) is not int or not 1 <= level <= 4:
        raise ValueError("Choose a level between 1 and 4")
    enabled = options.get("enabled_types")
    if enabled is not None:
        if not isinstance(enabled, list) or not all(
            isinstance(t, str) and t in ALL_PII_TYPES for t in enabled
        ):
            raise ValueError("Invalid category selection")
        enabled = set(enabled)
    rules = options.get("rules", [])
    _validate_corrections(rules, level, enabled)
    return dict(level=level, enabled_types=enabled, annotate=options.get("annotate") is True,
                rules=rules, preview=options.get("preview") is True)


def _encode(text: str, data: bytes, encoding: str) -> bytes:
    if encoding in ("utf-16", "utf-32"):
        size = 2 if encoding == "utf-16" else 4
        order = "le" if data.startswith(b"\xff\xfe") else "be"
        return data[:size] + text.encode(f"{encoding}-{order}")
    return text.encode(encoding)


def _text_fields(data, ext, encoding, visit_image=None):
    if ext in TABLES:
        return datasets.values(data, ext, encoding, visit_image=visit_image)
    return [(data.decode(encoding), "")]


def _preview_mappings(level, preview):
    return {n: {} for n in (3, 4) if preview and n != level}


def _prepare(data, name, *, level, enabled_types, rules, mappings):
    if rules is not None:
        _validate_corrections(rules, level, enabled_types)
    ext = Path(name).suffix.lower().lstrip(".")
    if ext not in SUPPORTED:
        raise UnsupportedFormat("Unsupported file extension")
    plan = route(data, filename=name)
    if ext == "json" and plan.format != Format.JSON:
        raise UnsupportedFormat("Invalid JSON")
    if plan.format in (Format.IMAGE, Format.PDF, Format.VIDEO):
        if rules:
            raise UnsupportedFormat("Session corrections apply only to text and tables")
        if plan.format == Format.IMAGE and len(plan.routes) != 1:
            raise UnsupportedFormat("Multi-frame images are not supported")
        return _PreparedInput(data, ext, plan)

    # Source workbook reads validate the drawing inventory. Embedded images
    # undergo their own redaction and verification during export.
    ignore_picture = (lambda _data: None) if ext == "xlsx" else None
    cache = {}
    uncorrected_text_hits = None
    detected_values = set()
    for text, header in _text_fields(data, ext, plan.encoding or "utf-8", ignore_picture):
        if (text, header) in cache:
            continue
        kind = datasets.header_type(header)
        if kind and text.strip():
            # Whole-field typing takes precedence over a partial name or digit match.
            hits = [Entity(kind, 0, len(text), source="column")]
            # A lower-level identifier may still be embedded in a free-text field.
            if not select(hits, level, enabled_types):
                hits = detect(text) or hits
        else:
            hits = detect(text)
        if rules:
            # Ignored or covered spans still contain detected original values.
            detected_values.update(text[e.start:e.end] for e in hits)
            if ext not in TABLES:
                uncorrected_text_hits = hits
            hits = adjust(text, hits, rules)
        cache[text, header] = hits
    for mapping in mappings:
        originals = (text[e.start:e.end] for (text, _), hits in cache.items() for e in hits)
        reserve_originals(mapping, chain(detected_values, originals))
    return _PreparedInput(data, ext, plan, cache, uncorrected_text_hits)


def _text_output(prepared, level, enabled_types, rules, mapping, preview, preview_mappings, annotate):
    data, ext, cache = prepared.data, prepared.ext, prepared.cache
    encoding = prepared.plan.encoding or "utf-8"
    originals = {}
    selected = []

    def replace(text, header):
        chosen = select(cache[text, header], level, enabled_types)
        selected.extend(chosen)
        for e in chosen:
            originals[text[e.start:e.end]] = e.type
        return apply(text, chosen, level, mapping)

    image_count = 0

    def redact_picture(png):
        nonlocal image_count
        from redact.media import process as process_media
        result, operations, _ = process_media(png, "png", level, enabled_types, annotate)
        image_count += 1
        selected.extend(operations)
        # The clean input has no source metadata. Retain its exact visible
        # pixels if there was nothing to cover or remove.
        return result if operations else png

    previews = None
    if ext in TABLES:
        out = datasets.rewrite(data, ext, encoding, replace,
                               visit_image=redact_picture if ext == "xlsx" else None)
    else:
        text, _ = next(iter(cache))
        out = _encode(replace(text, ""), data, encoding)
        if preview:
            def excerpt(n):
                if n == level:
                    return out.decode(encoding)[:500]
                hits = cache[text, ""]
                if prepared.uncorrected_text_hits is not None:
                    active_rules = [r for r in rules if _active_correction(r, n, enabled_types)]
                    hits = adjust(text, prepared.uncorrected_text_hits, active_rules)
                return apply(text, select(hits, n, enabled_types), n, preview_mappings.get(n))[:500]

            previews = [excerpt(n) for n in range(1, 5)]

    # Parse *serialized* bytes again. Count even intentionally retained detector
    # hits and plausible synthetic identifiers. A report is not a privacy proof.
    residuals = []
    scanned_images = 0

    def scan_picture(png):
        nonlocal scanned_images
        from redact.media import scan_image
        hits = scan_image(png)
        if select(hits, level, enabled_types):
            raise ValueError("Sensitive content remains in a workbook picture")
        residuals.extend(hits)
        scanned_images += 1

    scan_value = lru_cache(maxsize=256)(detect) if ext in TABLES else detect
    for value, header in _text_fields(out, ext, encoding, scan_picture if ext == "xlsx" else None):
        hits = list(scan_value(value))
        if rules:
            # A user's ignore rule must not suppress a risk on reinspection.
            hits = adjust(value, hits, [r for r in rules if r["type"] != "IGNORE"])
        kind = datasets.header_type(header)
        if not hits and kind and (value, header) in cache:
            hits.append(Entity(kind, 0, len(value), source="column"))
        if not hits and value in originals:
            hits.append(Entity(originals[value], 0, len(value), source="original"))
        residuals.extend(hits)
    if scanned_images != image_count:
        raise ValueError("Could not verify every exported workbook picture")
    return out, selected, residuals, previews


def _process_prepared(prepared, *, level, enabled_types, annotate, rules, mapping,
                      preview, preview_mappings, previous_chain_hash) -> Output:
    data, ext, plan = prepared.data, prepared.ext, prepared.plan
    previews = None
    if prepared.cache is None:
        from redact.media import process as process_media
        out, selected, residuals = process_media(data, ext, level, enabled_types, annotate)
        if plan.format == Format.IMAGE:
            ext = "png"
    else:
        out, selected, residuals, previews = _text_output(
            prepared, level, enabled_types, rules or [], mapping, preview, preview_mappings, annotate,
        )
    if not out:
        raise ValueError("Output could not be serialized")
    report = build_report(data, out, level, selected, len(residuals),
                          previous_chain_hash=previous_chain_hash, residual_ents=residuals)
    return Output(out, ext, report, previews)


def process(data: bytes, name: str, *, level=1, enabled_types=None, annotate=False,
            rules=None, mapping=None, preview=False, previous_chain_hash=None) -> Output:
    mapping = {} if mapping is None else mapping
    preview_mappings = _preview_mappings(level, preview)
    prepared = _prepare(data, name, level=level, enabled_types=enabled_types, rules=rules,
                        mappings=(mapping, *preview_mappings.values()))
    return _process_prepared(prepared, level=level, enabled_types=enabled_types, annotate=annotate,
                             rules=rules, mapping=mapping, preview=preview,
                             preview_mappings=preview_mappings, previous_chain_hash=previous_chain_hash)
