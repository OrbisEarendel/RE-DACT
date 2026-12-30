# Evaluation guide

From the repository root with Python 3.12 dependencies and both model caches prepared, run:

```fish
pytest -q
python eval/run_eval.py --dataset dummy --detector both
```

The dummy set contains independently marked synthetic text spans. Strict scoring requires matching category and offsets. Relaxed scoring allows overlapping spans with the same category. The optional PDF split uses normalized value counts because its annotations contain values without typed spans. Do not compare PDF scores directly with typed span scores.

Use `--dataset` with a local JSON file for additional annotated text. Pass `--presidio` in a separate evaluation environment with access to the app's Python dependencies, Presidio Analyzer, and the English spaCy model `en_core_web_lg`. The English baseline does not use RE-DACT's custom identifier rules. For offline runs with recent tldextract, set `TLDEXTRACT_PUBLIC_SUFFIX_LIST_URLS` to the empty string and use a writable `TLDEXTRACT_CACHE` directory. This uses the packaged suffix data.

Both detectors receive the same scored texts. Neural model timing separates model setup and one unscored synthetic warm-up from warm detection and scoring. Run each benchmark in a fresh process to measure cold setup. The result also includes aggregate detection counts and, for typed spans, per-type and policy coverage measures. Coverage measures how many annotated characters the policy would select. End-to-end privacy and usefulness depend on the serializer, output scan and downstream task.

## Synthetic text result

Eight documents with 15 annotated spans. Presidio Analyzer 2.2.366 used the stock English spaCy model en_core_web_lg 3.8.0.

| Detector | Strict precision | Strict recall | Strict F1 | Model setup (s) | Warm-up (s) | Detection and scoring (s) |
|---|---:|---:|---:|---:|---:|---:|
| RE-DACT rules | 1.0000 | 0.8000 | 0.8889 | — | — | 0.07 |
| RE-DACT combined | 0.7895 | 1.0000 | 0.8824 | 68.21 | 2.13 | 14.79 |
| Presidio English | 0.2105 | 0.2667 | 0.2353 | 57.74 | 0.73 | 0.70 |

This small fixture set emphasizes Indian identifiers. Timing describes individual cloud runs and varies with machine load. A separate cached-model CLI test checks that the export removes a wrapped address and account number while preserving surrounding text. The workbook regression verifies that the export preserves an unrelated image, picture placement and a local formula.

For a targeted student and medical form check, six synthetic texts contained nine annotated spans. After adding labeled record identifiers and wrapped name fields, the combined detector matched eight of nine strict spans, up from two of nine. Strict F1 rose from 0.2667 to 0.7619 on those probes. The original eight-document combined F1 stayed at 0.8824. These targeted probes do not estimate recall on arbitrary PDFs or transcripts.

## Historical synthetic PDF benchmark

The Easy split was evaluated on 30 synthetic PDFs using normalized values from the native text layer and the dataset annotations. The dataset is now excluded from Git. To rerun it, place an approved copy in the expected layout under the ignored `Data/` directory and use `--dataset pdf-easy`. The expected root is `Data/<directory>/pdf-deid-dataset-main/`, with annotations under `Mapping/all_phi/` and original PDFs under `PDF_Original/`.

| Detector | Value precision | Value recall | Value F1 | Detection and scoring (s) |
|---|---:|---:|---:|---:|
| RE-DACT rules | 0.8966 | 0.5559 | 0.6863 | 0.43 |
| RE-DACT combined | 0.7547 | 0.8503 | 0.7997 | 254.42 |
| Presidio English | 0.6297 | 0.8125 | 0.7095 | 6.08 |
