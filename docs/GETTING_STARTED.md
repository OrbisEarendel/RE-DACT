# RE-DACT: Getting Started

## Overview

RE-DACT is an offline document de-identification tool that redacts/masks/anonymizes sensitive data from text, images, and PDFs. Set up the model caches once before running jobs offline.

## Quick Start (Local)

### Prerequisites

- Python **3.12** (3.14 breaks ML wheels)
- [uv](https://astral.sh/uv/) package manager
- Git

### Setup

```bash
# Clone and enter the project
git clone <repo-url> redact && cd redact

# Create and activate virtual environment (fish shell)
uv venv --python 3.12
source .venv/bin/activate.fish

# Install dependencies
uv pip install torch==2.9.1+cpu --index-url https://download.pytorch.org/whl/cpu
uv pip install -r requirements.txt

# Copy the value-free environment template and set a signing key locally if needed
cp .env.example .env

# Download models (one-time, needs internet)
python scripts/download_models.py

# Verify installation
pytest -q
```

### Run the application

```bash
python server.py
```

The UI will be available at `http://127.0.0.1:8000`.

## Architecture

RE-DACT is a linear pipeline (AGENTS.md §5):

```
input file
  -> io/ (gate: validate type + size, route by format)
  -> extract (text reader / table reader / OCR / PDF text / frames)
  -> NormalizedDoc  (text + position map)
  -> detect/ (regex+checksum, GLiNER, custom rules)  -> list[Entity]
  -> merge()  (resolve overlaps)
  -> policy/ (what is PII + level L1-L4)  -> list[Entity] to act on
  -> transform/ (mask / generalize / pseudonymize / synthesize)
  -> writers (text / dataset / image / pdf)
  -> verify/ (re-scan, report, HMAC signature, audit log)
  -> output file + report
```

## Modules

| Module | Purpose |
|--------|---------|
| `redact.entity` | Shared types `Entity`, `Word`, `NormalizedDoc` |
| `redact.gate` | File validation + routing (magic numbers, allowlist) |
| `redact.detect` | Regex+checksum, GLiNER NER, merge, visual PII |
| `redact.extract` | Text/OCR/PDF extraction (PaddleOCR standalone) |
| `redact.transform.levels.py` | L1/L2/L3/L4 text transformation |
| `redact.writers` | Image/PDF redaction writers |
| `redact.verify` | Rescan, signed reports, audit logs |
| `policy.policy` | PII level table + `select()` function |
| `eval/run_eval.py` | Precision/Recall/F1 evaluation harness |

## Testing and evaluation

```fish
pytest -q
python eval/run_eval.py --dataset dummy --detector both
```

See the [evaluation guide](EVALUATION.md) for dataset scoring and the optional Presidio comparison.

## Security

- No network calls at runtime (offline mode)
- Input processed in memory only
- No raw PII in logs (types/counts only)
- HMAC-signed reports via `verify/sign.py`
- Model weights downloaded once via `scripts/download_models.py`

## Constraints (AGENTS.md)

- Rule 1: No raw PII in logs/error messages/reports
- Rule 2: 100% offline at runtime
- Rule 3: No third-party APIs for processing data
- Rule 4: Input processed in memory only
- Rule 5: Per detector/transform tests with TP/near-miss/messy-context
- Rule 8: Every detector/transform ships with tests
- Rule 9: No new dependency without asking
- Rule 10: Do not claim a feature works until tests show it
## Container build behind a trusted proxy

Use the host's trusted CA bundle as a BuildKit secret if HTTPS package or model requests require the proxy CA. The bundle is mounted during the build steps.

```fish
docker build --secret id=build_ca,src=/etc/ssl/certs/ca-certificates.crt -t redact:local .
docker compose config --quiet
```
