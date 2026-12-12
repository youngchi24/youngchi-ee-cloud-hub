# Official Python slim images are multi-architecture, including linux/arm64.
# Oracle Ampere A1 Always Free instances use ARM64.
FROM python:3.11-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HUB_DATA_DIR=/var/lib/cloud-hub \
    PORT=7860 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

# Keep OS packages small. Playwright installs the browser-specific runtime
# libraries with its supported --with-deps command on both amd64 and arm64.
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    ffmpeg \
    libmagic1 \
    libatomic1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt \
    && python -m playwright install --with-deps chromium \
    && chmod -R a+rX /ms-playwright

COPY . .

# Persistent state is bind-mounted by oracle/compose.yaml. The unprivileged
# application user owns that mount on the host (see oracle/deploy.sh).
RUN groupadd --gid 10001 cloudhub \
    && useradd --uid 10001 --gid cloudhub --create-home --shell /usr/sbin/nologin cloudhub \
    && mkdir -p /var/lib/cloud-hub \
    && chown -R cloudhub:cloudhub /var/lib/cloud-hub

EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.getenv('PORT','7860')+'/healthz', timeout=4)" || exit 1

USER 10001:10001
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-7860}"]
