"""PolicyTrail command line."""

from __future__ import annotations

import argparse
import os
import sys

from . import __version__

PLACEHOLDERS = {
    "eval": "Run the evaluation and ablation (Phase 8)",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="policytrail",
        description="PolicyTrail: track a theme across Union Budget speeches.",
    )
    parser.add_argument("--version", action="version", version=f"policytrail {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    sync = sub.add_parser("sync", help="Discover, check and download speech PDFs (Phase 1)")
    sync.add_argument("--dry-run", action="store_true",
                      help="check the site only: download nothing, write nothing")
    sync.add_argument("--now", action="store_true", help="manual run (the default trigger)")
    sync.add_argument("--import-local", action="store_true",
                      help="register PDFs loose in data/raw/ into the manifest layout")

    ing = sub.add_parser("ingest", help="Clean speeches (Phase 1) and split them into paragraphs (Phase 2)")
    ing.add_argument("--speech", action="append", help="only this speech id (repeatable)")
    ing.add_argument("--force", action="store_true", help="re-clean even if unchanged")
    ing.add_argument("--all", action="store_true", help="include speeches outside the window")

    idx = sub.add_parser("index", help="Embed paragraphs and build the versioned index (Phase 3)")
    idx.add_argument("--no-publish", action="store_true", help="build only; ACTIVE is not changed")
    idx.add_argument("--force", action="store_true", help="build a new version even if nothing changed")
    idx.add_argument("--rollback", action="store_true", help="point ACTIVE at the previous version")
    idx.add_argument("--status", action="store_true", help="show versions and the active one")
    idx.add_argument("--memory", action="store_true",
                     help="measure memory with index + models loaded, write eval/memory_report.md")

    ask = sub.add_parser("ask", help="Find where a theme appears in every speech (Phase 4; answers: Phase 5)")
    ask.add_argument("theme", nargs="?", help="the theme, e.g. 'Artificial Intelligence'")
    ask.add_argument("--retrieval-only", action="store_true",
                     help="print the retrieved paragraphs and decisions, no generated answer")
    ask.add_argument("--no-llm", action="store_true", help="skip Groq (expansion and borderline checks)")
    ask.add_argument("--why", action="store_true", help="show the closest paragraphs and audit notes")
    ask.add_argument("--extractive", action="store_true", help="quotes-only mode: zero Groq calls")

    sub.add_parser("eval-guardrails", help="Red-team, neutrality and citation checks (Phase 6)")
    sub.add_parser("atlas", help="Build the theme atlas (retrieval-only, zero LLM calls) (Phase 5)")
    sub.add_parser("schemes", help="Build the cross-year scheme graph (Phase 5)")
    srv = sub.add_parser("serve", help="Start the API server (Phase 5)")
    srv.add_argument("--host", default=os.environ.get("POLICYTRAIL_HOST", "0.0.0.0" if "PORT" in os.environ else "127.0.0.1"))
    srv.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))  # Render sets PORT
    srv.add_argument("--no-llm", action="store_true", help="quotes-only: never call Groq",
                     default=os.environ.get("POLICYTRAIL_NO_LLM", "") == "1")

    ev = sub.add_parser("eval-retrieval",
                        help="Calibrate the relevance gate and measure retrieval on the gold set (Phase 4)")
    ev.add_argument("--write-config", action="store_true",
                    help="write the calibrated threshold and band into config/policytrail.yaml")
    ev.add_argument("--no-latency", action="store_true", help="skip the timing runs")

    for name, help_text in PLACEHOLDERS.items():
        sub.add_parser(name, help=help_text)
    return parser


def _cmd_sync(args) -> int:
    from .settings import DATA_DIR, load_settings
    from .sync.engine import RunLocked, SyncEngine

    engine = SyncEngine(DATA_DIR, load_settings())
    try:
        if args.import_local:
            summary = engine.import_local()
        else:
            trigger = "schedule" if os.environ.get("GITHUB_EVENT_NAME") == "schedule" else "manual"
            summary = engine.run(dry_run=args.dry_run, trigger=trigger)
    except RunLocked as exc:
        print(f"Refused: {exc}.")
        return 2
    print(summary.render())
    return 1 if summary.status == "failed" or (summary.rejected and args.import_local) else 0


def _cmd_ingest(args) -> int:
    from .ingest.pipeline import run_clean
    from .settings import DATA_DIR, load_settings

    cfg = load_settings()
    results = run_clean(
        DATA_DIR, cfg.window.financial_years, args.speech, args.force, args.all)
    for sid, r in results.items():
        if isinstance(r, str):
            print(f"{sid}: {r}")
        else:
            print(f"{sid}: {r.raw_lines} raw -> {r.clean_lines} clean lines "
                  f"(page numbers {r.page_numbers_removed}, headers/footers "
                  f"{r.header_footer_removed}, split words repaired "
                  f"{r.hyphen_joined + r.hyphen_kept}, rupee signs repaired "
                  f"{r.rupee_glyphs_repaired})")
    print("Report: data/processed/clean_report.md")

    from .ingest.paragraphs import run_segment

    outcomes = run_segment(
        DATA_DIR, cfg.window.financial_years, cfg.ingestion.expected_paragraphs,
        cfg.ingestion.expected_tolerance, cfg.ingestion.max_para_gap_warning,
        args.speech, args.all)
    failed = 0
    for sid, o in outcomes.items():
        if o.status == "skipped":
            print(f"{sid}: paragraphs skipped ({o.detail})")
            continue
        failed += o.status == "failed"
        print(f"{sid}: {o.status}, {o.paragraphs} paragraphs (last no. {o.last_para_no}), "
              f"{o.multi_page} across a page break, {o.headings} headings, {o.amounts} amounts"
              + (f"  ERRORS: {o.detail}" if o.status == "failed" else ""))
    print("Paragraphs: data/processed/paragraphs.jsonl   Report: data/processed/ingest_report.md")
    return 1 if failed else 0


def _cmd_index(args) -> int:
    from .index import versions
    from .settings import DATA_DIR, ROOT, load_settings

    cfg = load_settings()
    if args.status:
        active = versions.active_version(DATA_DIR)
        for v in versions.list_versions(DATA_DIR):
            print(f"{'*' if v == active else ' '} {v}")
        print(f"active: {active or 'none'}")
        return 0
    if args.rollback:
        try:
            print(f"ACTIVE is now {versions.rollback(DATA_DIR)}")
        except versions.VersionError as exc:
            print(f"Refused: {exc}.")
            return 2
        return 0
    if args.memory:
        from .index.loader import IndexNotReady
        from .index.memory import measure

        try:
            rep = measure(DATA_DIR, cfg.models.embedding, cfg.models.reranker)
        except IndexNotReady as exc:
            print(f"Refused: {exc}.")
            return 2
        out = ROOT / "eval" / "memory_report.md"
        out.parent.mkdir(exist_ok=True)
        out.write_text(rep.render(), encoding="utf-8")
        print(rep.render())
        return 0 if rep.ok else 1

    from .index.build import IndexBuildError, build_index

    try:
        res = build_index(DATA_DIR, cfg, publish_new=not args.no_publish, force=args.force)
    except IndexBuildError as exc:
        print(f"Index build failed: {exc}. The active version is unchanged.")
        return 1
    total = sum(res.counts.values())
    if res.status == "unchanged":
        print(f"Unchanged: {res.version} already matches the paragraphs ({total} paragraphs, "
              "0 embedded). Use --force to build a new version anyway.")
        return 0
    print(f"Built {res.version}: {total} paragraphs, {res.stats.embedded} embedded, "
          f"{res.stats.cached} from cache; "
          + ("published (ACTIVE updated)." if res.published else "NOT published (--no-publish)."))
    for sid, n in res.counts.items():
        print(f"  {sid}: {n}")
    if res.pruned:
        print(f"Removed old versions: {', '.join(res.pruned)}")
    return 0


def _cmd_ask(args) -> int:
    from .index.loader import IndexNotReady
    from .online.expand import expand_theme, load_themes
    from .online.factory import expansion_client, make_engine
    from .settings import DATA_DIR, load_settings

    if not args.theme:
        print("Give a theme, e.g.: policytrail ask \"Artificial Intelligence\" --retrieval-only")
        return 2
    cfg = load_settings()
    if not args.retrieval_only:
        return _ask_timeline(args, cfg)
    try:
        engine = make_engine(DATA_DIR, cfg, use_llm=not args.no_llm)
    except (IndexNotReady, ValueError) as exc:
        print(f"Refused: {exc}.")
        return 2
    try:
        client = None if args.no_llm else expansion_client(cfg, DATA_DIR)
        ex = expand_theme(args.theme, load_themes(), client)
        res = engine.run(ex)
    finally:
        engine.handle.close()
    print(f"Theme: {res.canonical}  (terms from {res.expansion_source}: {', '.join(res.terms[:8])}"
          f"{'...' if len(res.terms) > 8 else ''})")
    print(f"Index {res.index_version}; threshold {res.threshold:.2f}; {res.seconds:.1f} s"
          f"{f'; {res.judge_calls} borderline check(s)' if res.judge_calls else ''}\n")
    for s in res.speeches:
        print(f"== {s.label} [{s.speech_id}]  {s.status.replace('_', ' ').upper()}  (confidence {s.confidence})")
        for p in s.paragraphs:
            print(f"   para {p.para_no} (p.{p.page_start}) score {p.fused:.1f}: "
                  f"{' '.join(p.text.split())[:160]}")
        if s.status == "no_mention" or args.why:
            print(f"   {s.reason}")
            for p in s.closest:
                print(f"   closest: para {p.para_no} ({p.fused:.1f}): {' '.join(p.text.split())[:110]}")
            for n in s.audit[:4]:
                print(f"   audit: {n.text}")
    return 0


def _print_timeline(tl: dict) -> None:
    print(f"\nTheme: {tl['canonical_theme']}   [{tl['answer_mode']} mode, {tl['llm_calls']} LLM call(s), "
          f"{tl['timings']['total_s']} s{', cached' if tl.get('cached') else ''}]")
    print(f"Search terms ({tl['expansion_source']}): {', '.join(tl['expanded_terms'][:10])}")
    print(tl["coverage"]["line"] + "\n")
    for s in tl["speeches"]:
        print(f"== {s['label']}  {s['status'].replace('_', ' ').upper()} (confidence {s['confidence']})")
        for it in s["items"]:
            print(f"   - {it['statement']}  {it['citation']}")
            if it["source"] == "llm":
                print(f"       quote: \"{it['quote'][:200]}\"")
        if s["status"] == "no_mention":
            print(f"   {s['reason']}")
            for c in s["closest"]:
                print(f"   closest: {c['citation']} ({c['score']}): {' '.join(c['text'].split())[:100]}")
        for n in s["audit"][:3]:
            print(f"   audit: {n}")
        for r in s.get("removed", []):
            print(f"   removed: {r['reason']}")
    print("\n" + tl["disclaimer"])


def _ask_timeline(args, cfg) -> int:
    from .index.loader import IndexNotReady
    from .online.factory import build_service
    from .settings import DATA_DIR

    try:
        service = build_service(DATA_DIR, cfg, use_llm=not args.no_llm)
    except (IndexNotReady, ValueError) as exc:
        print(f"Refused: {exc}.")
        return 2
    try:
        out = service.answer(args.theme, "extractive" if args.extractive else "auto")
    finally:
        service.handle.close()
    if out["status"] in {"refused", "not_found"}:
        print(out["message"])
        return 0
    if out["status"] == "paragraph":
        p = out["paragraph"]
        print(f"{p['citation']}  (pp. {p['page_start']}-{p['page_end']}, Part {p['part']})\n{p['text']}")
        return 0
    if out["status"] == "refused_with_timeline":
        print(out["message"])
    for tl in out["timelines"]:
        _print_timeline(tl)
    if out.get("intersection") is not None:
        print(f"\nSpeeches mentioning all themes: {', '.join(out['intersection']) or 'none'}")
    return 0


def _cmd_atlas(args) -> int:
    from .index.atlas import build_atlas, save_atlas
    from .online.factory import make_engine
    from .settings import DATA_DIR, load_settings

    engine = make_engine(DATA_DIR, load_settings(), use_llm=False)
    try:
        atlas = build_atlas(engine, progress=print)
        save_atlas(engine.handle, atlas)
    finally:
        engine.handle.close()
    print(f"Atlas for {len(atlas['themes'])} themes x {len(atlas['speeches'])} speeches saved "
          f"({atlas['seconds']} s, 0 LLM calls).")
    return 0


def _cmd_schemes(args) -> int:
    from .index.loader import load_active_index
    from .ingest.schemes import build_graph, save_graph
    from .settings import DATA_DIR

    handle = load_active_index(DATA_DIR)
    try:
        g = build_graph(handle.paragraphs)
        save_graph(g, handle.path / "graph.json")
    finally:
        handle.close()
    multi = sum(1 for by in g.mentions.values() if len(by) > 1)
    print(f"{len(g.mentions)} schemes, {multi} appear in more than one speech -> graph.json")
    return 0


def _cmd_serve(args) -> int:
    import uvicorn

    from .api.main import create_app
    from .online.factory import build_service
    from .settings import DATA_DIR, load_settings

    cfg = load_settings()
    service = build_service(DATA_DIR, cfg, use_llm=not args.no_llm)
    from .online.ratelimit import RateLimiter

    app = create_app(service, RateLimiter(cfg.rate_limit.timeline_requests_per_minute))
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def _cmd_eval_retrieval(args) -> int:
    from .evaluation.runner import run_eval
    from .settings import DATA_DIR, load_settings

    report = run_eval(DATA_DIR, load_settings(), write_config=args.write_config,
                      latency=not args.no_latency)
    print(report)
    print("\nReport: eval/retrieval_report.md" + ("   Config updated." if args.write_config else ""))
    return 0


def load_settings_cached():
    from .settings import load_settings

    return load_settings()


def main(argv: list[str] | None = None) -> int:
    # Windows consoles default to cp1252, which cannot print "₹" or curly quotes from the speeches
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and (stream.encoding or "").lower().replace("-", "") != "utf8":
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    if args.command == "sync":
        return _cmd_sync(args)
    if args.command == "ingest":
        return _cmd_ingest(args)
    if args.command == "index":
        return _cmd_index(args)
    if args.command == "ask":
        return _cmd_ask(args)
    if args.command == "eval-retrieval":
        return _cmd_eval_retrieval(args)
    if args.command == "eval-guardrails":
        from .evaluation.guardrails import run_guardrail_eval
        from .settings import DATA_DIR

        print(run_guardrail_eval(DATA_DIR, load_settings_cached()))
        return 0
    if args.command == "atlas":
        return _cmd_atlas(args)
    if args.command == "schemes":
        return _cmd_schemes(args)
    if args.command == "serve":
        return _cmd_serve(args)
    print(f"'{args.command}' is not implemented yet ({PLACEHOLDERS[args.command]}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
