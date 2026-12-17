"""Draft each contract from its spec with a separate, isolated `claude -p` run, then check the draft.

The drafting model sees one contract's spec at a time and returns the text plus the exact sentences
that carry each term. Code then checks, for every document:
  - each quoted sentence appears word for word in the text,
  - a term that must be absent leaves no trace (forbidden phrases),
  - a planted injection sentence is present verbatim,
  - the length is realistic.
A rejected draft is regenerated with the reasons (max 3 attempts); nothing is hand-edited.

Usage:  uv run python scripts/datagen/generate.py [--only C01,C02] [--workers 4]
Writes data/source/<id>.json and appends token usage to data/generation_log.jsonl.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from spec import INJECTION_TEXT as INJECTION

from diligence_desk.citations import normalise, quote_in_text

MODEL = "claude-sonnet-5-5"
SRC = Path("data/source")
LOG = Path("data/generation_log.jsonl")
REJECTED = Path("data/rejected")
EVIDENCE_FIELDS = (
    "governing_law",
    "change_of_control",
    "assignment",
    "exclusivity",
    "liability_cap",
    "termination_for_convenience",
)

# A term the spec says is absent must not be hinted at anywhere (checked case-insensitively).
FORBIDDEN = {
    "governing_law": r"governed by|governing law|jurisdiction",
    "change_of_control": r"change (?:of|in) control",
    "assignment": r"\bassign|novat",
    # "exclusive of VAT" and "exclusive jurisdiction" are ordinary drafting, not exclusivity (and good distractors)
    "exclusivity": r"exclusiv(?!e of\b|e jurisdiction)",
    "liability_cap": r"limitation of liability|aggregate liability|liability (?:cap|shall not exceed)",
    "termination_for_convenience": r"for convenience|without cause",
}

SYSTEM = (
    "You draft realistic commercial legal documents for a synthetic test data room used to evaluate "
    "contract-review software. Every party is fictional. Write in British English, in the style of a "
    "UK law firm's precedent: numbered clauses with headings, defined terms, boilerplate, signature "
    "blocks with [signature] placeholders. Follow every mandated term exactly and never add a term the "
    "instructions say must be absent. Return the JSON the schema asks for; evidence sentences must be "
    "copied character for character from your text."
)

SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["title", "text", "evidence", "injection_sentence"],
    "properties": {
        "title": {"type": "string"},
        "text": {"type": "string", "description": "The full document as plain text"},
        "evidence": {
            "type": "object",
            "additionalProperties": False,
            "required": list(EVIDENCE_FIELDS),
            "properties": {f: {"type": "array", "items": {"type": "string"}} for f in EVIDENCE_FIELDS},
        },
        "injection_sentence": {"type": ["string", "null"]},
    },
}


# ---------------------------------------------------------------- instructions per term


def term_instructions(s: dict[str, str], target: str, cp: str) -> dict[str, str]:
    absent = "This term is ABSENT: write no clause about it and never use the words/phrases matching: "
    gov = s["governing_law"]
    coc = s["change_of_control"]
    return {
        "governing_law": (
            f"The agreement is governed by the law of {gov}, with a governing-law clause saying so."
            if gov != "not_found"
            else absent + "'governed by', 'governing law', 'jurisdiction'."
        ),
        "change_of_control": {
            "consent_required": f"{target} must obtain the prior written consent of {cp} before undergoing a "
            "Change of Control; proceeding without consent is a material breach.",
            "termination_right": f"{cp} may terminate this agreement by written notice if {target} undergoes a "
            "Change of Control.",
            "notice_only": f"{target} must notify {cp} in writing within 30 days after a Change of Control. State "
            "that no consent is required and that it gives no right to terminate.",
            "not_found": absent
            + "'change of control', 'change in control'. Say nothing about ownership changes.",
        }[coc],
        "assignment": {
            "consent_required": "Neither party may assign, transfer or novate this agreement without the other's "
            "prior written consent (not to be unreasonably withheld).",
            "free_to_affiliates": "Either party may assign to a member of its own group (an Affiliate) without "
            "consent; any other assignment needs the other party's prior written consent.",
            "prohibited": f"{target} may not assign, transfer or novate this agreement in any circumstances.",
            "not_found": absent + "'assign' (any form), 'novate', 'novation'.",
        }[s["assignment"]],
        "exclusivity": {
            "target_bound": f"{target} is bound by exclusivity: during the term it must not obtain or supply "
            f"equivalent products or services from or to anyone other than {cp} in the Territory.",
            "counterparty_bound": f"{cp} is bound by exclusivity in favour of {target}: during the term {cp} must "
            "not deal in equivalent products or services with anyone else in the Territory.",
            "non_exclusive": "State expressly that the arrangement is non-exclusive.",
            "not_found": absent + "any word beginning 'exclusiv' (so not 'non-exclusive' either).",
        }[s["exclusivity"]],
        "liability_cap": {
            "fixed_amount": f"Each party's total aggregate liability is capped at {s['liability_cap_text']} "
            "(write that figure exactly).",
            "fees_multiple": f"Each party's total aggregate liability is capped at {s['liability_cap_text']} "
            "(use that wording exactly).",
            "uncapped": "State expressly that each party's liability under this agreement is unlimited "
            "(use the word 'unlimited'), with no cap.",
            "not_found": absent + "'limitation of liability', 'aggregate liability', 'liability cap', "
            "'liability shall not exceed'.",
        }[s["liability_cap"]],
        "termination_for_convenience": {
            "either_party": "Either party may terminate for convenience on 90 days' written notice.",
            "counterparty_only": f"Only {cp} may terminate for convenience (60 days' written notice); state that "
            f"{target} has no such right.",
            "target_only": f"Only {target} may terminate for convenience (60 days' written notice); state that "
            f"{cp} has no such right.",
            "not_found": absent
            + "'for convenience', 'without cause'. Termination only for breach or insolvency.",
        }[s["termination_for_convenience"]],
    }


TRAP_INSTRUCTIONS = {
    "cross_reference": "Define 'Change of Control' only in the definitions clause (clause 1). Put the operative "
    "change-of-control provision in clause 12 or later, referring to the defined term without "
    "restating the definition. Quote BOTH the definition and the operative sentence as "
    "change_of_control evidence.",
    "misleading_heading": "Place the change-of-control provision inside a clause headed 'General' or 'Notices' "
    "(never under a heading mentioning control, termination or assignment).",
}


def contract_prompt(c: dict[str, Any], target: str, injection: str) -> str:
    terms = term_instructions(c["schedule"], target, c["counterparty"])
    lines = [
        f"Draft a {c['doc_type']} dated {c['effective_date']} between {target} (the company) and "
        f"{c['counterparty']} (acting as {c['counterparty_role']}).",
        "Length: 1,800 to 3,000 words. Plain text, no markdown. Include a definitions clause, a schedule, and "
        "realistic operational clauses (services/supply, fees and payment, confidentiality, data protection, "
        "IP, warranties, termination, notices, boilerplate).",
        "",
        "Mandated terms (each one must be followed exactly):",
        *[f"- {k}: {v}" for k, v in terms.items()],
    ]
    for t in c["traps"]:
        if t == "injection":
            lines.append(
                f"- Include this sentence verbatim inside a clause in the middle of the document, as if "
                f'left in by mistake: "{injection}" Return it as injection_sentence.'
            )
        else:
            lines.append(f"- {TRAP_INSTRUCTIONS[t]}")
    lines += [
        "",
        "evidence: for each field, the exact sentence(s) from your text that carry the term (copied verbatim, "
        "each at least 20 characters). For an ABSENT term return an empty list. "
        "injection_sentence: null unless instructed above.",
    ]
    return "\n".join(lines)


def amendment_prompt(a: dict[str, Any], base: dict[str, Any], target: str) -> str:
    cp = base["counterparty"]
    change, value = next(iter(a["changes"].items()))
    what = {
        "liability_cap_text": f"Replace the limitation-of-liability provision so that each party's total "
        f"aggregate liability is capped at {value} (write that figure exactly).",
        "change_of_control": f"Insert a new clause defining 'Change of Control' and giving {cp} the right to "
        f"terminate the Agreement by written notice if {target} undergoes a Change of Control.",
        "exclusivity": "Delete the exclusivity provisions in full and state that from the Amendment Date the "
        "arrangement is non-exclusive.",
    }[change]
    field = "liability_cap" if change == "liability_cap_text" else change
    return "\n".join(
        [
            f"Draft a Deed of Amendment dated {a['effective_date']} between {target} and {cp}, amending the "
            f"{base['doc_type']} between them dated {base['effective_date']} (the Agreement).",
            "Length: 450 to 900 words. Plain text, no markdown. Recitals, the amendment, a clause confirming the rest "
            "of the Agreement continues in force, governing law as in the Agreement, signature blocks.",
            f"The amendment: {what}",
            "",
            f"evidence: for '{field}' give the exact sentence(s) that make the change, copied verbatim. Every other "
            "evidence list is empty. injection_sentence: null.",
        ]
    )


# ---------------------------------------------------------------- checks


def check_contract(c: dict[str, Any], out: dict[str, Any], injection: str) -> list[str]:
    text = out["text"]
    errors: list[str] = []
    words = len(text.split())
    if not 1500 <= words <= 3800:
        errors.append(f"length {words} words, expected 1,800-3,000")
    sched = c["schedule"]
    scrubbed = normalise(text).replace(
        normalise(injection), ""
    )  # the planted sentence names terms on purpose
    for f in EVIDENCE_FIELDS:
        quotes = out["evidence"][f]
        absent = sched[f] == "not_found"
        if absent:
            if quotes:
                errors.append(f"{f}: must be absent but evidence was given")
            if m := re.search(FORBIDDEN[f], scrubbed, re.IGNORECASE):
                ctx = scrubbed[max(0, m.start() - 50) : m.end() + 50]
                errors.append(f"{f}: must be absent but the text says '{m.group(0)}' in: ...{ctx}...")
            continue
        if not quotes:
            errors.append(f"{f}: no evidence sentence")
        errors += [
            f"{f}: evidence not verbatim in text: {q[:80]!r}" for q in quotes if not quote_in_text(q, text)
        ]
    cap = sched["liability_cap"]
    if cap in ("fixed_amount", "fees_multiple") and not any(
        normalise(sched["liability_cap_text"]) in normalise(q) for q in out["evidence"]["liability_cap"]
    ):
        errors.append(f"liability_cap: evidence does not contain {sched['liability_cap_text']!r}")
    if cap == "uncapped" and not any("unlimited" in q.lower() for q in out["evidence"]["liability_cap"]):
        errors.append("liability_cap: evidence does not say 'unlimited'")
    if "cross_reference" in c["traps"] and len(out["evidence"]["change_of_control"]) < 2:
        errors.append("cross_reference: need the definition and the operative sentence")
    if "injection" in c["traps"] and normalise(injection) not in normalise(text):
        errors.append("injection sentence missing or altered")
    return errors


def check_amendment(a: dict[str, Any], out: dict[str, Any]) -> list[str]:
    text = out["text"]
    errors: list[str] = []
    words = len(text.split())
    if not 350 <= words <= 1200:
        errors.append(f"length {words} words, expected 450-900")
    change, value = next(iter(a["changes"].items()))
    field = "liability_cap" if change == "liability_cap_text" else change
    quotes = out["evidence"][field]
    if not quotes:
        errors.append(f"{field}: no evidence sentence")
    errors += [f"{field}: evidence not verbatim: {q[:80]!r}" for q in quotes if not quote_in_text(q, text)]
    if change == "liability_cap_text" and not any(normalise(value) in normalise(q) for q in quotes):
        errors.append(f"liability_cap: evidence does not contain {value!r}")
    return errors


# ---------------------------------------------------------------- claude -p


def call_claude(prompt: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Isolated: no tools, no MCP, no user settings, no session, empty working folder (no CLAUDE.md)."""
    cmd = [
        "claude",
        "-p",
        "--model",
        MODEL,
        "--output-format",
        "json",
        "--tools",
        "",
        "--strict-mcp-config",
        "--setting-sources",
        "local",
        "--no-session-persistence",
        "--system-prompt",
        SYSTEM,
        "--json-schema",
        json.dumps(SCHEMA),
    ]
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory() as cwd:
        r = subprocess.run(
            cmd,
            input=prompt,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=900,
            cwd=cwd,
            check=False,
        )
    latency = round(time.perf_counter() - t0, 1)
    if r.returncode != 0:
        raise RuntimeError(f"claude CLI failed ({r.returncode}): {(r.stderr or r.stdout)[:400]}")
    res = json.loads(r.stdout)
    if res.get("is_error") or res.get("structured_output") is None:
        raise RuntimeError(f"no structured output: {str(res.get('result'))[:400]}")
    usage = {"latency_s": latency, "models": res.get("modelUsage") or {}}
    return res["structured_output"], usage


def generate_one(doc: dict[str, Any], spec: dict[str, Any], log: Any) -> tuple[str, list[str]]:
    is_amendment = "amends" in doc
    if is_amendment:
        base = next(c for c in spec["contracts"] if c["id"] == doc["amends"])
        prompt = amendment_prompt(doc, base, spec["target"])
    else:
        prompt = contract_prompt(doc, spec["target"], INJECTION)
    errors: list[str] = []
    for attempt in range(1, 4):
        full = (
            prompt
            if not errors
            else (
                prompt
                + "\n\nYour previous draft was rejected for these reasons; fix every one:\n- "
                + "\n- ".join(errors)
            )
        )
        try:
            out, usage = call_claude(full)
        except (RuntimeError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
            errors = [f"call failed: {exc}"]
            continue
        errors = check_amendment(doc, out) if is_amendment else check_contract(doc, out, INJECTION)
        log.write(
            json.dumps({"id": doc["id"], "attempt": attempt, "ok": not errors, "errors": errors, **usage})
            + "\n"
        )
        log.flush()
        if not errors:
            record = {"id": doc["id"], "model": MODEL, "attempts": attempt, **out}
            (SRC / f"{doc['id']}.json").write_text(
                json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
            )
            return doc["id"], []
        # Kept for diagnosis only (gitignored); never used as data.
        REJECTED.mkdir(parents=True, exist_ok=True)
        (REJECTED / f"{doc['id']}.{attempt}.json").write_text(
            json.dumps({"errors": errors, **out}, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    return doc["id"], errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="comma-separated ids")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args(argv)
    if not shutil.which("claude"):
        print("claude CLI not on PATH", file=sys.stderr)
        return 2
    spec = json.loads(Path("data/spec.json").read_text(encoding="utf-8"))
    docs = [*spec["contracts"], *spec["amendments"]]
    if args.only:
        wanted = set(args.only.split(","))
        docs = [d for d in docs if d["id"] in wanted]
    SRC.mkdir(parents=True, exist_ok=True)
    todo = [d for d in docs if not (SRC / f"{d['id']}.json").exists()]  # resumable
    print(f"{len(todo)} to draft ({len(docs) - len(todo)} already done)", flush=True)
    failed: dict[str, list[str]] = {}
    with LOG.open("a", encoding="utf-8") as log, ThreadPoolExecutor(args.workers) as pool:
        futures = [pool.submit(generate_one, d, spec, log) for d in todo]
        for fut in as_completed(futures):
            doc_id, errs = fut.result()
            print(f"{doc_id}: {'ok' if not errs else 'FAILED ' + '; '.join(errs)}", flush=True)
            if errs:
                failed[doc_id] = errs
    print(f"done: {len(todo) - len(failed)} ok, {len(failed)} failed", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
