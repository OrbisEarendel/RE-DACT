FROM python:3.12.12-slim-trixie
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OMP_NUM_THREADS=2 \
    PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True HOME=/home/redact
RUN --mount=type=secret,id=build_ca,mode=0444 sed -i 's|http://deb.debian.org/|https://deb.debian.org/|g' /etc/apt/sources.list.d/debian.sources \
    && if [ -r /run/secrets/build_ca ]; then \
         printf '%s\n' 'Acquire::https::CaInfo "/run/secrets/build_ca";' > /etc/apt/apt.conf.d/99-build-ca; \
       fi \
    && apt-get update -o APT::Update::Error-Mode=any && apt-get install -y --no-install-recommends \
    libgl1 libglib2.0-0 libgomp1 ffmpeg && rm -rf /var/lib/apt/lists/* \
    && rm -f /etc/apt/apt.conf.d/99-build-ca \
    && useradd --create-home --uid 10001 redact
WORKDIR /app
COPY requirements.txt .
RUN --mount=type=secret,id=build_ca,mode=0444 \
    if [ -r /run/secrets/build_ca ]; then export PIP_CERT=/run/secrets/build_ca; fi \
    && pip install --no-cache-dir 'torch==2.9.1+cpu' --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir -r requirements.txt && pip check
COPY --chown=10001:10001 scripts/download_models.py scripts/
USER redact
RUN --mount=type=secret,id=build_ca,mode=0444 \
    if [ -r /run/secrets/build_ca ]; then \
      export SSL_CERT_FILE=/run/secrets/build_ca REQUESTS_CA_BUNDLE=/run/secrets/build_ca; \
    fi \
    && python scripts/download_models.py
COPY --chown=10001:10001 redact/ redact/
COPY --chown=10001:10001 app/ app/
COPY --chown=10001:10001 ui/ ui/
COPY --chown=10001:10001 server.py .
RUN install -d -m 0700 /home/redact/outputs
ENV REDACT_OFFLINE=1 HF_HUB_OFFLINE=1 REDACT_BIND=0.0.0.0 REDACT_OUTPUT_DIR=/home/redact/outputs
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import json,urllib.request; assert json.load(urllib.request.urlopen('http://127.0.0.1:8000/api/health'))['ready']"
CMD ["python", "server.py", "8000"]
