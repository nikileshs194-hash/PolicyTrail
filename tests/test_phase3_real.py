"""Phase 3 exit criteria against the REAL index (skipped if `policytrail index` was not run)."""

from __future__ import annotations

import json
import re

import pytest
import yaml

from policytrail.index import versions
from policytrail.index.build import content_digest, hash_list, read_paragraphs
from policytrail.index.loader import load_active_index
from policytrail.index.vectordb import vector_search
from policytrail.settings import DATA_DIR, ROOT, load_settings

HAVE = versions.active_version(DATA_DIR) is not None and (
    DATA_DIR / "processed" / "paragraphs.jsonl").exists()
pytestmark = pytest.mark.skipif(not HAVE, reason="run `policytrail index` first")

SANITY = yaml.safe_load((ROOT / "eval" / "sanity_queries.yaml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def idx():
    handle = load_active_index(DATA_DIR)
    yield handle
    handle.close()


@pytest.fixture(scope="module")
def embedder():
    from policytrail.index.embed import FastEmbedder

    cfg = load_settings()
    try:
        return FastEmbedder(cfg.models.embedding, DATA_DIR / "cache" / "models")
    except (OSError, ValueError, RuntimeError) as exc:  # model not downloaded and no network
        pytest.skip(f"embedding model unavailable: {exc}")


def test_every_phase2_paragraph_has_exactly_one_vector_and_one_bm25_entry(idx):
    records = read_paragraphs(DATA_DIR)
    n_vec = idx.qdrant().count("paragraphs", exact=True).count
    assert n_vec == len(records) == len(idx.paragraphs) == sum(idx.keyword.counts().values()) == 912
    per_speech = {}
    for r in records:
        per_speech[r["speech_id"]] = per_speech.get(r["speech_id"], 0) + 1
    assert idx.keyword.counts() == per_speech == idx.meta["counts"]
    assert {r["id"] for r in records} == set(idx.by_id)
    ids_in_bm25 = [i for b in idx.keyword.per_speech.values() for i in b.ids]
    assert sorted(ids_in_bm25) == sorted(r["id"] for r in records)  # each exactly once


def test_vector_payload_has_the_planned_fields(idx):
    pts, _ = idx.qdrant().scroll("paragraphs", limit=3, with_payload=True)
    for p in pts:
        assert set(p.payload) == {"id", "speech_id", "para_no", "part", "section", "in_window"}
        assert p.payload["in_window"] is True


@pytest.mark.parametrize("q", SANITY["queries"], ids=lambda q: f"{q['mode']}:{q['query']}")
def test_sanity_query_finds_the_expected_paragraph_in_the_top_five(idx, embedder, q):
    expected = f"{q['speech']}_p{q['para']:03d}"
    if q["mode"] == "bm25":
        ranked = [i for i, _ in idx.keyword.search(q["speech"], q["query"], SANITY["top_k"])]
    else:
        ranked = [i for i, _ in vector_search(
            idx.qdrant(), embedder.embed_query(q["query"]), q["speech"], SANITY["top_k"])]
    assert expected in ranked, f"{q['query']!r}: wanted {expected}, got {ranked}"


def test_searches_never_leave_the_requested_speech(idx, embedder):
    for sid in idx.speech_ids():
        hits = vector_search(idx.qdrant(), embedder.embed_query("farmers"), sid, 30)
        assert hits and {i.split("_p")[0] for i, _ in hits} == {sid}
        assert {i.split("_p")[0] for i, _ in idx.keyword.search(sid, "farmers", 30)} == {sid}


def test_version_json_hash_list_matches_the_data():
    cfg = load_settings()
    records = read_paragraphs(DATA_DIR)
    meta = versions.read_version_json(DATA_DIR, versions.active_version(DATA_DIR))
    assert meta["content_digest"] == content_digest(records, cfg.models.embedding)
    assert meta["models"] == {"embedding": cfg.models.embedding, "dimension": 384}
    assert set(hash_list(meta)) == {"content_digest", "speech_pdf_sha256", "paragraph_hashes",
                                    "counts", "models"}
    assert all(meta["speech_pdf_sha256"].values())  # every speech traces back to a PDF hash


def test_rebuild_with_no_data_change_embeds_zero_paragraphs():
    from policytrail.index.build import build_index

    class NoModel:  # must not be needed: nothing changed
        model_name = load_settings().models.embedding
        dim = 384

        def embed_passages(self, texts):
            raise AssertionError("an unchanged paragraph was re-embedded")

    before = versions.list_versions(DATA_DIR)
    res = build_index(DATA_DIR, load_settings(), NoModel())
    assert res.status == "unchanged" and res.stats.embedded == 0
    assert versions.list_versions(DATA_DIR) == before


def test_embedding_cache_covers_every_paragraph():
    import pyarrow.parquet as pq

    keys = set(pq.read_table(DATA_DIR / "cache" / "embeddings.parquet").column("key").to_pylist())
    model = load_settings().models.embedding
    from policytrail.index.embed import embed_key

    assert {embed_key(model, r["context_text"]) for r in read_paragraphs(DATA_DIR)} <= keys


def test_loader_reads_whichever_version_active_names(idx):
    assert idx.version == versions.active_version(DATA_DIR)
    assert idx.paragraphs[0]["context_text"].startswith(f"{idx.paragraphs[0]['label']} | Part ")


def test_memory_with_index_and_both_models_is_recorded_and_below_400_mb():
    report = (ROOT / "eval" / "memory_report.md").read_text(encoding="utf-8")
    peak = float(re.search(r"Peak \*\*(\d+) MB\*\*", report).group(1))
    assert peak < 400, f"peak {peak} MB: rerun `policytrail index --memory`"
    assert "re-ranker loaded" in report


def test_parquet_and_jsonl_agree(idx):
    rows = [json.loads(x) for x in (DATA_DIR / "processed" / "paragraphs.jsonl").read_text(
        encoding="utf-8").splitlines()]
    assert [p["id"] for p in idx.paragraphs] == [r["id"] for r in rows]
    assert [p["text"] for p in idx.paragraphs] == [r["text"] for r in rows]
    assert [p["amounts"] for p in idx.paragraphs] == [r["amounts"] for r in rows]
