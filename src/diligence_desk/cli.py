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
    ask = sub.add_parser("ask", help="answer a question from the data room, every claim cited and checked")
    ask.add_argument("question")
    ask.add_argument("--model", default="claude-sonnet-5-5")
    ask.add_argument("--top", type=int, default=5)
    qe = sub.add_parser(
        "qa-eval", help='cross-contract "which contracts" QA eval, v1 (retrieval) vs v2 (+schedule)'
    )
    qe.add_argument("--version", choices=["v1", "v2"], required=True)
    qe.add_argument("--gold", default="data/gold.json")
    qe.add_argument("--out", default="evals")
    qe.add_argument("--model", default="claude-sonnet-5-5")
    exp = sub.add_parser("export", help="red-flag report (XLSX + DOCX) from approved fields only")
    exp.add_argument("--run", default="latest")
    exp.add_argument("--out", default="reports")
    sub.add_parser("verify-log", help="recompute the review log's hash chain; exits 1 if it is broken")
    sub.add_parser(
        "reembed", help="embed every chunk with its document title in front (contextual retrieval)"
    )
    rev = sub.add_parser(
        "retrieval-eval", help="hit@k for vector, keyword and hybrid search vs the answer key"
    )
    rev.add_argument("--gold", default="data/gold.json")
    rev.add_argument("--k", type=int, default=5)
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
    if args.command == "qa-eval":
        from diligence_desk.qa_eval import run as run_qa_eval

        gold = json.loads(Path(args.gold).read_text(encoding="utf-8"))["contracts"]
        for k, v in run_qa_eval(args.version, gold, Path(args.out), args.model).items():
            print(f"{k:<22} {v}")
        return 0
    if args.command == "export":
        return run_export(args.run, Path(args.out))
    if args.command == "verify-log":
        from diligence_desk.db import get_engine
        from diligence_desk.review import verify

        ok, message, n = verify(get_engine())
        print(f"{n} entries: {message}")
        return 0 if ok else 1
    if args.command == "reembed":
        from diligence_desk.config import get_settings
        from diligence_desk.db import get_engine
        from diligence_desk.embed import make_embedder
        from diligence_desk.search import reembed_contextual

        print(f"re-embedded {reembed_contextual(get_engine(), make_embedder(get_settings()))} chunks")
        return 0
    if args.command == "ask":
        return run_ask(args.question, args.model, args.top)
    if args.command == "retrieval-eval":
        return run_retrieval_eval(Path(args.gold), args.k)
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


def run_ask(question: str, model: str, top: int) -> int:
    from diligence_desk.config import get_settings
    from diligence_desk.db import get_engine
    from diligence_desk.embed import make_embedder
    from diligence_desk.flows import make_model
    from diligence_desk.qa import answer_question, make_agent
    from diligence_desk.search import search

    hits = search(get_engine(), make_embedder(get_settings()), question, limit=top)
    result = answer_question(make_agent(make_model(model)), question, hits)
    print(result.shown)
    for c in result.claims:
        print(f'  [{c.source}] "{c.quote}"  (verified word for word)')
    for c in result.dropped:
        print(f"  DROPPED (quote not in {c.passage}): {c.text}")
    print("retrieved:", ", ".join(result.passages))
    return 0


def run_retrieval_eval(gold_path: Path, k: int) -> int:
    from diligence_desk.config import get_settings
    from diligence_desk.db import get_engine
    from diligence_desk.embed import make_embedder
    from diligence_desk.retrieval_eval import evaluate

    gold = json.loads(gold_path.read_text(encoding="utf-8"))["contracts"]
    for key, value in evaluate(get_engine(), make_embedder(get_settings()), gold, k).items():
        print(f"{key:<24} {value}")
    return 0


def run_export(run: str, out_dir: Path) -> int:
    from diligence_desk.db import get_engine
    from diligence_desk.report import ExportRefused, load, to_docx, to_xlsx

    try:
        report = load(get_engine(), run)
    except ExportRefused as exc:
        print(f"export refused: {exc}", file=sys.stderr)
        return 1
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = out_dir / f"red-flags_{report.run_id}"
    stem.with_suffix(".xlsx").write_bytes(to_xlsx(report))
    stem.with_suffix(".docx").write_bytes(to_docx(report))
    print(
        f"{len(report.approved)} approved fields, {len(report.flags)} red flags, "
        f"{len(report.pending)} pending review -> {stem}.xlsx / .docx"
    )
    return 0
