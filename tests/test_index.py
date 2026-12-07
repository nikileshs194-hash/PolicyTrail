"""Phase 3: embedding cache, Qdrant, BM25, versions, build, loader and CLI (fake embedder)."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date

import numpy as np
import pytest

from policytrail.index import versions
from policytrail.index.bm25 import KeywordIndex, tokenize
from policytrail.index.build import (
    IndexBuildError,
    build_index,
    content_digest,
    hash_list,
    read_paragraphs,
)
from policytrail.index.embed import EmbeddingCache, embed_key, embed_records
from policytrail.index.loader import IndexNotReady, load_active_index
from policytrail.index.memory import MemoryReport
from policytrail.index.vectordb import (
    build_qdrant,
    open_qdrant,
    point_id,
    vector_search,
)
from policytrail.settings import DATA_DIR


class FakeEmbedder:
    """Bag-of-words hashing: texts sharing words get similar vectors. Counts what it embeds."""

    dim = 32

    def __init__(self, model_name="fake-model"):
        self.model_name = model_name
        self.embedded: list[str] = []

    def _vec(self, text):
        v = np.zeros(self.dim, dtype=np.float32)
        for tok in re.findall(r"[a-z0-9]+", text.lower()):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % self.dim] += 1.0
        n = np.linalg.norm(v)
        return v / n if n else v

    def embed_passages(self, texts):
        self.embedded += texts
        return np.vstack([self._vec(t) for t in texts]) if texts else np.zeros((0, self.dim), np.float32)

    def embed_query(self, text):
        return self._vec(text)


def rec(sid, n, text, section=None, part="A", order=1):
    label = f"Budget {sid}"
    return {
        "id": f"{sid}_p{n:03d}", "speech_id": sid, "label": label, "date": "2025-02-01",
        "order": order, "para_no": n, "part": part, "section": section, "text": text,
        "page_start": 5, "page_end": 5,
        "context_text": " | ".join([label, f"Part {part}"] + ([section] if section else [])
                                   + [f"Para {n}", text]),
        "prev_id": None, "next_id": None,
        "text_hash": hashlib.sha256(text.encode()).hexdigest(),
        "amounts": [{"text": "₹ 500 crore", "kind": "money", "start": 0, "end": 11}] if n == 1 else [],
    }


RECORDS = [
    rec("2024-25", 1, "A fund of ₹ 500 crore will be set up for the space economy.", "Space", order=1),
    rec("2024-25", 2, "The Model Skill Loan Scheme will be revised for students.", "Skilling", order=1),
    rec("2024-25", 3, "Farmers will receive support for natural farming and pulses.", "Agriculture", order=1),
    rec("2025-26", 1, "Makhana Board will be set up in Bihar for makhana farmers.", "Agriculture", order=2),
    rec("2025-26", 2, "A mission for cotton productivity will be launched.", "Agriculture", order=2),
    rec("2025-26", 3, "Tax on the middle class will be reduced.", "Direct taxes", "B", order=2),
]


def write_paragraphs(data, records=RECORDS):
    p = data / "processed"
    p.mkdir(parents=True, exist_ok=True)
    (p / "paragraphs.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")


@pytest.fixture
def data(make_engine):
    _engine, d = make_engine()
    write_paragraphs(d)
    return d


# --------------------------------------------------------------------------- BM25


def test_tokenize_keeps_abbreviations_numbers_and_splits_hyphens():
    assert tokenize("PMKVY and ITI in 5G; PM-KISAN of the Dhan-Dhaanya Yojana") == [
        "pmkvy", "iti", "5g", "pm", "kisan", "dhan", "dhaanya", "yojana"]
    assert tokenize("") == [] and tokenize("the of and") == []


def test_bm25_is_one_index_per_speech_and_ranks_the_exact_name_first():
    kw = KeywordIndex.build(RECORDS)
    assert kw.counts() == {"2024-25": 3, "2025-26": 3}
    hits = kw.search("2025-26", "Makhana Board", 5)
    assert hits[0][0] == "2025-26_p001"
    assert all(i.startswith("2025-26") for i, _ in hits)  # never leaks another speech
    assert kw.search("2024-25", "Makhana Board") == []     # absent in that speech: no hits


def test_bm25_edge_cases_and_roundtrip(tmp_path):
    kw = KeywordIndex.build(RECORDS)
    assert kw.search("2099-00", "farmers") == []            # unknown speech
    assert kw.search("2025-26", "the of") == []             # only stop words
    assert len(kw.search("2024-25", "farmers support", top_k=1)) == 1
    kw.save(tmp_path / "bm25.pkl")
    again = KeywordIndex.load(tmp_path / "bm25.pkl")
    assert again.search("2025-26", "Makhana Board") == kw.search("2025-26", "Makhana Board")
    assert KeywordIndex.build([]).counts() == {}


def test_section_heading_is_searchable():
    kw = KeywordIndex.build(RECORDS)
    assert kw.search("2025-26", "direct taxes")[0][0] == "2025-26_p003"


# ----------------------------------------------------------------- embedding cache


def test_cache_embeds_once_then_serves_from_cache(tmp_path):
    emb, cache = FakeEmbedder(), EmbeddingCache(tmp_path / "e.parquet", "fake-model")
    mat, st = embed_records(RECORDS, emb, cache)
    assert mat.shape == (6, 32) and (st.embedded, st.cached) == (6, 0)
    cache.save({embed_key("fake-model", r["context_text"]) for r in RECORDS})

    emb2, cache2 = FakeEmbedder(), EmbeddingCache(tmp_path / "e.parquet", "fake-model")
    mat2, st2 = embed_records(RECORDS, emb2, cache2)
    assert (st2.embedded, st2.cached) == (0, 6) and emb2.embedded == []
    assert np.allclose(mat, mat2)


def test_changed_text_or_heading_re_embeds_only_that_paragraph(tmp_path):
    emb, cache = FakeEmbedder(), EmbeddingCache(tmp_path / "e.parquet", "fake-model")
    embed_records(RECORDS, emb, cache)
    changed = [dict(r) for r in RECORDS]
    changed[2]["context_text"] = changed[2]["context_text"].replace("Agriculture", "Farm Support")
    emb.embedded.clear()
    _, st = embed_records(changed, emb, cache)
    assert st.embedded == 1 and len(emb.embedded) == 1 and "Farm Support" in emb.embedded[0]


def test_cache_ignores_vectors_of_another_model_and_prunes_unused(tmp_path):
    emb, cache = FakeEmbedder(), EmbeddingCache(tmp_path / "e.parquet", "fake-model")
    embed_records(RECORDS, emb, cache)
    cache.save({embed_key("fake-model", RECORDS[0]["context_text"])})  # keep one only
    other = EmbeddingCache(tmp_path / "e.parquet", "other-model")
    assert other.vectors == {}
    assert len(EmbeddingCache(tmp_path / "e.parquet", "fake-model").vectors) == 1


def test_identical_texts_are_embedded_once(tmp_path):
    a, b = dict(RECORDS[0]), dict(RECORDS[0], id="x")
    emb = FakeEmbedder()
    mat, st = embed_records([a, b], emb, EmbeddingCache(tmp_path / "e.parquet", "fake-model"))
    assert st.embedded == 1 and len(emb.embedded) == 1 and np.allclose(mat[0], mat[1])


def test_empty_input_and_dimension_mismatch(tmp_path):
    emb = FakeEmbedder()
    cache = EmbeddingCache(tmp_path / "e.parquet", "fake-model")
    mat, st = embed_records([], emb, cache)
    assert mat.shape == (0, 32) and st.total == 0
    cache.vectors[embed_key("fake-model", RECORDS[0]["context_text"])] = np.zeros(7, np.float32)
    with pytest.raises(RuntimeError, match="cached vector size"):
        embed_records(RECORDS[:1], emb, cache)


def test_embedder_returning_wrong_count_is_an_error(tmp_path):
    class Bad(FakeEmbedder):
        def embed_passages(self, texts):
            return super().embed_passages(texts[:-1])

    with pytest.raises(RuntimeError, match="returned"):
        embed_records(RECORDS, Bad(), EmbeddingCache(tmp_path / "e.parquet", "fake-model"))


# ------------------------------------------------------------------------- Qdrant


def test_qdrant_filter_keeps_searches_inside_one_speech(tmp_path):
    emb = FakeEmbedder()
    vecs = emb.embed_passages([r["context_text"] for r in RECORDS])
    assert build_qdrant(tmp_path / "q", RECORDS, vecs) == 6
    client = open_qdrant(tmp_path / "q")
    try:
        hits = vector_search(client, emb.embed_query("Makhana Board in Bihar"), "2025-26", 5)
        assert hits[0][0] == "2025-26_p001"
        assert {i.split("_p")[0] for i, _ in hits} == {"2025-26"} and len(hits) == 3
        assert vector_search(client, emb.embed_query("anything"), "1999-00", 5) == []
    finally:
        client.close()


def test_qdrant_rejects_mismatched_inputs_and_ids_are_stable(tmp_path):
    with pytest.raises(ValueError):
        build_qdrant(tmp_path / "q", RECORDS, np.zeros((2, 4), np.float32))
    assert point_id("2025-26_p001") == point_id("2025-26_p001") != point_id("2025-26_p002")


# --------------------------------------------------------------------- build / publish


def test_build_creates_a_complete_published_version(data, cfg):
    res = build_index(data, cfg, FakeEmbedder(), today=date(2026, 12, 8))
    assert res.status == "built" and res.version == "v-20261208-1" and res.published
    v = data / "indexes" / res.version
    for part in ("paragraphs.parquet", "qdrant", "bm25.pkl", "version.json"):
        assert (v / part).exists()
    assert (data / "indexes" / "ACTIVE").read_text(encoding="utf-8") == "v-20261208-1\n"
    meta = json.loads((v / "version.json").read_text(encoding="utf-8"))
    assert meta["counts"] == {"2024-25": 3, "2025-26": 3} and meta["total_paragraphs"] == 6
    assert meta["models"] == {"embedding": "fake-model", "dimension": 32}
    assert meta["embedded_this_build"] == 6 and "2025-26" in meta["speech_pdf_sha256"]
    assert set(meta["paragraph_hashes"]) == {"2024-25", "2025-26"}
    assert not list((data / "indexes").glob(".building-*"))


def test_every_paragraph_has_one_vector_and_one_bm25_entry(data, cfg):
    build_index(data, cfg, FakeEmbedder())
    idx = load_active_index(data)
    try:
        n_vec = idx.qdrant().count("paragraphs", exact=True).count
        assert n_vec == len(idx.paragraphs) == sum(idx.keyword.counts().values()) == 6
        assert idx.keyword.counts() == {"2024-25": 3, "2025-26": 3}
    finally:
        idx.close()


def test_rebuild_without_changes_embeds_nothing_and_keeps_the_version(data, cfg):
    first = build_index(data, cfg, FakeEmbedder())
    emb = FakeEmbedder()
    second = build_index(data, cfg, emb)
    assert second.status == "unchanged" and second.version == first.version
    assert emb.embedded == [] and second.stats.embedded == 0
    assert versions.list_versions(data) == [first.version]


def test_forced_rebuild_uses_the_cache_and_gives_identical_hash_list(data, cfg):
    build_index(data, cfg, FakeEmbedder(), today=date(2026, 12, 8))
    emb = FakeEmbedder()
    res = build_index(data, cfg, emb, force=True, today=date(2026, 12, 8))
    assert res.version == "v-20261208-2" and res.stats.embedded == 0 and emb.embedded == []
    m1 = versions.read_version_json(data, "v-20261208-1")
    m2 = versions.read_version_json(data, "v-20261208-2")
    assert hash_list(m1) == hash_list(m2)


def test_changed_paragraph_builds_a_new_version_embedding_only_that_one(data, cfg):
    build_index(data, cfg, FakeEmbedder(), today=date(2026, 12, 8))
    changed = [dict(r) for r in RECORDS]
    changed[1] = rec("2024-25", 2, "The Model Skill Loan Scheme is revised again.", "Skilling")
    write_paragraphs(data, changed)
    emb = FakeEmbedder()
    res = build_index(data, cfg, emb, today=date(2026, 12, 8))
    assert res.status == "built" and res.stats.embedded == 1 and res.stats.cached == 5
    assert versions.active_version(data) == res.version == "v-20261208-2"


def test_no_publish_builds_but_leaves_active_alone(data, cfg):
    first = build_index(data, cfg, FakeEmbedder(), today=date(2026, 12, 8))
    res = build_index(data, cfg, FakeEmbedder(), force=True, publish_new=False,
                      today=date(2026, 12, 8))
    assert not res.published and versions.active_version(data) == first.version
    assert res.version in versions.list_versions(data)


def test_first_build_with_no_publish_leaves_no_active(data, cfg):
    build_index(data, cfg, FakeEmbedder(), publish_new=False)
    assert versions.active_version(data) is None
    with pytest.raises(IndexNotReady):
        load_active_index(data)


def test_failed_build_leaves_active_version_and_no_partial_folder(data, cfg):
    first = build_index(data, cfg, FakeEmbedder(), today=date(2026, 12, 8))

    class Bad(FakeEmbedder):
        def embed_passages(self, texts):
            return super().embed_passages(texts[:-1])

    changed = [dict(r) for r in RECORDS]
    changed[0] = rec("2024-25", 1, "Completely new text for the first paragraph.", "Space")
    write_paragraphs(data, changed)
    with pytest.raises(RuntimeError):
        build_index(data, cfg, Bad(), today=date(2026, 12, 8))
    assert versions.active_version(data) == first.version
    assert versions.list_versions(data) == [first.version]
    assert not list((data / "indexes").glob(".building-*"))


def test_count_mismatch_between_vectors_and_paragraphs_blocks_publishing(data, cfg, monkeypatch):
    import policytrail.index.build as b

    monkeypatch.setattr(b, "build_qdrant", lambda path, recs, vecs: (path.mkdir(), len(recs) - 1)[1])
    with pytest.raises(IndexBuildError, match="count mismatch"):
        build_index(data, cfg, FakeEmbedder())
    assert versions.active_version(data) is None
    assert not list((data / "indexes").glob(".building-*"))


def test_input_validation(data, cfg):
    (data / "processed" / "paragraphs.jsonl").unlink()
    with pytest.raises(IndexBuildError, match="missing"):
        read_paragraphs(data)
    write_paragraphs(data, [])
    with pytest.raises(IndexBuildError, match="empty"):
        read_paragraphs(data)
    write_paragraphs(data, [RECORDS[0], RECORDS[0]])
    with pytest.raises(IndexBuildError, match="duplicate"):
        read_paragraphs(data)
    bad = dict(RECORDS[0])
    del bad["context_text"]
    write_paragraphs(data, [bad])
    with pytest.raises(IndexBuildError, match="lacks fields"):
        read_paragraphs(data)


def test_content_digest_changes_with_text_model_and_part():
    base = content_digest(RECORDS, "m")
    assert base == content_digest(list(reversed(RECORDS)), "m")  # order independent
    assert base != content_digest(RECORDS, "other-model")
    changed = [dict(r) for r in RECORDS]
    changed[0]["part"] = "B"
    assert base != content_digest(changed, "m")


def test_old_versions_are_pruned_to_the_configured_number(data, cfg):
    cfg.index.keep_versions = 3
    for _ in range(5):
        build_index(data, cfg, FakeEmbedder(), force=True, today=date(2026, 12, 8))
    assert versions.list_versions(data) == ["v-20261208-3", "v-20261208-4", "v-20261208-5"]
    assert versions.active_version(data) == "v-20261208-5"


# --------------------------------------------------------------------- versions API


def _three_versions(data, cfg):
    for _ in range(3):
        build_index(data, cfg, FakeEmbedder(), force=True, today=date(2026, 12, 8))


def test_rollback_moves_active_back_and_loader_follows_it(data, cfg):
    _three_versions(data, cfg)
    assert versions.rollback(data) == "v-20261208-2"
    assert load_active_index(data).version == "v-20261208-2"
    assert versions.rollback(data) == "v-20261208-1"
    with pytest.raises(versions.VersionError, match="oldest"):
        versions.rollback(data)
    versions.publish(data, "v-20261208-3")  # roll forward again
    assert load_active_index(data).version == "v-20261208-3"


def test_rollback_without_active_and_publish_of_unknown_version(data, cfg):
    with pytest.raises(versions.VersionError, match="no active"):
        versions.rollback(data)
    _three_versions(data, cfg)
    for bad in ("v-20261208-99", "../etc", "latest"):
        with pytest.raises(versions.VersionError):
            versions.publish(data, bad)


def test_incomplete_folders_are_not_versions_and_never_published(data, cfg):
    build_index(data, cfg, FakeEmbedder(), today=date(2026, 12, 8))
    half = data / "indexes" / "v-20261209-1"
    half.mkdir()
    (half / "bm25.pkl").write_bytes(b"x")
    assert versions.list_versions(data) == ["v-20261208-1"]
    with pytest.raises(versions.VersionError):
        versions.publish(data, "v-20261209-1")
    assert versions.next_version_name(data, date(2026, 12, 9)) == "v-20261209-2"  # name not reused


def test_prune_never_removes_the_active_version(data, cfg):
    _three_versions(data, cfg)
    versions.publish(data, "v-20261208-1")
    removed = versions.prune(data, 1)
    assert "v-20261208-1" not in removed and "v-20261208-1" in versions.list_versions(data)
    assert versions.prune(data, 0) == []


def test_version_names_sort_numerically(data):
    root = data / "indexes"
    for n in (2, 10, 9):
        d = root / f"v-20261208-{n}"
        d.mkdir(parents=True)
        for f in ("version.json", "paragraphs.parquet", "bm25.pkl"):
            (d / f).write_text("x")
        (d / "qdrant").mkdir()
    assert versions.list_versions(data) == ["v-20261208-2", "v-20261208-9", "v-20261208-10"]


# ------------------------------------------------------------------------- loader


def test_loader_reads_only_the_active_version_and_restores_amounts(data, cfg):
    build_index(data, cfg, FakeEmbedder(), today=date(2026, 12, 8))
    idx = load_active_index(data)
    try:
        assert idx.version == "v-20261208-1" and idx.meta["total_paragraphs"] == 6
        p = idx.by_id["2024-25_p001"]
        assert p["amounts"][0]["text"] == "₹ 500 crore" and p["section"] == "Space"
        assert idx.by_id["2025-26_p003"]["part"] == "B"
        assert idx.speech_ids() == ["2024-25", "2025-26"]
        assert idx.qdrant() is idx.qdrant()
    finally:
        idx.close()
        idx.close()  # closing twice is safe


def test_loader_errors(data, cfg):
    with pytest.raises(IndexNotReady, match="policytrail index"):
        load_active_index(data)
    build_index(data, cfg, FakeEmbedder(), today=date(2026, 12, 8))
    (data / "indexes" / "ACTIVE").write_text("v-20261208-7\n")
    with pytest.raises(versions.VersionError, match="missing or incomplete"):
        load_active_index(data)


def test_active_pointing_at_a_missing_version_triggers_a_rebuild(data, cfg):
    (data / "indexes").mkdir(parents=True)
    (data / "indexes" / "ACTIVE").write_text("v-20200101-1\n")
    res = build_index(data, cfg, FakeEmbedder(), today=date(2026, 12, 8))
    assert res.status == "built" and versions.active_version(data) == res.version


# ----------------------------------------------------------------------- CLI + report


@pytest.fixture
def cli_env(data, monkeypatch):
    import policytrail.index.build as b
    import policytrail.settings as s

    monkeypatch.setattr(s, "DATA_DIR", data)
    monkeypatch.setattr(b, "FastEmbedder", lambda name, cache_dir=None: FakeEmbedder(name))
    return data


def test_cli_index_build_status_unchanged_and_rollback(cli_env, capsys):
    from policytrail.cli import main

    assert main(["index"]) == 0
    out = capsys.readouterr().out
    assert "Built v-" in out and "6 paragraphs, 6 embedded" in out and "published" in out
    assert main(["index"]) == 0
    assert "Unchanged" in capsys.readouterr().out
    assert main(["index", "--force"]) == 0
    assert "0 embedded, 6 from cache" in capsys.readouterr().out
    assert main(["index", "--status"]) == 0
    assert "active: v-" in capsys.readouterr().out
    assert main(["index", "--rollback"]) == 0
    assert "ACTIVE is now" in capsys.readouterr().out
    assert main(["index", "--rollback"]) == 2
    assert "Refused" in capsys.readouterr().out


def test_cli_index_no_publish_and_failure(cli_env, capsys):
    from policytrail.cli import main

    assert main(["index", "--no-publish"]) == 0
    assert "NOT published" in capsys.readouterr().out
    (cli_env / "processed" / "paragraphs.jsonl").unlink()
    assert main(["index"]) == 1
    assert "Index build failed" in capsys.readouterr().out


def test_cli_memory_without_an_index_is_refused(cli_env, capsys):
    from policytrail.cli import main

    assert main(["index", "--memory"]) == 2
    assert "Refused" in capsys.readouterr().out


def test_memory_report_budget_logic():
    ok = MemoryReport([("a", 100.0), ("b", 399.0)])
    bad = MemoryReport([("a", 100.0), ("b", 401.0)])
    assert ok.ok and not bad.ok and bad.peak_mb == 401.0
    assert "within budget" in ok.render() and "OVER BUDGET" in bad.render()


def test_phase2_output_feeds_phase3_unchanged(data, cfg):
    """Every field Phase 2 writes that Phase 3 needs is present in a real Phase 2 record."""
    from policytrail.index.build import REQUIRED

    first_line = (DATA_DIR / "processed" / "paragraphs.jsonl").read_text(
        encoding="utf-8").splitlines()[0]
    real = json.loads(first_line)
    assert set(REQUIRED) <= real.keys()
