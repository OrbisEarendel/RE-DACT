# RE-DACT implementation status

| Workflow | Current behavior |
|---|---|
| Text | Local regex and GLiNER detection. Four levels provide masking, generalization, repeated pseudonyms within a job and independent synthetic replacements. |
| CSV, TSV and JSON | Recognizes known field labels and changes values within the format. Changing a numeric identifier can produce a string. |
| XLSX | Rebuilds supported in-memory workbooks with numeric and date handling, basic styles and simple local formulas. Processes embedded opaque PNG and JPEG pictures through the image pipeline and rescans the pictures from the final workbook. Preserves picture anchors and rejects unsupported media and formulas. |
| Images and PDF | Local PaddleOCR and visual detection, opaque region removal, optional labels and output rescans. PDF output drops metadata and interactive objects. |
| Video | Short, silent MP4 export when compatible FFmpeg tools are available on Linux. Each frame is processed and checked again after encoding. |
| Browser | Python HTTP server and local HTML UI. Supports categories, job-scoped text corrections, optional text excerpts by level, individual output and report downloads, and clearing jobs. |
| Verification | Reopens final outputs and reports detections. Reports include SHA-256 hashes and use HMAC when a deployment key is configured. |
| Evaluation | Scores annotated synthetic text and normalized values from bundled synthetic PDFs. Presidio runs in a separate optional evaluation environment. |

Media levels determine which categories to cover or remove. For text, plausible synthetic values may still be detected by a rescan. Review any residual report and inspect the output before sharing. Model caches and representative synthetic files should be tested on the demo machine. See the [evaluation guide](EVALUATION.md) for benchmark methodology.

## Verified in the cloud development environment

- Full regression suite on Python 3.12 with both models cached. 676 passed with three dependency warnings.
- Live Chromium job with a failed PDF and successful text files. Verified the surviving output and report, optional text excerpts and deletion of job results.
- Synthetic OCR and PDF pipeline tests with real model weights. Media unit tests also verify final serialized image and video output.
- Clean local container build and synthetic text, OCR and PDF checks under a non-root user, read-only filesystem and disabled network.

Embedded workbook regression verified redaction with cached models, exact pixels for an unrelated picture, placement on visible and hidden sheets, and preservation of a local SUM formula. A workbook is withheld when a picture cannot be verified or still contains detected entities in scope.
