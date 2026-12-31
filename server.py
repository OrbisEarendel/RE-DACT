"""Local RE-DACT HTTP interface. Input bytes live only for a bounded job."""
from __future__ import annotations

import email
import json
import logging
import multiprocessing
import os
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from redact import pipeline
from redact.gate import GateConfig, GateError
from redact.media import video_available
from redact.policy import LEVEL_TABLE
from redact.runtime import readiness, restrict_network
from redact.writers.pdf import OversizedPDFRedaction

BASE_DIR = Path(__file__).resolve().parent
UI_FILE = BASE_DIR / "ui" / "index_v2.html"
DEFAULT_OUTPUT_DIR = Path(os.getenv("REDACT_OUTPUT_DIR", BASE_DIR / "outputs"))
JOBS: dict[str, dict] = {}
OUTPUT_FILES: dict[str, dict[int, pipeline.Output]] = {}
_EXPIRY = {}
_LOCK = threading.RLock()
_WORKER = threading.BoundedSemaphore(1)
TTL = max(1, min(3600, int(os.getenv("REDACT_JOB_TTL", "900"))))
MAX_FILES = 20
MAX_JOBS = 8
MAX_OUTPUT = 128 * 1024 * 1024
MIME = {
    "txt": "text/plain", "log": "text/plain", "csv": "text/csv",
    "tsv": "text/tab-separated-values", "json": "application/json",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf", "png": "image/png", "mp4": "video/mp4",
}


def discard(job_id):
    with _LOCK:
        JOBS.pop(job_id, None)
        OUTPUT_FILES.pop(job_id, None)
        _EXPIRY.pop(job_id, None)


def expire():
    with _LOCK:
        for job_id, deadline in list(_EXPIRY.items()):
            if deadline <= time.monotonic():
                discard(job_id)


def _batch(files, settings):
    invalid_input = "Unsupported, invalid or oversized file."
    processing_failed = "Processing or verification failed. No output released."
    mapping = {}
    preview_mappings = pipeline._preview_mappings(settings["level"], settings["preview"])
    prepare_batch = settings["level"] >= 3 or bool(preview_mappings)
    prepared = {}
    failures = {}
    if prepare_batch:
        # Reserve original values from every readable input before the first
        # synthetic value is generated or published.
        for i, (name, data) in enumerate(files):
            try:
                prepared[i] = pipeline._prepare(
                    data, name, level=settings["level"], enabled_types=settings["enabled_types"],
                    rules=settings["rules"], mappings=(mapping, *preview_mappings.values()),
                )
            except GateError:
                failures[i] = invalid_input
            except Exception:
                failures[i] = processing_failed

    previous = None
    total = 0
    for i, (name, data) in enumerate(files):
        yield i, {"status": "running"}, None
        if i in failures:
            yield i, {"status": "failed", "error": failures[i]}, None
            continue
        try:
            if prepare_batch:
                result = pipeline._process_prepared(
                    prepared.pop(i), mapping=mapping, preview_mappings=preview_mappings,
                    previous_chain_hash=previous, **settings,
                )
            else:
                result = pipeline.process(data, name, mapping=mapping,
                                          previous_chain_hash=previous, **settings)
            total += len(result.data)
            if total > MAX_OUTPUT:
                raise ValueError("Output limit exceeded")
            previous = result.report["signed_hash"] or None
        except GateError:
            yield i, {"status": "failed", "error": invalid_input}, None
        except OversizedPDFRedaction:
            yield i, {"status": "failed", "error": "A detection covered nearly an entire PDF page. No output released."}, None
        except Exception:
            # Parser, model and OS exceptions may contain document fragments.
            yield i, {"status": "failed", "error": processing_failed}, None
        else:
            report = result.report
            count = report["residual_risk"]
            yield i, {
                "status": "done", "verified": count == 0, "residual": count,
                "signature": report["signature_status"],
                "name": f"document-{i + 1}.{result.ext}",
                "preview": {"after": f"{report['total_entities']} selected",
                            "levels": result.previews},
            }, result


def _worker(channel, files, settings):
    # One spawned process per batch. Its model state and mappings die on exit.
    try:
        if sys.platform.startswith("linux"):
            import resource
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            resource.setrlimit(resource.RLIMIT_CPU, (900, 910))
            resource.setrlimit(resource.RLIMIT_AS, (16 << 30, 16 << 30))
        restrict_network()
        for i, status, result in _batch(files, settings):
            channel.send_bytes(json.dumps([i, status, result.report if result else None]).encode())
            if result:
                channel.send_bytes(result.data)
        channel.send_bytes(b"")
    finally:
        channel.close()


def _isolated(job_id, files, settings):
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_worker, args=(child, files, settings))
    proc.start()
    child.close()
    deadline = time.monotonic() + 900
    try:
        while job_id in JOBS:
            if time.monotonic() > deadline:
                raise TimeoutError
            if not parent.poll(0.5):
                continue
            message = parent.recv_bytes(1024 * 1024)
            if not message:
                break
            i, status, report = json.loads(message)
            result = None
            if report:
                ext = status["name"].rsplit(".", 1)[1]
                result = pipeline.Output(parent.recv_bytes(MAX_OUTPUT), ext, report)
            yield i, status, result
    finally:
        parent.close()
        proc.join(timeout=1)
        if proc.is_alive():
            proc.kill()
            proc.join()


def run_job(job_id, files, options, *, isolated=False):
    settings = pipeline.options_for(options)
    with _LOCK:
        job = JOBS.get(job_id)
        if job is None:
            return
        job.update(status="running", progress=0, files=[
            {"id": i, "name": f"document-{i + 1}", "status": "waiting", "verified": False}
            for i in range(len(files))
        ])
        outputs = OUTPUT_FILES[job_id] = {}
    events = _isolated(job_id, files, settings) if isolated else _batch(files, settings)
    try:
        for i, status, result in events:
            with _LOCK:
                if job_id not in JOBS:
                    break
                if result:
                    outputs[i] = result
                job["files"][i].update(status)
                job["progress"] = (i + int(status["status"] != "running")) / len(files)
    except (EOFError, TimeoutError, OSError, ValueError, RuntimeError):
        # A crashed parser must never leave a job hanging or mark a file clean.
        pass
    finally:
        events.close()
        with _LOCK:
            for item in job["files"]:
                if item["status"] in ("running", "waiting"):
                    item.update(status="failed", error="Worker stopped before verification.")
            job.update(status="done", progress=1)
            if job_id in JOBS:
                _EXPIRY[job_id] = time.monotonic() + TTL


def _serve_job(job_id, files, options):
    try:
        run_job(job_id, files, options, isolated=True)
    finally:
        _WORKER.release()


def _parse_upload(content_type, body):
    message = email.message_from_bytes(b"Content-Type: " + content_type.encode() + b"\r\n\r\n" + body)
    if message.get_content_type() != "multipart/form-data":
        raise ValueError
    files, options = [], {}
    for part in message.walk():
        if part.get_content_disposition() != "form-data":
            continue
        key = part.get_param("name", header="content-disposition")
        payload = part.get_payload(decode=True)
        if key == "options":
            if len(payload) > 32768:
                raise ValueError
            options = json.loads(payload)
        elif key == "files" and part.get_filename():
            # Drop the supplied stem immediately. Only the extension is needed.
            ext = Path(part.get_filename()).suffix.lower()
            files.append(("input" + ext, payload))
    if not 1 <= len(files) <= MAX_FILES:
        raise ValueError
    pipeline.options_for(options)
    return files, options


class RedactHandler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(30)

    def log_message(self, *args):
        # Request lines may contain identifiers.
        pass

    def _reply(self, payload, code=200, mime="application/json", name=None):
        if isinstance(payload, dict):
            with _LOCK:
                payload = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if name:
            self.send_header("Content-Disposition", f'inline; filename="{name}"')
        self.end_headers()
        self.wfile.write(payload)

    def _parts(self):
        return self.path.partition("?")[0].strip("/").split("/")

    def do_GET(self):
        parts = self._parts()
        if self.path in ("/", "/index.html", "/v2", "/ui/index_v2.html"):
            return self._reply(UI_FILE.read_bytes(), mime="text/html; charset=utf-8")
        if parts == ["api", "health"]:
            models = readiness()
            formats = pipeline.SUPPORTED & GateConfig.from_env().allowed_ext
            video = video_available() and "mp4" in formats
            if not video:
                formats.discard("mp4")
            return self._reply({"ok": True, "models": models, "ready": all(models.values()),
                                "video": video, "formats": sorted(formats), "types": LEVEL_TABLE,
                                "ttl": TTL})
        if parts[:2] == ["api", "jobs"] and len(parts) in (3, 5):
            job_id = parts[2]
            if len(parts) == 3 and job_id in JOBS:
                return self._reply(JOBS[job_id])
            if len(parts) == 5 and parts[4].isdigit() and len(parts[4]) < 4:
                i = int(parts[4])
                result = OUTPUT_FILES.get(job_id, {}).get(i)
                if result and parts[3] == "report":
                    return self._reply(result.report, name=f"report-{i + 1}.json")
                if result and parts[3] == "file":
                    return self._reply(result.data, mime=MIME[result.ext],
                                       name=f"document-{i + 1}.{result.ext}")
        self._reply({"error": "No such job or output."}, 404)

    def do_DELETE(self):
        parts = self._parts()
        if len(parts) == 3 and parts[:2] == ["api", "jobs"]:
            discard(parts[2])
            return self._reply({"deleted": True})
        self._reply({}, 404)

    def do_POST(self):
        parts = self._parts()
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            return self._reply({}, 403)
        if len(parts) == 4 and parts[:2] == ["api", "jobs"] and parts[3] == "save":
            return self._save(parts[2])
        if parts != ["api", "jobs"]:
            return self._reply({}, 404)
        limit = GateConfig.from_env().max_input_bytes
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= limit + 65536:
                return self._reply({"error": "Batch size limit exceeded."}, 413)
            files, options = _parse_upload(self.headers.get("Content-Type", ""), self.rfile.read(size))
            if sum(len(data) for _, data in files) > limit:
                return self._reply({"error": "Batch size limit exceeded."}, 413)
        except (TypeError, ValueError, RecursionError, AttributeError):
            return self._reply({"error": "Invalid upload or settings."}, 400)
        expire()
        if len(JOBS) >= MAX_JOBS or not _WORKER.acquire(blocking=False):
            return self._reply({"error": "Busy. Clear completed jobs or wait."}, 429)
        job_id = uuid.uuid4().hex
        JOBS[job_id] = {"id": job_id, "status": "running", "progress": 0, "files": []}
        threading.Thread(target=_serve_job, args=(job_id, files, options), daemon=True).start()
        self._reply({"id": job_id}, 202)

    def _save(self, job_id):
        if JOBS.get(job_id, {}).get("status") != "done":
            return self._reply({}, 404)
        saved = []
        try:
            DEFAULT_OUTPUT_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
            for i, result in OUTPUT_FILES[job_id].items():
                stem = f"document-{i + 1}-{uuid.uuid4().hex[:8]}"
                for ext, content in [(result.ext, result.data),
                                     ("report.json", json.dumps(result.report).encode())]:
                    name = f"{stem}.{ext}"
                    with (DEFAULT_OUTPUT_DIR / name).open("xb") as f:
                        f.write(content)
                    saved.append(name)
        except OSError:
            return self._reply({"error": "Save failed."}, 500)
        self._reply({"folder": "server output directory", "saved_files": saved})


class LocalServer(HTTPServer):
    def service_actions(self):
        expire()

    def handle_error(self, request, client_address):
        # Never include request details or exception payloads.
        logging.getLogger(__name__).warning("HTTP request failed.")


def run(port=8000):
    level = os.getenv("REDACT_LOG_LEVEL", "INFO").upper()
    levels = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
    logging.basicConfig(level=level if level in levels else "INFO")
    host = os.getenv("REDACT_BIND", "127.0.0.1")
    with LocalServer((host, port), RedactHandler) as server:
        server.serve_forever()


if __name__ == "__main__":
    run(int(sys.argv[1]) if len(sys.argv) > 1 else 8000)
