# PolicyTrail on Hugging Face Spaces (free CPU Space: 2 vCPU, 16 GB RAM).
# The Space needs only this file and README.md: the app code is cloned from GitHub at build time.
FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

# Spaces run the container as user 1000
RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    PORT=7860 POLICYTRAIL_HOST=0.0.0.0 \
    POLICYTRAIL_LAZY_MODELS=0 POLICYTRAIL_WORKERS=6 \
    TOKENIZERS_PARALLELISM=false
WORKDIR /home/user/app

# Change REPO_REF (a branch or tag) or bump CACHE_BUST to rebuild from the latest GitHub code.
ARG REPO_REF=main
ARG CACHE_BUST=1
RUN git clone --depth 1 --branch ${REPO_REF} https://github.com/nikileshs194-hash/PolicyTrail.git .

RUN pip install --user -r requirements-render.txt \
    && pip install --user --no-deps -e . \
    && python scripts/download_models.py

EXPOSE 7860
# Secrets (GROQ_API_KEY) come from the Space's Settings > Secrets. Without a key the app runs
# in quotes-only mode: exact quotes with year and paragraph, no AI summary.
CMD ["policytrail", "serve"]
