# RE-DACT developer guide

Read the [team and agent rules](../AGENTS.md) before changing code. Keep fixtures synthetic. Discuss shared API or type changes with the team and obtain approval before adding dependencies.

## Find the code

| Concern | Code |
|---|---|
| Browser and HTTP batch processing | `ui/index_v2.html`, `server.py` |
| CLI redaction and report verification | `app/cli.py` |
| Shared execution, validation and caches | `redact/pipeline.py`, `redact/gate.py`, `redact/runtime.py` |
| Shared types, extraction and position maps | `redact/entity.py`, `redact/extract/` |
| Rules, GLiNER, visual detection and overlap resolution | `redact/detect/` |
| Category levels, corrections and text replacement | `redact/policy/`, `redact/feedback.py`, `redact/transform/` |
| Structured tables, workbooks and pictures | `redact/datasets.py`, `redact/workbook.py`, `redact/workbook_images.py` |
| Media output and report verification | `redact/media.py`, `redact/writers/`, `redact/verify/` |
| Model setup and evaluation | `scripts/download_models.py`, `eval/` |

## HTTP interface

The app binds to loopback by default. Use it locally or through a managed private preview. The handler expects a trusted local client and job IDs, so exposing it directly would make document jobs reachable by other network users.

| Route | Contract |
|---|---|
| `GET /` | Active browser interface |
| `GET /api/health` | Cache readiness, supported formats, category levels and job TTL |
| `POST /api/jobs` | Multipart upload with a repeated `files` field and optional JSON `options` field. Returns HTTP 202 and a job ID on success |
| `GET /api/jobs/{id}` | Batch progress and individual results, each with a stable zero-based file ID |
| `GET /api/jobs/{id}/file/{index}` | Serialized result for that successful file |
| `GET /api/jobs/{id}/report/{index}` | Report for the corresponding result |
| `POST /api/jobs/{id}/save` | Explicit server-side export of completed outputs and reports |
| `DELETE /api/jobs/{id}` | Stop or clear the job and remove its stored results |

Options are `level` (1–4), `enabled_types` (canonical labels), `annotate` (covered media labels), `preview` (opt-in text excerpts), and `rules` (job-scoped text and table corrections). A rule has `value` and `type`. Its category must be enabled at the selected level. Use `IGNORE` for an exact detected span. Submit images, PDFs, and video in a separate batch when using `rules`. Media files fail when the batch includes any correction rules. Unavailable results return 404. Unsupported, failed and successful files can coexist in one batch. Associate downloads by file ID.

## Configuration

Python 3.12, the CPU PyTorch version and local setup commands are in [Getting started](GETTING_STARTED.md). Runtime model assets are read from the cache selected by Hugging Face and `PADDLE_PDX_CACHE_HOME`. The model downloader is the setup-time network entry point. Health checks inspect local assets. Real inference tests are still needed.

| Setting | Effect |
|---|---|
| `REDACT_HMAC_KEY` | Signs reports when nonempty. Keep signing keys outside Git. |
| `REDACT_MAX_FILE_MB` | Input limit, default 25 MiB. The HTTP handler also limits the batch. |
| `REDACT_ALLOWED_EXT` | Allowed filename extensions, intersected with supported formats in the web app. |
| `REDACT_JOB_TTL` | Completed job retention in seconds, default 900. |
| `REDACT_LOG_LEVEL` | Server diagnostic logging level. |
| `REDACT_BIND` | Bind address from the process environment, default `127.0.0.1`. |
| `REDACT_OUTPUT_DIR` | Process environment override for explicit server-side exports. |

Copy `.env.example` to an ignored `.env` if needed. Explicit environment values take precedence over the loader. Local model loading and the processing worker's Python network guard are applied without relying on a mode toggle.

## Make and verify a change

- For a detector, cover a positive case, a near miss and a messy context. Keep offsets into the original text and measure before and after on the same annotated inputs.
- For a transformer, test offsets, job-scoped L3 consistency, independent L4 occurrences and avoidance of collisions with known originals.
- For an adapter, test the real exported bytes. Reopen the file, check that selected originals are removed, verify non-sensitive structure, and exercise unsupported input and failed scan paths.
- For HTTP and browser changes, test a mixed-success batch and verify file/report IDs, clear-job behavior, and upload limits.
- Run relevant tests first, then run `pytest -q` with both model caches ready before merging. Follow [evaluation guidance](EVALUATION.md) for detector comparisons.

Keep PRs small and preserve `master` as a runnable branch. Follow the team review workflow in [AGENTS.md](../AGENTS.md). For the demo, rehearse offline with synthetic files on the actual machine.
