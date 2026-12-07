from pathlib import Path

from policytrail.cli import PLACEHOLDERS, build_parser, main
from policytrail.settings import ROOT, load_settings


def test_config_loads_and_is_valid():
    s = load_settings()
    assert s.window.financial_years == 5
    assert s.retrieval.rrf_k == 60
    assert s.models.embedding == "BAAI/bge-small-en-v1.5"
    # calibrated by `policytrail eval-retrieval` (Phase 4)
    assert s.retrieval.relevance_threshold is not None
    assert s.retrieval.borderline_band[0] < s.retrieval.relevance_threshold


def test_env_reference_is_expanded(monkeypatch):
    monkeypatch.setenv("POLICYTRAIL_LLM_GENERATE", "test-model")
    assert load_settings().models.llm_generate == "test-model"


def test_cli_lists_all_subcommands():
    help_text = build_parser().format_help()
    for name in [*PLACEHOLDERS, "sync", "ingest"]:
        assert name in help_text


def test_cli_placeholder_runs(capsys):
    assert main(["eval"]) == 0
    assert "not implemented yet" in capsys.readouterr().out


def test_env_file_is_gitignored():
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".env" in ignore
    assert Path(ROOT / ".env.example").exists()


def test_all_six_speech_pdfs_present():
    # Phase 1 moves them into data/raw/<speech_id>/<sha256>.pdf
    assert len(list((ROOT / "data" / "raw").rglob("*.pdf"))) == 6
