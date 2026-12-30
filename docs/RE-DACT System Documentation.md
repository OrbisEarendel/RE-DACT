# RE-DACT system documentation

RE-DACT is a local document redaction tool. Its [setup guide](GETTING_STARTED.md) covers installation and a synthetic smoke test. The [architecture guide](ARCHITECTURE.md) maps the processing stages and format adapters.

## Data lifecycle

1. The HTTP server checks the declared batch size before reading the body. It accepts up to 20 files per job and replaces supplied filename stems with neutral names before processing. The shared gate validates recognized formats and limits. A reader can apply stricter format-specific limits.
2. Web jobs run in a spawned worker with a Python outbound socket guard. On Linux the worker also has resource limits. Model setup uses the network once to cache weights. Runtime GLiNER and PaddleOCR read those local assets.
3. Original bytes, detected spans and pseudonym state are used during the job. Mappings are discarded when the worker exits. Literal correction rules stay in the job. Optional text excerpts can contain unredacted values and remain in memory while the result is available.
4. The worker reopens each exported file and produces a report. Successful results remain available until the job is cleared or expires. The default completed job retention is 900 seconds. Explicit downloads and server-side exports persist wherever they were saved.

The app is intended for local or owner-only use. The default bind is loopback. Do not expose the HTTP handler directly as a public service. Job IDs identify results and the handler does not provide user authentication. Keep network assumptions, input limits and retention in mind when integrating it into a larger system.

## Policy behavior

| Level | How selected text changes |
|---|---|
| L1 | Masks direct identifiers with typed tokens or partial numeric masks. |
| L2 | Keeps L1 masking and generalizes selected quasi-identifiers. |
| L3 | Uses consistent pseudonyms for repeated compatible values in the same job. |
| L4 | Generates independent synthetic values across selected occurrences. Uses a mask where generation cannot safely supply a replacement. |

The level determines eligible categories. Category controls restrict that set. The policy follows the project's [taxonomy reference](../policy/refs/PII_LEGAL_REFERENCE.md) and does not establish legal compliance. PDFs use true content removal and can insert synthetic text at Level 4 into suitable regions after removal. Other PDF regions, standalone images, video frames and embedded workbook pictures use opaque coverage or removal.

A repeated synthetic email is a useful test. Reopen the L3 and L4 downloads and check whether both occurrences have the same replacement in L3 and different replacements in L4. The report can count synthetic values if the detector recognizes their format.

## Reports and verification

The report contains metadata, hashes and counts. It does not contain raw entity values.

| Field | Meaning |
|---|---|
| `input_hash`, `output_hash` | SHA-256 digests of source and final serialized bytes. |
| `level` | Requested integer level, 1–4. |
| `total_entities`, `entities_by_type` | Count of selected entities and breakdown by canonical category. |
| `residual_risk`, `residual_by_type` | Number and categories of detections in exported data, when recorded. A null count denotes an unchecked report. |
| `signature_status`, `signed_hash` | Signed status and HMAC-SHA256 signature when a key is configured. Unsigned reports have an empty signature. |
| `previous_chain_hash` | Optional reference to the preceding signed report within the batch. |

The signature authenticates report contents. It does not attest to detector completeness. Use the same HMAC key and verify the downloaded file against its report with `python -m app.cli <output-file> --verify <report.json>`. Keep the key private.

The rescan can detect intentionally retained categories, synthetic replacements and actual remaining sensitive values. Inspect the output before sharing. When a scan fails, the job withholds the affected output. An XLSX export is also withheld if a reopened embedded picture still has a detection in a selected category. Other residual findings are reported alongside the output where supported.

## Limits to include in a demo

- Fragmented addresses, mixed-layout OCR, banking context and Indic-language coverage depend on the input. Measure detection with annotated synthetic fixtures.
- Some forms, metadata and embedded elements are stripped. XLSX accepts a subset of workbook features and rejects unsupported formulas, media and drawings. Expect supported embedded pictures to be re-encoded as PNG.
- Short MP4 clips need compatible FFmpeg on Linux. Output drops audio and metadata. Video capability is reported by the health endpoint.
- Report verification, live model availability and accuracy are separate checks. Run a synthetic end-to-end test on the machine that will handle the actual workflow.

See [implementation status](IMPLEMENTATION_STATUS.md) for verification evidence and [evaluation](EVALUATION.md) for detection metrics.
