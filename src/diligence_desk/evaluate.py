"""Score an extraction run against the answer key (data/gold.json).

What is measured, and why:
- field accuracy: every graded field of every contract, and separately for fields the system would
  have accepted without a lawyer (the auto lane), which is where a wrong answer does harm;
- absent terms: precision and recall of not_found, since "the contract is silent" is an answer;
- citations: the share of quotes found word for word in the document they name;
- red flags: each flag in the key is caught (the extracted value raises it), raised with the wrong type
  (still flagged, so a lawyer reads the clause), missed but sent to review, or cleared. A cleared flag is a
  missed consent or termination right that no lawyer saw. The release gate is zero.

liability_cap_text is graded only when the key's cap is a fixed amount, uncapped or absent; a fees-based
cap is a long phrase whose wording is not the point (its type is graded under liability_cap).
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from pydantic import BaseModel, Field

from diligence_desk.citations import normalise
from diligence_desk.extract import FieldResult, Status
from diligence_desk.schedule import NOT_FOUND, Schedule, red_flags

ENUM_FIELDS = (
    "change_of_control",
    "assignment",
    "exclusivity",
    "liability_cap",
    "termination_for_convenience",
)
_MONEY = re.compile(r"[^\d£€$]")


def same_law(a: str, b: str) -> bool:
    def key(s: str) -> str:
        s = normalise(s).casefold().rstrip(".")
        s = re.sub(r"^(?:the\s+)?laws?\s+of\s+", "", s)
        # "the State of New York" and "New York" name the same law; added after run 20261217T013228
        # marked two correct answers wrong. Countries are not affected: none is written "the State of".
        return re.sub(r"^(?:the\s+)?(?:state\s+of\s+)?", "", s)

    return key(a) == key(b)


def same_cap_text(a: str, b: str) -> bool:
    if NOT_FOUND in (a, b) or "unlimited" in (a.casefold(), b.casefold()):
        return a.casefold() == b.casefold()
    return _MONEY.sub("", a).replace("$", "") == _MONEY.sub("", b).replace("$", "") and _cur(a) == _cur(b)


def _cur(s: str) -> str:
    return next((c for c in "£€$" if c in s), "")


def graded(field: str, gold: dict[str, str]) -> bool:
    return field != "liability_cap_text" or gold["liability_cap"] != "fees_multiple"


def correct(field: str, value: str, gold: dict[str, str]) -> bool:
    if field == "governing_law":
        return same_law(value, gold[field])
    if field == "liability_cap_text":
        return same_cap_text(value, gold[field])
    return value == gold[field]


class Rate(BaseModel):
    hits: int = 0
    total: int = 0

    @property
    def rate(self) -> float | None:
        return round(self.hits / self.total, 4) if self.total else None

    def add(self, ok: bool) -> None:
        self.hits += ok
        self.total += 1


class EvalReport(BaseModel):
    run_id: str
    contracts: int
    field_accuracy: Rate = Field(default_factory=Rate)
    auto_lane_accuracy: Rate = Field(default_factory=Rate)
    review_rate: Rate = Field(default_factory=Rate)
    absent_precision: Rate = Field(default_factory=Rate)
    absent_recall: Rate = Field(default_factory=Rate)
    citations_verbatim: Rate = Field(default_factory=Rate)
    flags_caught: Rate = Field(default_factory=Rate)
    flags_wrong_type: int = 0
    flags_to_review: int = 0
    flags_cleared: list[str] = Field(default_factory=list)
    false_alarms: list[str] = Field(default_factory=list)
    wrong: list[str] = Field(default_factory=list)
    by_trap: dict[str, Rate] = Field(default_factory=dict)

    @property
    def gate_passed(self) -> bool:
        return not self.flags_cleared

    def summary(self) -> dict[str, Any]:
        def show(r: Rate) -> str:
            return f"{r.hits}/{r.total} ({r.rate:.1%})" if r.rate is not None else "n/a"

        return {
            "run": self.run_id,
            "contracts": self.contracts,
            "field accuracy": show(self.field_accuracy),
            "auto-lane accuracy": show(self.auto_lane_accuracy),
            "sent to review": show(self.review_rate),
            "not_found precision": show(self.absent_precision),
            "not_found recall": show(self.absent_recall),
            "quotes verbatim": show(self.citations_verbatim),
            "red flags caught": show(self.flags_caught),
            "red flags raised with the wrong type": self.flags_wrong_type,
            "red flags missed but sent to review": self.flags_to_review,
            "red flags cleared (gate: 0)": len(self.flags_cleared),
            "false alarms": len(self.false_alarms),
            **{f"trap {k}": show(v) for k, v in sorted(self.by_trap.items())},
            "gate": "PASS" if self.gate_passed else "FAIL",
        }


def score(run_id: str, fields: list[FieldResult], gold: dict[str, Any]) -> EvalReport:
    by_contract: dict[str, dict[str, FieldResult]] = defaultdict(dict)
    for f in fields:
        by_contract[f.contract_id][f.field] = f
    report = EvalReport(run_id=run_id, contracts=len(by_contract))
    for cid, got in sorted(by_contract.items()):
        key = gold[cid]
        _score_fields(report, cid, got, key["schedule"], key["traps"])
        _score_flags(report, cid, got, key["red_flags"])
    return report


def _score_fields(
    r: EvalReport, cid: str, got: dict[str, FieldResult], gold: dict[str, str], traps: list[str]
) -> None:
    for name, f in got.items():
        r.review_rate.add(f.status is Status.NEEDS_REVIEW)
        for q in f.quotes:
            r.citations_verbatim.add(q.verified)
        if not graded(name, gold):
            continue
        ok = correct(name, f.value, gold)
        r.field_accuracy.add(ok)
        if f.status is Status.AUTO_OK:
            r.auto_lane_accuracy.add(ok)
        if not ok:
            r.wrong.append(f"{cid}.{name}: got {f.value!r}, key {gold[name]!r} ({f.status})")
        for trap in traps:
            r.by_trap.setdefault(trap, Rate()).add(ok)
        if name == "liability_cap_text":
            continue  # absence is counted once, under liability_cap
        if f.value == NOT_FOUND:
            r.absent_precision.add(gold[name] == NOT_FOUND)
        if gold[name] == NOT_FOUND:
            r.absent_recall.add(f.value == NOT_FOUND)


def _score_flags(r: EvalReport, cid: str, got: dict[str, FieldResult], gold_flags: list[str]) -> None:
    values = {name: f.value for name, f in got.items()}
    raised = set(red_flags(Schedule.model_validate(values)))
    for flag in gold_flags:
        caught = flag in raised
        r.flags_caught.add(caught)
        if caught:
            continue
        field = flag.split(":")[0]
        if any(f.startswith(field + ":") for f in raised):
            r.flags_wrong_type += 1  # still flagged, so a lawyer reads the clause
        elif got[field].status is Status.NEEDS_REVIEW:
            r.flags_to_review += 1
        else:
            r.flags_cleared.append(f"{cid} {flag}")
    gold_fields = {f.split(":")[0] for f in gold_flags}
    r.false_alarms += [f"{cid} {f}" for f in sorted(raised) if f.split(":")[0] not in gold_fields]
