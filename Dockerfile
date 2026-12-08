# PolicyTrail: one container serves the API and the built web UI (src/policytrail/api/static).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 POLICYTRAIL_HOST=0.0.0.0 \
    OMP_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false \n    MALLOC_ARENA_MAX=2 POLICYTRAIL_WORKERS=1

WORKDIR /app

# runtime dependencies only (requirements.txt lists dev tools after the "# Dev" line)
COPY requirements.txt .
RUN sed '/^# Dev/,$d' requirements.txt > requirements-runtime.txt \
    && pip install -r requirements-runtime.txt

COPY pyproject.toml README.md ./
COPY src ./src
COPY config ./config
COPY data ./data
RUN pip install --no-deps -e .

# download the embedding and re-ranker models at build time so the first request is fast
RUN python -c "from fastembed import TextEmbedding; from fastembed.rerank.cross_encoder import TextCrossEncoder; \
c='data/cache/models'; TextEmbedding(model_name='BAAI/bge-small-en-v1.5', cache_dir=c); \
TextCrossEncoder(model_name='Xenova/ms-marco-MiniLM-L-6-v2', cache_dir=c)"

EXPOSE 8000
# Render sets $PORT; the CLI reads it. Secrets (GROQ_API_KEY) come from Render environment variables.
CMD ["policytrail", "serve"]
