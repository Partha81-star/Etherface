# syntax=docker/dockerfile:1.7
#
# EtherFace single-container image: the FastAPI backend serves the API and the
# built React app from one origin. Used by SnapDeploy, Render, docker compose
# and CI, on linux/amd64 and linux/arm64.
#
# Keep this at two stages: SnapDeploy's free 512 MB containers refuse
# Dockerfiles with more. Every Python dependency ships as a binary wheel for
# both architectures, so the runtime stage needs no compilers.

# ---- 1. Frontend build -------------------------------------------------------
FROM node:22-bookworm-slim AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# Same-origin API: the backend serves this bundle.
ENV VITE_API_BASE_URL=""
RUN npm run build

# ---- 2. Runtime -----------------------------------------------------------------
FROM python:3.12-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PATH="/opt/venv/bin:$PATH" \
    FACE_MODEL_DIR=/app/models \
    STATIC_DIR=/app/static \
    DATABASE_URL=sqlite+aiosqlite:////data/etherface.db \
    DEFAULT_DATABASE_URL=sqlite+aiosqlite:////data/etherface.db \
    DEMO_MODE=1 \
    LIVENESS_MODE=optional \
    FACE_BACKEND=opencv_sface \
    CHAIN_MODE=embedded \
    OMP_NUM_THREADS=2 \
    PORT=8000

RUN apt-get update \
    && apt-get install -y --no-install-recommends libglib2.0-0 libgomp1 ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 etherface \
    && mkdir -p /data /app/models /app/backend \
    && chown -R etherface:etherface /data /app \
    && python -m venv /opt/venv

COPY backend/requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt && rm /tmp/requirements.txt

WORKDIR /app/backend

# Models change rarely: fetch them before copying application code so this
# layer stays cached across code changes.
COPY backend/app/model_manifest.py ./app/model_manifest.py
COPY backend/scripts/download_models.py ./scripts/download_models.py
RUN python scripts/download_models.py /app/models

COPY backend/app ./app
COPY backend/seed_images ./seed_images
COPY --from=frontend /build/frontend/dist /app/static

USER etherface
EXPOSE 8000
# Small shared-CPU containers can take a while to import OpenCV and the EVM,
# so give the first start plenty of time before failures count.
HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/health', timeout=4)"

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*' --timeout-keep-alive 75"]
