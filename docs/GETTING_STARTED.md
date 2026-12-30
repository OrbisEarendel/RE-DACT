# Getting started with RE-DACT

RE-DACT runs document redaction with local models. Start with a synthetic file and inspect the output and its report.

## Run in the prepared Codex cloud workspace

From the cloud terminal, run:

```bash
cd /workspace/RE-DACT
export HF_HOME=/workspace/.redact-home/.cache/huggingface
export PADDLE_PDX_CACHE_HOME=/workspace/.redact-home/.paddlex
export OMP_NUM_THREADS=2
.venv/bin/python server.py 3000
```

Open `http://127.0.0.1:3000/` in the **cloud desktop's browser**. Keep the server terminal running. The cloud machine's loopback address is separate from your laptop's loopback address.

The prepared workspace already contains the Python environment and model caches. To check readiness from a second terminal, run:

```bash
curl -fsS http://127.0.0.1:3000/api/health
```

Look for `"ready": true`, with `ner` and `ocr` both true. If the UI reports missing models, check the cache paths and run the model downloader during setup. If port 3000 is already in use, check whether RE-DACT is already running or launch it on another port and open that URL.

## Install and run on your machine

You'll need Git, Python 3.12 and [uv](https://astral.sh/uv/). Installation and model downloads require internet access. Once both models are cached, processing runs locally.

1. Open your checkout in a terminal. Create the environment and install the CPU dependencies.

   ```bash
   uv venv --python 3.12
   source .venv/bin/activate
   uv pip install torch==2.9.1+cpu --index-url https://download.pytorch.org/whl/cpu
   uv pip install -r requirements.txt
   ```

   In fish, activate with `source .venv/bin/activate.fish`.

2. If you need local configuration, copy `.env.example` to `.env` if the file doesn't already exist. Keep the signing key private. With an empty `REDACT_HMAC_KEY`, the app marks reports unsigned.

3. Download the models once, then start the local server.

   ```bash
   python scripts/download_models.py
   python server.py 8000
   ```

4. Open `http://127.0.0.1:8000/` on the same machine. Press **Ctrl+C** in the server terminal when you're finished.

## Try a synthetic file

In a second terminal on the same machine:

```bash
demo_dir=$(mktemp -d)
printf 'Contact: sample@example.com\n' > "$demo_dir/demo.txt"
printf '%s\n' "$demo_dir/demo.txt"
```

1. Upload the printed file path in the browser.
2. Choose **L1 Light**, keep email detection enabled, then select **Start Redaction**.
3. Download the output and check that the email was replaced with `[EMAIL]`. Download the JSON report separately. It records what the rescan detected and whether the report was signed.
4. Select **Clear Job and Start Over** to remove the stored job results. Files you downloaded remain on your machine.

You can also use the CLI from the repository root with the same environment and model cache settings. Use a new output directory on each run. The command writes `document.txt` and `report.json`. Exit status 2 means it saved output with residual detections.

```bash
python -m app.cli "$demo_dir/demo.txt" --level 1 --out-dir "$demo_dir/output"
```

See [implementation status](IMPLEMENTATION_STATUS.md) for supported formats and [evaluation](EVALUATION.md) for the regression suite and benchmarks.

## Container build behind a trusted proxy

Use the host's trusted CA bundle as a BuildKit secret if HTTPS package or model requests require the proxy CA. The bundle is mounted during the build steps.

```fish
docker build --secret id=build_ca,src=/etc/ssl/certs/ca-certificates.crt -t redact:local .
docker compose config --quiet
```
