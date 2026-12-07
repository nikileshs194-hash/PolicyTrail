"""Phase 7: the endpoints the UI relies on, SPA serving, and path safety."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from policytrail.api.main import UI_DIST, create_app
from policytrail.settings import DATA_DIR, ROOT


@pytest.fixture(scope="module")
def service():
    if not (DATA_DIR / "indexes" / "ACTIVE").exists():
        pytest.skip("no built index")
    from policytrail.online.factory import build_service
    from policytrail.settings import load_settings

    svc = build_service(DATA_DIR, load_settings(), use_llm=False)
    yield svc
    svc.handle.close()


@pytest.fixture
def ui(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "index.html").write_text("<html><body>SPA</body></html>")
    (tmp_path / "favicon.svg").write_text("<svg/>")
    return tmp_path


def test_themes_and_speeches(service):
    c = TestClient(create_app(service, ui_dir=None))
    themes = c.get("/api/themes").json()["themes"]
    assert len(themes) >= 30 and all(t["name"] for t in themes)
    assert len({t["name"] for t in themes}) == len(themes)
    sp = c.get("/api/speeches").json()["speeches"]
    assert [s["speech_id"] for s in sp] == ["2022-23", "2023-24", "2024-25-interim", "2024-25", "2025-26", "2026-27"]
    assert all(s["paragraphs"] and s["sha256"] and s["date"] for s in sp)


def test_amounts_are_structured(service):
    out = service.answer("Railways", "extractive")
    amounts = [a for s in out["timelines"][0]["speeches"] for it in s["items"] for a in it["amounts"]]
    assert amounts and all({"text", "kind"} <= set(a) for a in amounts)


def test_source_pdf_only_for_indexed_sha(service):
    c = TestClient(create_app(service, ui_dir=None))
    sp = c.get("/api/speeches").json()["speeches"][0]
    ok = c.get(f"/api/source/{sp['speech_id']}/{sp['sha256']}.pdf")
    assert ok.status_code == 200 and ok.headers["content-type"] == "application/pdf" and ok.content[:4] == b"%PDF"
    assert c.get(f"/api/source/{sp['speech_id']}/{'0' * 64}.pdf").status_code == 404
    assert c.get(f"/api/source/nope/{sp['sha256']}.pdf").status_code == 404
    assert c.get("/api/source/2022-23/..%2f..%2fREADME.pdf").status_code == 404


def test_evaluation_endpoint_reads_measured_results(service):
    c = TestClient(create_app(service, ui_dir=None))
    body = c.get("/api/evaluation").json()
    assert body["index_version"] == service.handle.version
    if body["retrieval"]:
        m = body["retrieval"]["metrics"]["accuracy"]
        assert m["ci"][0] <= m["value"] <= m["ci"][1]
        assert body["retrieval"]["gold"]["pairs"] == 180
    if body["guardrails"]:
        assert body["guardrails"]["citations"]["valid"] == body["guardrails"]["citations"]["checked"]
    assert (ROOT / "eval" / "results").exists() or body["retrieval"] is None


def test_spa_serving_and_fallback(service, ui):
    c = TestClient(create_app(service, ui_dir=ui))
    for path in ("/", "/ask", "/atlas", "/accuracy", "/anything/deep"):
        r = c.get(path)
        assert r.status_code == 200 and "SPA" in r.text
    assert c.get("/assets/app.js").status_code == 200
    assert c.get("/favicon.svg").status_code == 200
    assert c.get("/api/nope").status_code == 404                      # unknown API never returns the SPA
    assert c.get("/api/health").json()["status"] == "ok"


def test_spa_path_traversal_is_blocked(service, ui, tmp_path_factory):
    secret = tmp_path_factory.mktemp("outside") / "secret.txt"
    secret.write_text("TOPSECRET")
    c = TestClient(create_app(service, ui_dir=ui))
    for p in ("/../secret.txt", "/..%2fsecret.txt", "/%2e%2e/%2e%2e/secret.txt", f"/{secret}"):
        r = c.get(p)
        assert "TOPSECRET" not in r.text


def test_api_only_when_no_ui(service):
    c = TestClient(create_app(service, ui_dir=None))
    assert c.get("/").status_code == 404


def test_committed_build_exists_and_is_served(service):
    assert (UI_DIST / "index.html").exists(), "run `npm run build` in ui/ and commit the output"
    c = TestClient(create_app(service))
    html = c.get("/ask?q=Railways").text
    assert '<div id="root">' in html
    js = [p for p in (UI_DIST / "assets").glob("index-*.js")]
    assert js and c.get(f"/assets/{js[0].name}").status_code == 200


def test_evaluation_json_files_are_valid_if_present():
    for name in ("retrieval.json", "guardrails.json"):
        f = ROOT / "eval" / "results" / name
        if f.exists():
            json.loads(f.read_text(encoding="utf-8"))
