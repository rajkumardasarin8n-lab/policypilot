# PolicyPilot - one image, used for both the API and the Streamlit UI (D78).
# Build:  docker compose build        Run:  docker compose up

# 1. Start from Python 3.11 (same version as your .venv). "slim" = small Linux with only the basics.
FROM python:3.11-slim

# 2. Settings: show logs immediately, no .pyc files, no pip download cache (smaller image),
#    and keep the Hugging Face model inside /app/.hf
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app \
    HF_HOME=/app/.hf \
    FASTEMBED_CACHE_PATH=/app/.fastembed \
    EMBED_ENGINE=onnx \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

WORKDIR /app

# 3. The packages (no PyTorch, D88). Copied BEFORE the code, so a code change does not reinstall everything (Docker layer cache).
COPY requirements-docker.txt .
RUN pip install -r requirements-docker.txt

# 4. Download the ONNX embedding model once, at build time (D88) - containers start without downloading it.
#    Only the embedder file is copied first, so a code change elsewhere does not download the model again.
COPY policypilot/__init__.py policypilot/__init__.py
COPY policypilot/ingest/__init__.py policypilot/ingest/__init__.py
COPY policypilot/ingest/embedder.py policypilot/ingest/embedder.py
RUN python -c "from policypilot.ingest.embedder import load_engine; print(len(load_engine('onnx').embed(['warm up'])[0]), 'numbers')"

# 5. Your code (only the package - no .env, no PDFs, no tests; see .dockerignore)
COPY policypilot/ policypilot/

# 6. Do not run as the all-powerful root user inside the box
RUN useradd --create-home appuser && chown -R appuser /app
USER appuser

# 7. Model is already inside the image: never try to reach Hugging Face at run time
ENV HF_HUB_OFFLINE=1

# 8. Default command = the API. ${PORT} is set by Cloud Run / Render; 8000 on your laptop.
EXPOSE 8000
CMD uvicorn policypilot.api.main:app --host 0.0.0.0 --port ${PORT:-8000}
