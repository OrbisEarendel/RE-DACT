"""Use only generated in-memory examples with the actual offline web worker."""
import hashlib
import io
import json
import re
import secrets
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import openpyxl
import pytest

import server
from redact.verify import verify_report


@pytest.fixture
def api():
    with server.LocalServer(("127.0.0.1", 0), server.RedactHandler) as http:
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{http.server_port}/api"
        finally:
            http.shutdown()
            thread.join()


def get(url):
    with urlopen(url, timeout=10) as response:
        return json.load(response)


def _text_job(api, raw, **options):
    body = b'--dummy\r\nContent-Disposition: form-data; name="files"; filename="demo.txt"\r\n\r\n'
    body += raw + b'\r\n--dummy\r\nContent-Disposition: form-data; name="options"\r\n\r\n'
    body += json.dumps(options).encode() + b'\r\n--dummy--\r\n'
    return Request(api + "/jobs", data=body, headers={
        "Content-Type": "multipart/form-data; boundary=dummy",
    })


@pytest.mark.parametrize("category, enabled", [("CITY", ["EMAIL", "CITY"]), ("PERSON", ["EMAIL"])])
def test_http_rejects_inactive_correction_at_upload(api, category, enabled):
    address = "sample@example.com"
    request = _text_job(api, address.encode(), level=1, enabled_types=enabled,
                        rules=[{"type": category, "value": address}])
    with pytest.raises(HTTPError) as exc:
        get(request)
    assert exc.value.code == 400
    assert address.encode() not in exc.value.read()


def test_cli_and_http_export_all_four_levels(api, tmp_path, monkeypatch):
    from app.cli import main
    from redact import pipeline
    from redact.detect.regex_rules import find
    from redact.transform import fakers

    monkeypatch.setattr(pipeline, "detect", find)
    monkeypatch.setattr(server, "_isolated", lambda job_id, files, settings: server._batch(files, settings))
    monkeypatch.setenv("REDACT_HMAC_KEY", secrets.token_hex(32))
    draws = 0

    def generate(fake, kind):
        nonlocal draws
        if kind == "AGE":
            return "47"
        assert kind == "EMAIL"
        draws += 1
        return f"alias-{draws}@example.net"

    monkeypatch.setattr(fakers, "generate", generate)
    raw = b"Email: sample@example.com\nAge: 34\nEmail: sample@example.com\n"
    source = tmp_path / "demo.txt"
    source.write_bytes(raw)

    def assert_output(data, report, level):
        assert b"sample@example.com" not in data
        first, age, second = data.decode().splitlines()
        assert age == {1: "Age: 34", 2: "Age: 30s", 3: "Age: 47", 4: "Age: 47"}[level]
        if level <= 2:
            assert first == second == "Email: [EMAIL]"
        else:
            assert re.fullmatch(r"Email: alias-\d+@example.net", first)
            assert re.fullmatch(r"Email: alias-\d+@example.net", second)
            assert (first == second) == (level == 3)
        assert report["level"] == level
        assert report["entities_by_type"] == ({"EMAIL": 2} if level == 1 else {"EMAIL": 2, "AGE": 1})
        assert report["output_hash"] == hashlib.sha256(data).hexdigest()
        assert verify_report(report)

    for level in range(1, 5):
        out_dir = tmp_path / f"level-{level}"
        status = main([str(source), "--level", str(level), "--out-dir", str(out_dir)])
        report = json.loads((out_dir / "report.json").read_bytes())
        assert status == (2 if report["residual_risk"] else 0)
        assert_output((out_dir / "document.txt").read_bytes(), report, level)

        job = get(_text_job(api, raw, level=level, enabled_types=["EMAIL", "AGE"], preview=True))
        base = api + "/jobs/" + job["id"]
        try:
            deadline = time.monotonic() + 10
            while (job := get(base))["status"] == "running":
                assert time.monotonic() < deadline
                time.sleep(0.05)
            assert job["files"][0]["status"] == "done"
            previews = job["files"][0]["preview"]["levels"]
            assert len(previews) == 4 and "Age: 30s" in previews[1]
            with urlopen(base + "/file/0", timeout=10) as response:
                data = response.read()
            assert previews[level - 1] == data.decode()
            assert_output(data, get(base + "/report/0"), level)
        finally:
            get(Request(base, method="DELETE"))


def test_http_isolated_batch(api, monkeypatch):
    monkeypatch.setenv("REDACT_HMAC_KEY", secrets.token_hex(32))
    assert get(api + "/health")["ready"]
    book = openpyxl.Workbook()
    book.active.append(["Phone"])
    book.active.append([9876543210])
    xlsx = io.BytesIO()
    book.save(xlsx)
    body = bytearray()
    for name, data in [
        ("first.pdf", b"bad"), ("a.txt", b"Contact: sample@example.com"),
        ("sheet.xlsx", xlsx.getvalue()), ("demo.json", b'{"phone":9876543210}'),
        ("demo.csv", b'email,phone\r\nsample@example.com,9876543210\r\n'),
    ]:
        body.extend(f'--dummy\r\nContent-Disposition: form-data; name="files"; filename="{name}"\r\n\r\n'.encode())
        body.extend(data + b"\r\n")
    body.extend(b'--dummy\r\nContent-Disposition: form-data; name="options"\r\n\r\n{"level":1}\r\n--dummy--\r\n')
    req = Request(api + "/jobs", data=bytes(body),
                  headers={"Content-Type": "multipart/form-data; boundary=dummy"})
    base = api + "/jobs/" + get(req)["id"]
    try:
        deadline = time.monotonic() + 240
        while (job := get(base))["status"] == "running":
            assert time.monotonic() < deadline
            time.sleep(0.3)
        assert [f["status"] for f in job["files"]] == ["failed"] + ["done"] * 4
        assert "sample@example.com" not in json.dumps(job)
        with pytest.raises(HTTPError) as exc:
            get(base + "/file/0")
        assert exc.value.code == 404
        prev = None
        for i in range(1, 5):
            with urlopen(base + f"/file/{i}") as response:
                out = response.read()
            assert b"sample@example.com" not in out and b"9876543210" not in out
            if i == 2:
                assert openpyxl.load_workbook(io.BytesIO(out)).active["A2"].value == "XXXXXX3210"
            if i == 3:
                assert json.loads(out)["phone"] == "XXXXXX3210"
            report = get(base + f"/report/{i}")
            assert report["output_hash"] == hashlib.sha256(out).hexdigest()
            assert verify_report(report)
            assert report.get("previous_chain_hash") == prev
            prev = report["signed_hash"]
            assert job["files"][i]["verified"] == (report["residual_risk"] == 0)
    finally:
        get(Request(base, method="DELETE"))
    with pytest.raises(HTTPError):
        get(base)


def test_batch_limit_applies_before_reading_body(api, monkeypatch):
    import http.client
    from urllib.parse import urlsplit

    monkeypatch.setenv("REDACT_MAX_FILE_MB", "1")
    endpoint = urlsplit(api)
    conn = http.client.HTTPConnection(endpoint.hostname, endpoint.port, timeout=3)
    try:
        conn.putrequest("POST", "/api/jobs")
        conn.putheader("Content-Length", str(2 * 1024 * 1024))
        conn.putheader("Content-Type", "multipart/form-data; boundary=dummy")
        conn.endheaders()
        assert conn.getresponse().status == 413
    finally:
        conn.close()



def test_health_reports_missing_model_caches(api, monkeypatch, tmp_path):
    import huggingface_hub
    monkeypatch.setattr(huggingface_hub, "try_to_load_from_cache", lambda *args: None)
    monkeypatch.setenv("PADDLE_PDX_CACHE_HOME", str(tmp_path))
    health = get(api + "/health")
    assert health["ok"] and not health["ready"]
    assert health["models"] == {"ner": False, "ocr": False}
