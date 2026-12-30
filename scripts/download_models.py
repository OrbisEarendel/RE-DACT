"""RE-DACT model downloader script (AGENTS.md sections 3 & 8).

Pre-downloads GLiNER and PaddleOCR models into local cache so the pipeline
can run 100% offline without any network access at runtime.
"""

from __future__ import annotations

import os
import numpy as np

# Disable PaddleX network checks during download
os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"


os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "120")
os.environ.setdefault("PADDLE_PDX_MODEL_SOURCE", "bos")


def download():
    print("[RE-DACT Setup] 1/2 Downloading GLiNER model: urchade/gliner_multi_pii-v1...")
    from gliner import GLiNER
    model = GLiNER.from_pretrained("urchade/gliner_multi_pii-v1")
    model.predict_entities("Synthetic test", ["person"])
    del model
    print("[RE-DACT Setup] GLiNER model cached successfully.")

    print("[RE-DACT Setup] 2/2 Downloading PaddleOCR PP-OCRv6 models...")
    from paddleocr import PaddleOCR
    engine = PaddleOCR(
        text_detection_model_name="PP-OCRv6_medium_det",
        text_recognition_model_name="PP-OCRv6_medium_rec",
        cpu_threads=2,
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
    )
    # Warm up with a blank array to ensure weights are extracted and ready
    dummy = np.ones((60, 200, 3), dtype=np.uint8) * 255
    engine.predict(dummy)
    print("[RE-DACT Setup] PaddleOCR models cached successfully.")

    print("\n[RE-DACT Setup] Models cached. Run the offline tests to verify inference.")


if __name__ == "__main__":
    download()
