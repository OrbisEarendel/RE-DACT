# Evaluation guide

From the repository root with Python 3.12 dependencies and both model caches prepared, run:

```fish
pytest -q
python eval/run_eval.py --dataset dummy --detector both
```

The dummy set contains independently marked synthetic text spans. Strict scoring requires matching category and offsets. Relaxed scoring allows overlapping spans with the same category. The optional PDF split uses normalized value counts because its annotations contain values without typed spans. Do not compare PDF scores directly with typed span scores.

Use `--dataset` with a local JSON file for additional annotated text. Pass `--presidio` in a separate evaluation environment containing Presidio Analyzer and the English spaCy model `en_core_web_lg`. The English baseline does not use RE-DACT's custom identifier rules. For offline runs with recent tldextract, set `TLDEXTRACT_PUBLIC_SUFFIX_LIST_URLS` to the empty string and use a writable `TLDEXTRACT_CACHE` directory. This uses the packaged suffix data.

Both detectors receive the same texts. The result includes aggregate detection counts, timing and, for typed spans, per-type and policy coverage measures. Coverage measures how many annotated characters the policy would select. End-to-end privacy and usefulness depend on the serializer, output scan and downstream task.

## Synthetic text result

Eight documents with 15 annotated spans. Presidio Analyzer 2.2.366 used the stock English spaCy model en_core_web_lg 3.8.0.

| Detector | Strict precision | Strict recall | Strict F1 | Detection and scoring (s) |
|---|---:|---:|---:|---:|
| RE-DACT rules | 0.9167 | 0.7333 | 0.8148 | 0.07 |
| RE-DACT combined | 0.7368 | 0.9333 | 0.8235 | 52.05 |
| Presidio English | 0.2105 | 0.2667 | 0.2353 | 1.56 |

This small fixture set emphasizes Indian identifiers. These scores describe this run and include first inference costs.

## Historical synthetic PDF benchmark

The Easy split was evaluated on 30 synthetic PDFs using normalized values from the native text layer and the dataset annotations. The dataset is now excluded from Git. To rerun it, place an approved copy in the expected layout under the ignored `Data/` directory and use `--dataset pdf-easy`.

| Detector | Value precision | Value recall | Value F1 | Detection and scoring (s) |
|---|---:|---:|---:|---:|
| RE-DACT rules | 0.8966 | 0.5559 | 0.6863 | 0.43 |
| RE-DACT combined | 0.7547 | 0.8503 | 0.7997 | 254.42 |
| Presidio English | 0.6297 | 0.8125 | 0.7095 | 6.08 |
