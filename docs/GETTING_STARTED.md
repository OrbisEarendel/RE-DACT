# Getting started with RE-DACT

Run RE-DACT in your browser or terminal, then test it on a synthetic file. This guide covers a fresh local setup, the prepared Codex cloud workspace, and Docker.

- [Install and run locally](#install-and-run-locally)
- [Run in the prepared Codex cloud workspace](#run-in-the-prepared-codex-cloud-workspace)
- [Try all four levels](#try-all-four-levels)
- [Use the CLI](#use-the-cli)
- [Run with Docker Compose](#run-with-docker-compose)
- [Troubleshooting](#troubleshooting)

## Install and run locally

### 1. Prepare the checkout

You need Git, Python 3.12, and [uv](https://docs.astral.sh/uv/getting-started/installation/). The commands use Bash. Fish users can activate the environment with `source .venv/bin/activate.fish`. Use a CPU build. Docker is an alternative if native libraries are difficult to set up.

Installation and the one-time model download need internet access and room for the Python packages and model weights.

```bash
git clone https://github.com/OrbisEarendel/RE-DACT.git
cd RE-DACT

uv venv --python 3.12
source .venv/bin/activate
uv pip install torch==2.9.1+cpu --index-url https://download.pytorch.org/whl/cpu
uv pip install -r requirements.txt
uv pip check
```

If you already cloned the repo, start from its root and skip the clone step.

### 2. Cache the models once

```bash
python scripts/download_models.py
```

Wait until the script reports both model caches are ready. Later runs use those local caches. If you set `HF_HOME` or `PADDLE_PDX_CACHE_HOME` during model setup, use the same paths when starting RE-DACT and running the CLI.

You can use the defaults for a first test. To customize limits, job retention, or report signing, copy `.env.example` to `.env` if you don't already have one. Existing process environment values take precedence. An empty `REDACT_HMAC_KEY` produces an unsigned report. See [configuration](DEVELOPER_GUIDE.md#configuration).

### 3. Start the app and check readiness

```bash
python server.py 8000
```

Keep the server terminal open. In a browser on the same machine, open `http://127.0.0.1:8000/`. The page should show **Local · Ready**. From a second terminal, you can also run:

```bash
curl -fsS http://127.0.0.1:8000/api/health
```

Check that `ready`, `models.ner`, and `models.ocr` are all true. This checks the caches. The synthetic test below checks actual processing. Press **Ctrl+C** in the server terminal when finished.

## Run in the prepared Codex cloud workspace

Use the existing environment and model caches from the cloud terminal:

```bash
cd /workspace/RE-DACT
export HF_HOME=/workspace/.redact-home/.cache/huggingface
export PADDLE_PDX_CACHE_HOME=/workspace/.redact-home/.paddlex
export OMP_NUM_THREADS=2
.venv/bin/python server.py 3000
```

Open `http://127.0.0.1:3000/` in the **cloud desktop's browser**. Use this port instead of the local setup's port `8000`, which the cloud desktop reserves. Check readiness at `http://127.0.0.1:3000/api/health` from the cloud terminal.

Cloud loopback is reachable inside the cloud machine. To open the app on your own device, use a configured owner-only HTTP preview for the app's port. A hosted preview requires the server to listen on `0.0.0.0` using `REDACT_BIND=0.0.0.0`. Keep the default loopback bind for cloud desktop use. If the desktop or preview is unavailable, use the CLI below from the cloud terminal.

## Try all four levels

In a terminal on the device running your browser, create a file with the same email twice. For a cloud desktop browser, use the cloud terminal. For a hosted preview in your own browser, use your local terminal or transfer the synthetic file to your device before uploading it.

```bash
demo_dir=$(mktemp -d)
printf 'Email: sample@example.com\nAge: 34\nEmail: sample@example.com\n' > "$demo_dir/demo.txt"
printf '%s\n' "$demo_dir/demo.txt"
```

1. In RE-DACT, select **Select Files** and choose the printed file path.
2. Select **Continue**, choose a level, and leave **Email** and **Age** enabled wherever they appear.
3. Continue to review and confirm the enabled categories, then select **Start Redaction**. Select **Download Output** and **Download Report** when the result is ready.
4. Open the downloaded text, compare it with the table, and check the report's residual count. Select **Clear Job and Start Over**, then re-upload the original for the next run. Clearing a job removes stored results from the server. Downloaded files stay where you saved them.

| Level | Expected output for this sample |
| --- | --- |
| L1 · Light | Both emails become `[EMAIL]`. Age stays `34`. |
| L2 · Medium | Both emails become `[EMAIL]`. Age becomes `30s`. |
| L3 · Strong | Both emails get the same synthetic address within the job. |
| L4 · Synthetic | The two emails get different synthetic addresses. |

Check that the original address is absent from each download. A rescan can still report detections after successful replacement because synthetic addresses and some markers resemble supported categories.

For PDFs, Level 3 removes selected content and masks its position. Level 4 removes the original and inserts synthetic text where it fits in a recognized line. Unfittable or non-text regions remain covered. If a detection covers nearly an entire page, the app withholds the export so the page is not silently obscured. For a marks card, keep **PERSON** and **STUDENT ID** enabled alongside **USN** if it contains a university seat number.

## Use the CLI

Run from the repository root with the virtual environment active and the same cache paths as the server. In a prepared cloud shell, use `.venv/bin/python` if you haven't activated it. With the synthetic sample and `demo_dir` from the previous step:

```bash
python -m app.cli "$demo_dir/demo.txt" --level 4 --out-dir "$demo_dir/level-4"
cat "$demo_dir/level-4/document.txt"
```

The CLI writes `document.txt` and `report.json`. Use a fresh output directory for each run. Exit code `0` means output was saved with no residual detections. Exit code `1` means the operation failed. Exit code `2` means either the export was saved with residual detections or the command rejected its arguments. Check the terminal message and look for both output files.

### Verify an optional signed report

Set a private deployment key in your local environment or ignored `.env`. Keep the same key for report verification. For a temporary test key in the current Bash shell:

```bash
(
  export REDACT_HMAC_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
  python -m app.cli "$demo_dir/demo.txt" --level 1 --out-dir "$demo_dir/signed"
  python -m app.cli "$demo_dir/signed/document.txt" --verify "$demo_dir/signed/report.json"
)
```

Run the verification command even if the redaction command returns `2`. Successful verification prints **Report signature and output hash match.** The signature verifies the report and file pair. It does not measure how much sensitive information the detectors found or missed.

## Run with Docker Compose

You need Docker with Compose and BuildKit. From the repository root:

```bash
docker compose up --build
```

Open `http://127.0.0.1:8000/` on the Docker host. The build installs dependencies and downloads models into the image. Compose runs with a read-only root filesystem and an unprivileged user. The browser port binds to host loopback, and processing uses local model caches under the worker's outbound connection guard.

Set `REDACT_DOCKER_INTERNAL=true` in the shell or in `.env` to give the container an internal Docker network without a route to the internet. Docker may suppress the published browser port in that mode. Use the native browser setup above if you need a browser and the port is unavailable.

Use `docker compose down` to stop it. Rebuild to include source changes. MP4 is optional and only appears when the running environment has compatible FFmpeg and ffprobe tools. Browser downloads go to your device. Explicit server-side exports go to the Docker `outputs` volume, which survives a normal `docker compose down`. To retrieve those exports while the service is running, use `docker compose cp redact:/home/redact/outputs/. ./outputs`.

### Build behind a trusted proxy

If the build needs a proxy's trusted CA, pass your host CA bundle through a BuildKit secret. Replace the example path if your system stores its CA bundle elsewhere.

```bash
docker build --secret id=build_ca,src=/etc/ssl/certs/ca-certificates.crt -t redact:local .
docker compose up --no-build
```

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Models unavailable | Run the model downloader during setup. Confirm the server and downloader use the same cache paths, then restart and check `/api/health`. |
| Port already in use | Check whether RE-DACT is already running. If the port belongs to another app, choose another available port with `python server.py <port>` and use that URL. |
| Browser can't reach the cloud app | Open cloud loopback in the cloud desktop or use a configured private preview. Use the CLI if neither is available. |
| OpenCV or Paddle import fails on Linux | Check your native library installation. The Debian-based Dockerfile installs `libgl1`, `libglib2.0-0`, and `libgomp1`. |
| File fails or has no download | Check the format, file size, and model readiness. Workbook pictures must be opaque, full-frame rectangular PNG or JPEG images. Crops, rotation, flips, and unsupported effects block the export. Use an uncropped copy or flatten the intended appearance to a new picture before the upload. A failed picture scan also blocks the export. |
| Output saved with residual detections | Open the result and its report. Check for originals, intentional exclusions, and synthetic values that the scanner still detects. |

See [supported behavior](IMPLEMENTATION_STATUS.md), [report semantics](RE-DACT%20System%20Documentation.md#reports-and-verification), and [evaluation](EVALUATION.md).
