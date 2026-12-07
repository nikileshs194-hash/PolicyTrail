"""PolicyTrail command line."""

from __future__ import annotations

import argparse
import os
import sys

from . import __version__

PLACEHOLDERS = {
    "ask": "Ask for a theme timeline (Phases 4-5)",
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


def main(argv: list[str] | None = None) -> int:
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
    print(f"'{args.command}' is not implemented yet ({PLACEHOLDERS[args.command]}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
