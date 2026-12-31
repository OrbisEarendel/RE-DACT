# RE-DACT implementation status

| Workflow | Current behavior |
|---|---|
| Text | Local regex and GLiNER detection. Four levels provide masking, generalization, repeated pseudonyms within a job and independent synthetic replacements. |
| CSV, TSV and JSON | Recognizes known field labels and changes values within the format. Changing a numeric identifier can produce a string. |
| XLSX | Rebuilds supported in-memory workbooks with numeric and date handling, basic styles and simple local formulas. Processes embedded opaque rectangular PNG and JPEG pictures through the image pipeline and rescans the pictures from the final workbook. Preserves picture anchors and supported placement geometry. Rejects cropping, rotation, flips, unsupported effects, and unsupported formulas. |
| Images and PDF | Local PaddleOCR and visual detection, opaque region removal, optional labels and output rescans. PDFs drop metadata and interactive objects. Level 4 PDF text can be replaced in place after removal when the synthetic value fits. Nearly page-sized hits withhold the PDF export. |
| Video | Short, silent MP4 export when compatible FFmpeg tools are available on Linux. Each frame is processed and checked again after encoding. |
| Browser | Python HTTP server and local HTML UI. Supports categories, job-scoped text corrections, optional text excerpts by level, individual output and report downloads, and clearing jobs. |
| Verification | Reopens final outputs and reports detections. Reports include SHA-256 hashes and use HMAC when a deployment key is configured. |
| Evaluation | Scores annotated synthetic text and normalized values from an optional local synthetic PDF dataset. Presidio runs in a separate optional evaluation environment. |

Media levels determine which categories to cover or remove. For text, plausible synthetic values may still be detected by a rescan. Review any residual report and inspect the output before sharing. Model caches and representative synthetic files should be tested on the demo machine. See the [evaluation guide](EVALUATION.md) for benchmark methodology.

## Verified in the cloud development environment

- Full regression suite on Python 3.12 with both models cached. The PDF and marks-card follow-up passed 739 tests with three dependency warnings. The earlier tree merged upstream passed 683 tests.
- Live Chromium job with a failed PDF and successful text files. Verified the surviving output and report, optional text excerpts and deletion of job results.
- Synthetic OCR and PDF pipeline tests with real model weights. Media unit tests also verify final serialized image and video output.
- Cached-model checks verified a Level 4 synthetic replacement in a scanned PDF and Level 3 removal of names and a roll number from a synthetic marks card. A separate Level 4 HTTP check verified the upload, isolated worker, reopened export and report hash.
- A local container build passed synthetic text, OCR and PDF checks under a non-root user, read-only filesystem and disabled network. A later smoke test used a refreshed app layer over that image to verify embedded Excel redaction and server saves on an internal network. The signed report and workbook survived container recreation. The current Compose defaults served the app page and health endpoint through a loopback port. Internal networking remains optional.

Embedded workbook regression verified redaction with cached models, exact pixels for an unrelated picture, placement on visible and hidden sheets, and preservation of a local SUM formula. A workbook is withheld when a picture cannot be verified or still contains detected entities in scope.

OCR accepts a valid blank scan. It rejects incomplete results when recognized text cannot be matched to usable word or line geometry. The targeted OCR and workbook tests cover cached inference and a failed scan of a picture reopened from the exported workbook.
