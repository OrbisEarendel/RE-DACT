"""Streamlit UI client for RE-DACT server.py backend."""
import os

import requests
import streamlit as st

from redact.policy.policy import ALL_PII_TYPES

BASE = os.environ.get("REDACT_SERVER_URL", "http://localhost:8000")


def format_preview(counts: dict) -> str:
    """Return a count/type summary string, never raw PII text."""
    parts = [f"{k}: {v}" for k, v in sorted(counts.items())]
    return ", ".join(parts) if parts else "none"


def health() -> dict:
    try:
        r = requests.get(f"{BASE}/api/health", timeout=3)
        r.raise_for_status()
        return r.json()
    except Exception:
        return {"status": "offline"}


def main():
    st.title("RE-DACT")
    h = health()
    st.caption(f"Backend: {h.get('status', 'unknown')}")
    uploaded = st.file_uploader("Upload file", type=["txt", "csv", "json", "xlsx", "png", "jpg", "jpeg", "pdf"])
    level = st.slider("Redaction level", 1, 4, 1)
    types = sorted(ALL_PII_TYPES)
    enabled = {t for t in types if st.checkbox(t, value=True, key=f"cb_{t}")}
    if uploaded is not None and st.button("Start redaction"):
        files = {"file": (uploaded.name, uploaded.getvalue())}
        data = {"level": level, "types": ",".join(enabled)}
        r = requests.post(f"{BASE}/api/jobs", files=files, data=data, timeout=30)
        job = r.json()
        jid = job.get("id")
        st.write("Job:", jid)
        # poll
        import time
        while True:
            jr = requests.get(f"{BASE}/api/jobs/{jid}", timeout=30).json()
            if jr.get("status") in ("done", "error"):
                break
            time.sleep(1)
        st.write("Status:", jr.get("status"))
        if jr.get("counts"):
            st.write("Counts:", format_preview(jr["counts"]))
        if jr.get("status") == "done":
            st.download_button("Download redacted", data=requests.get(f"{BASE}/api/jobs/{jid}/save").content, file_name="redacted.zip")


if __name__ == "__main__":
    main()
