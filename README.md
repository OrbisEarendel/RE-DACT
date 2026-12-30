<img src="RE-DACT_logo.png" width="168" alt="RE-DACT">

# RE-DACT

**Local document redaction with four levels and a report for every successful export.**

RE-DACT detects sensitive information in text, spreadsheets, PDFs, images, and supported short videos. Run it in a local browser or from the terminal. Models are downloaded during setup and used locally for processing.

[Get started](docs/GETTING_STARTED.md) · [Try all four levels](docs/GETTING_STARTED.md#try-all-four-levels) · [Read the evaluation](docs/EVALUATION.md)

## Quick start

From the repository root, with Python 3.12 and [uv](https://docs.astral.sh/uv/) installed:

```bash
uv venv --python 3.12
source .venv/bin/activate
uv pip install torch==2.9.1+cpu --index-url https://download.pytorch.org/whl/cpu
uv pip install -r requirements.txt
python scripts/download_models.py
python server.py
```

Open `http://127.0.0.1:8000/`, upload a synthetic file, and download the result and its report. For the Codex cloud workspace, Docker, or CLI usage, see the [setup guide](docs/GETTING_STARTED.md).

## Four levels

| Level | What happens to selected text and table values |
| --- | --- |
| **L1 · Light** | Masks direct identifiers. An email becomes `[EMAIL]`. |
| **L2 · Medium** | Also generalizes eligible details. Age `34` can become `30s`. |
| **L3 · Strong** | Reuses a pseudonym for repeated values of the same type within a job. |
| **L4 · Synthetic** | Generates a synthetic replacement independently for each selected occurrence. |

Level 4 also inserts synthetic text into PDFs when it fits the original redaction area. Other selected regions are removed or covered. The app scans each export and reports remaining detections. A zero count reflects what the scan detected. Review the file before sharing.

## Supported formats

| Input | Output |
| --- | --- |
| TXT, LOG, CSV, TSV, JSON | Updated text or structured data |
| XLSX | Supported workbook structure, simple formulas, and opaque embedded PNG and JPEG pictures |
| PNG, JPEG | PNG with selected regions covered |
| PDF | PDF with selected content removed and auxiliary metadata stripped |
| MP4 | Short, silent MP4 on Linux with compatible FFmpeg tools |

## Documentation

- [Getting started](docs/GETTING_STARTED.md) — install, run, and try a synthetic file
- [Architecture](docs/ARCHITECTURE.md) — detection, format handling, and output scans
- [System documentation](docs/RE-DACT%20System%20Documentation.md) — data retention and report verification
- [Developer guide](docs/DEVELOPER_GUIDE.md) — API, configuration, and contribution workflow
- [Evaluation](docs/EVALUATION.md) and [implementation status](docs/IMPLEMENTATION_STATUS.md) — benchmark results and verified behavior

Developed by team **StrangerStrings**.
