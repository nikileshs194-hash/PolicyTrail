"""Download the embedding and re-ranker models into data/cache/models (run once at build time on Render)."""
from pathlib import Path

from fastembed import TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder

from policytrail.settings import DATA_DIR, load_settings

cfg = load_settings()
cache = str(Path(DATA_DIR) / "cache" / "models")
TextEmbedding(model_name=cfg.models.embedding, cache_dir=cache)
TextCrossEncoder(model_name=cfg.models.reranker, cache_dir=cache)
print("models ready in", cache)
