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
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

WORKDIR /app

# 3. PyTorch CPU-only build. The normal Linux torch also downloads GPU (CUDA) libraries of several GB we never use.
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch==2.15.0

# 4. The other packages. Copied BEFORE the code, so a code change does not reinstall everything (Docker layer cache).
COPY requirements-docker.txt .
RUN pip install -r requirements-docker.txt

# 5. Download the embedding model once, at build time - containers start without downloading it.
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-small-en-v1.5')"

# 6. Your code (only the package - no .env, no PDFs, no tests; see .dockerignore)
COPY policypilot/ policypilot/

# 7. Do not run as the all-powerful root user inside the box
RUN useradd --create-home appuser && chown -R appuser /app
USER appuser

# 8. Model is already inside the image: never try to reach Hugging Face at run time
ENV HF_HUB_OFFLINE=1

# 9. Default command = the API. ${PORT} is set by Cloud Run / Render; 8000 on your laptop.
EXPOSE 8000
CMD uvicorn policypilot.api.main:app --host 0.0.0.0 --port ${PORT:-8000}