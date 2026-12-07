"""Qdrant in embedded (local) mode: a real vector database API with payload filters, stored in a
folder, no server to run. Pointing the same code at Qdrant Cloud later means changing one URL.
"""

from __future__ import annotations

import uuid
import warnings
from pathlib import Path

import numpy as np
from qdrant_client import QdrantClient, models

COLLECTION = "paragraphs"
_NS = uuid.UUID("6f0c3c1e-4f55-4a4e-9a57-2c5a6d3f9b10")


def point_id(paragraph_id: str) -> str:
    """Stable UUID for a paragraph id (Qdrant ids must be integers or UUIDs)."""
    return str(uuid.uuid5(_NS, paragraph_id))


def payload(record: dict) -> dict:
    return {"id": record["id"], "speech_id": record["speech_id"], "para_no": record["para_no"],
            "part": record["part"], "section": record["section"], "in_window": True}


def build_qdrant(path: Path, records: list[dict], vectors: np.ndarray) -> int:
    """Create the collection at ``path`` and return how many points it holds."""
    if len(records) != len(vectors):
        raise ValueError(f"{len(records)} records but {len(vectors)} vectors")
    path.mkdir(parents=True, exist_ok=True)
    client = QdrantClient(path=str(path))
    try:
        client.create_collection(
            COLLECTION,
            vectors_config=models.VectorParams(size=int(vectors.shape[1]),
                                               distance=models.Distance.COSINE))
        with warnings.catch_warnings():  # local mode ignores payload indexes and warns about it
            warnings.simplefilter("ignore")
            client.create_payload_index(COLLECTION, "speech_id", models.PayloadSchemaType.KEYWORD)
        for i in range(0, len(records), 256):
            chunk = records[i:i + 256]
            client.upsert(COLLECTION, points=[
                models.PointStruct(id=point_id(r["id"]), vector=v.tolist(), payload=payload(r))
                for r, v in zip(chunk, vectors[i:i + 256], strict=True)])
        return client.count(COLLECTION, exact=True).count
    finally:
        client.close()


def open_qdrant(path: Path) -> QdrantClient:
    return QdrantClient(path=str(path))


def vector_search(
    client: QdrantClient, query_vec: np.ndarray, speech_id: str | None, top_k: int = 30
) -> list[tuple[str, float]]:
    """Nearest paragraphs inside one speech (payload filter); ``speech_id=None`` searches all."""
    flt = None if speech_id is None else models.Filter(must=[models.FieldCondition(
        key="speech_id", match=models.MatchValue(value=speech_id))])
    res = client.query_points(
        COLLECTION, query=query_vec.tolist(), limit=top_k, with_payload=True, query_filter=flt)
    return [(p.payload["id"], float(p.score)) for p in res.points]
