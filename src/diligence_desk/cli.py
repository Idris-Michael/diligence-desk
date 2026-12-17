"""`ddesk` command line."""

from __future__ import annotations

import argparse
import sys

from diligence_desk import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ddesk", description="Due-diligence data-room assistant")
    parser.add_argument("--version", action="version", version=f"ddesk {__version__}")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("migrate", help="create or upgrade the database schema")
    ingest = sub.add_parser("ingest", help="parse, OCR, chunk, embed and store a data room (Prefect flow)")
    ingest.add_argument("--room", default="data/room")
    ingest.add_argument("--force", action="store_true", help="re-ingest files that have not changed")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help(sys.stderr)
        return 2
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
    return 2  # pragma: no cover  (argparse rejects unknown commands)
