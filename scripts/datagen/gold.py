"""Build the answer key (data/gold.json) and the human spot-check sheet (data/spot_check.md).

The key holds each contract's position AFTER any amendment, with the evidence that proves it (the
document id and the verbatim sentence). The original position is kept as `base_schedule`, because
"the answer changed" is itself something a reviewer must catch.

Usage:  uv run python scripts/datagen/gold.py
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

from spec import file_name

from diligence_desk.schedule import Schedule, red_flags

SRC = Path("data/source")
EVIDENCE_FIELD = {"liability_cap_text": "liability_cap"}  # amended field -> evidence list it lives in
SPOT_CHECK_N = 10


def build_gold(spec: dict[str, Any]) -> dict[str, Any]:
    drafts = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in SRC.glob("*.json")}
    fmt = {d["id"]: d["format"] for d in [*spec["contracts"], *spec["amendments"]]}

    def doc_file(doc_id: str) -> str:
        return file_name(doc_id, drafts[doc_id]["title"], "docx" if fmt[doc_id] == "docx" else "pdf")

    out: dict[str, Any] = {"target": spec["target"], "contracts": {}}
    for c in spec["contracts"]:
        draft = drafts[c["id"]]
        schedule = dict(c["schedule"])
        evidence = {f: [{"doc": c["id"], "quote": q} for q in qs] for f, qs in draft["evidence"].items()}
        amended_by = []
        for a in (a for a in spec["amendments"] if a["amends"] == c["id"]):
            amended_by.append(a["id"])
            for field, value in a["changes"].items():
                schedule[field] = value
                ev = EVIDENCE_FIELD.get(field, field)
                evidence[ev] = [{"doc": a["id"], "quote": q} for q in drafts[a["id"]]["evidence"][ev]]
        out["contracts"][c["id"]] = {
            "file": doc_file(c["id"]),
            "format": c["format"],
            "counterparty": c["counterparty"],
            "doc_type": c["doc_type"],
            "traps": c["traps"],
            "amended_by": [{"id": a, "file": doc_file(a)} for a in amended_by],
            "schedule": schedule,
            "base_schedule": c["schedule"] if amended_by else None,
            "red_flags": red_flags(Schedule.model_validate(schedule)),
            "evidence": evidence,
        }
    return out


def spot_check_ids(gold: dict[str, Any], seed: int) -> list[str]:
    """Ten contracts, chosen by seed, always including a scan, an amended contract and each trap type."""
    rng = random.Random(seed)
    cs = gold["contracts"]
    must: list[str] = []
    for pred in (
        lambda c: c["format"] == "scan",
        lambda c: c["amended_by"],
        lambda c: "cross_reference" in c["traps"],
        lambda c: "misleading_heading" in c["traps"],
        lambda c: "injection" in c["traps"],
    ):
        pool = sorted(i for i, c in cs.items() if pred(c) and i not in must)
        must.append(rng.choice(pool))
    rest = sorted(i for i in cs if i not in must)
    return sorted(must + rng.sample(rest, SPOT_CHECK_N - len(must)))


def spot_check_md(gold: dict[str, Any], ids: list[str]) -> str:
    lines = [
        "# Spot check of the answer key",
        "",
        "For each contract, open the file in `data/room/` and confirm that every value is what a lawyer would",
        "record, and that the quoted sentence really says it. Tick the box, or write what is wrong.",
        "The quotes were checked word for word by code already; this check is about **meaning**.",
        "",
    ]
    for i in ids:
        c = gold["contracts"][i]
        files = ", ".join([c["file"], *(a["file"] for a in c["amended_by"])])
        notes = []
        if c["traps"]:
            notes.append("traps: " + ", ".join(c["traps"]))
        if c["amended_by"]:
            notes.append("value is after the amendment")
        lines += [
            f"## {i}: {c['counterparty']} ({c['doc_type']}, {c['format']})",
            "",
            f"Files: `{files}`" + (f"  \n_{'; '.join(notes)}_" if notes else ""),
            "",
        ]
        for field, value in c["schedule"].items():
            ev_field = EVIDENCE_FIELD.get(field, field)
            quotes = c["evidence"].get(ev_field, []) if field != "liability_cap_text" else []
            lines.append(f"- [ ] **{field}**: `{value}`")
            lines += [f"  > ({q['doc']}) {q['quote']}" for q in quotes]
        lines += [f"- [ ] **red flags** (derived by code): {', '.join(c['red_flags']) or 'none'}", ""]
    lines += ["## Result", "", "Checked by: ________  Date: ________  Wrong values found: ____", ""]
    return "\n".join(lines)


def main() -> None:
    spec = json.loads(Path("data/spec.json").read_text(encoding="utf-8"))
    gold = build_gold(spec)
    Path("data/gold.json").write_text(
        json.dumps(gold, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    ids = spot_check_ids(gold, spec["seed"])
    Path("data/spot_check.md").write_text(spot_check_md(gold, ids), encoding="utf-8", newline="\n")
    print(f"gold: {len(gold['contracts'])} contracts; spot check: {', '.join(ids)}")


if __name__ == "__main__":
    main()
