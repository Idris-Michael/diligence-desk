"""`ddesk` command line."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from diligence_desk import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ddesk", description="Due-diligence data-room assistant")
    parser.add_argument("--version", action="version", version=f"ddesk {__version__}")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("migrate", help="create or upgrade the database schema")
    ingest = sub.add_parser("ingest", help="parse, OCR, chunk, embed and store a data room (Prefect flow)")
    ingest.add_argument("--room", default="data/room")
    ingest.add_argument("--force", action="store_true", help="re-ingest files that have not changed")
    extract = sub.add_parser("extract", help="run the extraction agent on the contracts (Prefect flow)")
    extract.add_argument("--contracts", nargs="*", help="index numbers, e.g. C01 C07 (default: all)")
    extract.add_argument("--model", default="claude-sonnet-5-5")
    ev = sub.add_parser("eval", help="score an extraction run against the answer key")
    ev.add_argument("--run", default="latest")
    ev.add_argument("--gold", default="data/gold.json")
    ev.add_argument("--out", default="runs", help="folder for the full JSON report")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help(sys.stderr)
        return 2
    # PydanticAI prints a banner and checks for updates over the network unless told not to.
    os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
    os.environ.setdefault("PYDANTIC_AI_NO_VERSION_CHECK", "1")
    # Imported here so `ddesk --help` stays fast and needs no database.
    if args.command == "migrate":
        from diligence_desk.db import get_engine
        from diligence_desk.store import migrate

        migrate(get_engine())
        print("schema up to date")
        return 0
    if args.command == "ingest":
        from diligence_desk.flows import ingest_room

        report = ingest_room(room=args.room, force=args.force, fail_on_error=False)
        print(report.model_dump_json(indent=2))
        return 1 if report.failed else 0
    if args.command == "extract":
        from diligence_desk.flows import extract_room

        ex = extract_room(contracts=args.contracts, model_name=args.model, fail_on_error=False)
        print(ex.model_dump_json(indent=2))
        return 1 if ex.failed else 0
    if args.command == "eval":
        return run_eval(args.run, Path(args.gold), Path(args.out))
    return 2  # pragma: no cover  (argparse rejects unknown commands)


def run_eval(run: str, gold_path: Path, out_dir: Path) -> int:
    from diligence_desk.db import get_engine
    from diligence_desk.evaluate import score
    from diligence_desk.results import load_run, resolve_run

    engine = get_engine()
    run_id = resolve_run(engine, run)
    _, fields = load_run(engine, run_id)
    gold = json.loads(gold_path.read_text(encoding="utf-8"))["contracts"]
    report = score(run_id, fields, gold)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"eval_{run_id}.json"
    out.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    for k, v in report.summary().items():
        print(f"{k:<40} {v}")
    print(f"full report: {out}")
    return 0 if report.gate_passed else 1
