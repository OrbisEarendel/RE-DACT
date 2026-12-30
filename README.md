<div align="center">

<img src="RE-DACT_logo.png" width="800" alt="RE-DACT Logo">

# RE-DACT

### Privacy-Preserving, In-Memory Document Sanitization

An offline, gradational de-identification engine for plaintext, tabular datasets, images, and PDFs.<br>
Zero cloud dependencies · In-memory processing · Real-time level slider · Tamper-evident audit trail.

**[Overview](#overview)** &nbsp;·&nbsp;
**[Ecosystem](#the-ecosystem)** &nbsp;·&nbsp;
**[Legal Grounding](#legal-grounding--pii-taxonomy)** &nbsp;·&nbsp;
**[Architecture](#architecture--pipeline)** &nbsp;·&nbsp;
**[Redaction Levels](#redaction-levels-l1--l4)** &nbsp;·&nbsp;
**[Visual PII](#visual-pii-detection-photos--qr-codes)** &nbsp;·&nbsp;
**[Format Adapters](#format-adapters)** &nbsp;·&nbsp;
**[Web Application](#web-application--gui)** &nbsp;·&nbsp;
**[Quickstart](#quickstart)** &nbsp;·&nbsp;
**[Security & Privacy](#security--privacy)** &nbsp;·&nbsp;
**[Evaluation](#evaluation--benchmark)** &nbsp;·&nbsp;
**[The Mark](#the-mark)**

<p>
  <a href="#quickstart"><img alt="Python 3.12" src="https://img.shields.io/badge/PYTHON-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white"></a>
  <a href="#security--privacy"><img alt="Offline First" src="https://img.shields.io/badge/RUNTIME-100%25%20OFFLINE-00F0FF?style=for-the-badge&labelColor=0C1213"></a>
  <a href="#security--privacy"><img alt="Zero Cloud APIs" src="https://img.shields.io/badge/CLOUD%20APIS-ZERO-80D4DC?style=for-the-badge&labelColor=0C1213"></a>
  <a href="#legal-grounding--pii-taxonomy"><img alt="DPDP Act 2023" src="https://img.shields.io/badge/COMPLIANCE-DPDP%20ACT%202023%20%7C%20IT%20RULES%202011-80CBC4?style=for-the-badge&labelColor=0C1213"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/badge/LICENSE-MIT-80CBC4?style=for-the-badge&labelColor=0C1213"></a>
</p>
<p>
  <img alt="OCR" src="https://img.shields.io/badge/OCR-PADDLEOCR-80CBC4?style=for-the-badge&labelColor=0C1213">
  <img alt="NER" src="https://img.shields.io/badge/NER-GLiNER%20PII-B7C7EA?style=for-the-badge&labelColor=0C1213">
  <img alt="Visual PII" src="https://img.shields.io/badge/VISUAL%20PII-OPENCV%20HAAR%20%26%20QR-FF9800?style=for-the-badge&labelColor=0C1213">
  <img alt="PDF" src="https://img.shields.io/badge/PDF-PYMUPDF%20TRUE%20REDACTION-FF6F00?style=for-the-badge&labelColor=0C1213">
  <a href="#web-application--gui"><img alt="Web Server" src="https://img.shields.io/badge/UI-BUILTIN%20HTTP%20APP-4CAF50?style=for-the-badge&labelColor=0C1213"></a>
  <img alt="Audit" src="https://img.shields.io/badge/AUDIT-HMAC--SHA256-green?style=for-the-badge&labelColor=0C1213">
</p>

</div>

## Overview

RE-DACT processes documents using local NLP, identifier rules, checksums and computer vision. Choose a level from light masking through synthetic replacement. Image and PDF paths cover or remove selected regions. The app rescans outputs and reports what it detects.

Built for **CONVERGE '26** (Blockchain & Cybersecurity Track) by team **StrangerStrings**.

---

## The Ecosystem

<table>
<tr>
<th width="33%">Ingestion & Detection</th>
<th width="33%">Policy & Transform</th>
<th width="33%">Adapters & Verification</th>
</tr>
<tr valign="top">
<td>

* **Content Gate**: Real MIME inspection, size caps, and decompression bomb guards
* **Dual-Path Routing**: Native-first extraction for digital text; PaddleOCR for scans/images
* **Regex + Checksum**: Verhoeff checksum for 12-digit Aadhaar; Luhn algorithm for cards; PAN, Passport, Voter ID, Driving License, Vehicle Reg, IFSC, Phone, Email
* **Zero-Shot NER**: Local GLiNER (`urchade/gliner_multi_pii-v1`) for names, orgs, and locations
* **Visual PII Detection**: Offline OpenCV Haar cascade for face portraits; QRCodeDetector for biometric QR codes
* **Context Engine**: Cue words ("Dr.", "Patient:", "A/c"), form labels, and mention propagation
* **Span Store**: Format-agnostic in-memory span index

</td>
<td>

* **Legal Grounding**: Entity taxonomy mapped to India's DPDP Act 2023 & IT Rules 2011
* **L1 (Light)**: Masking direct identifiers (`[PERSON]`, `XXXX XXXX 1234`, `[PHOTO]`, `[QR]`)
* **L2 (Medium)**: Generalizing quasi-identifiers (age ranges, minor flags, month/year dates, salary brackets)
* **L3 (Strong)**: Consistent pseudonymization (HMAC-seeded `Faker` stand-ins across session)
* **L4 (Synthetic)**: Realistic entity synthesis & perturbed values
* **Policy Presets**: Configurable entity-level checkboxes and legal compliance profiles
* **In-Memory Mappings**: Ephemeral real-to-fake translation discarded after session

</td>
<td>

| Input | Output behavior |
|---|---|
| TXT and LOG | Redacts character spans and preserves supported encodings and line breaks. |
| CSV, TSV and JSON | Parses data fields and preserves delimiters or JSON structure. A changed numeric identifier can become text. |
| XLSX | Rebuilds supported cells, styles, sheet layout and simple local formulas. Embedded opaque PNG and JPEG pictures are redacted and rescanned. Picture anchors are retained and pictures are exported as PNG. Unsupported workbook media is rejected. |
| PNG and JPEG | Redacts detected regions and exports PNG. |
| PDF | Removes selected page content and strips metadata, bookmarks, annotations and form fields. |
| MP4 | When compatible FFmpeg tools are present, scans supported short clips and exports silent MP4. |

## Local web application

Run `python server.py` and open `http://127.0.0.1:8000/`. Select files, choose a privacy level and submit the batch. The results show the status of each file and offer separate output and report downloads. Clearing a job removes server-side results.

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | Cached model status and supported formats |
| `POST /api/jobs` | Submit a multipart batch |
| `GET /api/jobs/:id` | Progress and per-file scan results |
| `GET /api/jobs/:id/file/:idx` | Download output for a stable file ID |
| `GET /api/jobs/:id/report/:idx` | Download its report |
| `DELETE /api/jobs/:id` | Cancel or clear the job |

## Output verification and reports

RE-DACT scans the exported bytes again. Text and tables are decoded or parsed. PDF pages, images and supported video frames are checked using extraction and OCR where applicable. PDF and image processing can make one additional pass for detections inside the selected categories, then scan the result again.

Reports contain input and output SHA-256 hashes, the selected level, category counts and residual detections. With `REDACT_HMAC_KEY` configured, the report also contains an HMAC-SHA256 signature. Without a key the report is marked unsigned. A successful rescan means the detectors found no residual matches in the content they inspected. Review outputs before sharing sensitive documents. Retained categories and realistic replacement values may appear in residual counts.

The web results offer separate file and report downloads. Scanning errors stop that output from being released.

---

## Quickstart

### Prerequisites
* **OS**: Linux (Arch/CachyOS, Ubuntu, Debian), macOS, or Windows
* **Python**: **3.12** *(Python 3.14 breaks ML wheels)*
* **Environment Manager**: [uv](https://github.com/astral-sh/uv) (recommended) or standard virtualenv

### 1. Installation

```fish
# Clone the repository
git clone https://github.com/OrbisEarendel/RE-DACT.git redact && cd redact

# Create virtual environment with Python 3.12
uv venv --python 3.12
source .venv/bin/activate.fish   # Bash/Zsh: source .venv/bin/activate | Windows: .venv\Scripts\activate

# Install PyTorch CPU build
uv pip install torch==2.9.1+cpu --index-url https://download.pytorch.org/whl/cpu

# Install dependencies
uv pip install -r requirements.txt

# Configure environment
cp .env.example .env

# Download models locally (one-time setup, requires internet)
python scripts/download_models.py
```

### 2. Configuration (`.env`)

Generate a deployment signing key:
```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Edit your `.env` file:
```env
# Cryptographic signing key for verification reports
REDACT_HMAC_KEY=your_generated_64_character_hex_key_here

# Runtime limits
REDACT_MAX_FILE_MB=25
REDACT_ALLOWED_EXT=txt,log,csv,tsv,json,xlsx,png,jpg,jpeg,pdf,mp4

# Offline processing uses setup-time model caches
REDACT_OFFLINE=1
REDACT_LOG_LEVEL=INFO
```

### 3. Launch the Application

#### Official Web Dashboard (Fast Built-in Server)
```bash
python server.py 8000
```
Open **`http://127.0.0.1:8000/`** in your browser to access the full interactive interface with drag-and-drop processing, level and category selection, and optional excerpts for text files.

#### CLI Command Line
```bash
# Redact a sample file at Level 1 (Light Masking)
python -m app.cli samples/test.txt --level 1

# Redact an image with PaddleOCR at Level 3 (Pseudonymization)
python -m app.cli samples/id_card.png --level 3
```

### 4. Run Test Suite
```bash
pytest -q
```
Runs the full suite of unit and integration tests across checksums, regex identifiers, GLiNER NER, visual PII classifiers, context rules, policy filtering, format writers, and transform levels.

---

## Security & Privacy

- Model downloads happen during setup. The web job worker blocks Python outbound sockets, and model loaders use local caches.
- The web server uses a bounded background worker on Linux and expires completed jobs. Downloaded files are under the user's control.
- Pseudonym mappings live in a job's memory. Use synthetic input for evaluation and demos.
- Container settings request read-only filesystems, dropped capabilities, an unprivileged user and an internal network. See the implementation status for validation results.

## Evaluation & Benchmark

Run the annotated dummy benchmark or the bundled synthetic PDF evaluation.

```fish
python eval/run_eval.py --dataset dummy --detector both
python eval/run_eval.py --dataset pdf-easy --detector both
```

For the optional Presidio comparison, use a separate evaluation environment with `presidio-analyzer` and `en_core_web_lg`, then pass `--presidio`. The dummy set uses typed spans. The bundled PDFs use normalized-value matches. See [the evaluation guide](docs/EVALUATION.md) for scoring and results.

---

## The Mark

<picture>
  <img src="RE-DACT_logo.png" width="96" align="left" alt="The RE-DACT Mark" style="margin-right: 20px;">
</picture>

The **RE-DACT** logo represents the balance between privacy protection and structural integrity: a cryptographic lock intertwined with clean document lines and a precision shielding aperture. The deep blue and cyan accents signify trust, offline containerization, and verifiable data security.

<br clear="left">

---

## Team

Developed with pride for **CONVERGE '26** by **StrangerStrings**:
* **Track**: Blockchain & Cybersecurity (Software)
* **Goal**: Deliver a verifiable, containerized proof of concept that proves de-identification can be fast, offline, and gradational.

---

## License

This project is licensed under the **MIT License** — see the [LICENSE](LICENSE) file for details. Built using [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR), [GLiNER](https://github.com/urchade/GLiNER), [OpenCV](https://opencv.org/), [PyMuPDF](https://github.com/pymupdf/PyMuPDF), and Python stdlib.
