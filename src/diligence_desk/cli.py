"""`ddesk` command line. Subcommands (ingest, extract, eval, export) arrive with their steps."""

from __future__ import annotations

import argparse
import sys

from diligence_desk import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ddesk", description="Due-diligence data-room assistant")
    parser.add_argument("--version", action="version", version=f"ddesk {__version__}")
    parser.add_subparsers(dest="command")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help(sys.stderr)
        return 2
    return 0  # pragma: no cover  (no subcommands yet)
