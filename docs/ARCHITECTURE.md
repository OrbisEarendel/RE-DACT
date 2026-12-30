# RE-DACT architecture

The local HTML app in `ui/index_v2.html` and `python -m app.cli` use the same processing entry point. For run commands and a four-level example, see [Getting started](GETTING_STARTED.md).

```mermaid
flowchart TD
    UI["Local HTML and HTTP jobs"] --> P["pipeline.process"]
    CLI["Command-line interface"] --> P
    P --> G["Validate and route"]
    G --> T["Text or structured table values"]
    G --> M["Image, PDF, video or workbook picture"]
    T --> D["Rules, checksums and GLiNER"]
    M --> O["Native PDF text or OCR, plus visual detection"]
    O --> D
    D --> S["Select categories by level"]
    S --> W["Transform values, cover pixels or remove PDF content"]
    W --> V["Reopen and scan serialized output"]
    V --> R["Output bytes and report"]
```

## Routing and detection

- `redact/gate.py` checks format and size before routing. Format adapters also enforce limits specific to their content, such as PDF page counts, image pixels and expanded archives.
- Rule and context detectors recognize identifier patterns and check digits. GLiNER contributes text spans for its configured labels. The merge stage prefers higher confidence, then longer overlapping spans.
- Native PDF text and PaddleOCR return word coordinates. Detection runs on joined text so a match can span multiple words. The writer maps character ranges back to word boxes. OpenCV checks for faces, QR codes and supported barcodes.
- Table adapters traverse values in their native formats. Recognized column and field labels provide context. JSON keys and worksheet names are checked but retained as structure.

## Policy and transformations

The policy table maps each category to its minimum level. An explicit selection restricts the categories further. Text and table jobs can add case-sensitive literal corrections or ignore an exact detected span for that job.

For text and tables, L1 masks direct identifiers, L2 generalizes newly selected quasi-identifiers, L3 uses job-scoped pseudonyms and L4 generates fresh replacements per occurrence. Before making replacements, the batch worker reserves detected original values from readable text and table files. For Level 4 PDFs, the worker reserves detected originals in the current PDF, then adds synthetic text to suitable regions after the removal passes. Synthetic values can still match a detector on the final rescan.

## Serialization and output scans

- TXT and LOG use character offsets. CSV and TSV preserve supported quoting and delimiters, and JSON preserves its structure.
- XLSX rebuilds a supported subset in memory. It keeps cells, basic styles, hidden sheets, merges, simple local formulas, and supported picture geometry. It strips comments, hyperlinks and original metadata. Full-frame rectangular opaque PNG and JPEG pictures use the image pipeline. Crop, rotation, flips, unsupported effects, charts and unsupported formulas are rejected. Workbook export is withheld if a final picture scan fails or finds a residual in a selected category.
- Images export as PNG. PDF output removes selected page content and strips auxiliary data such as annotations, form fields, metadata and bookmarks. PDF and image scans can trigger one additional opaque redaction pass for selected detections. A nearly page-sized PDF detection withholds the export.
- Video support requires Linux anonymous memory file descriptors and FFmpeg with the `fd` protocol and `libx264`. Short MP4 output is silent and omits source metadata. Frames are scanned again after encoding.

The verification step examines the serialized bytes. Text and tables are decoded or parsed again, and media is reopened. Detector misses and OCR errors remain possible. See [report semantics and operating limits](RE-DACT%20System%20Documentation.md).
