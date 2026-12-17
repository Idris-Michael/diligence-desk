"""The scorer. The gate counts a red flag as cleared only when no lawyer would see it: not raised,
not raised under another type, and not sent to review."""

from __future__ import annotations

from typing import Any

import pytest

from diligence_desk.evaluate import correct, same_cap_text, same_law, score
from diligence_desk.extract import FieldResult, Status, VerifiedQuote

GOLD_SCHEDULE = {
    "governing_law": "the State of New York",
    "change_of_control": "consent_required",
    "assignment": "consent_required",
    "exclusivity": "not_found",
    "liability_cap": "fees_multiple",
    "liability_cap_text": "the Fees paid in the 24 months preceding the claim",
    "termination_for_convenience": "not_found",
}
GOLD = {
    "C01": {
        "schedule": GOLD_SCHEDULE,
        "traps": ["cross_reference"],
        "red_flags": ["change_of_control:consent_required", "assignment:consent_required"],
    }
}


def fields(status: dict[str, Status] | None = None, **values: str) -> list[FieldResult]:
    vals = {**GOLD_SCHEDULE, **values}
    st = status or {}
    q = [VerifiedQuote(doc_id="C01", text="x" * 30, verified=True)]
    return [
        FieldResult(
            contract_id="C01",
            field=k,
            value=v,
            confidence="high",
            quotes=[] if v == "not_found" else q,
            status=st.get(k, Status.AUTO_OK),
        )
        for k, v in vals.items()
    ]


def test_a_perfect_run_passes_and_fees_wording_is_not_graded() -> None:
    r = score("r1", fields(liability_cap_text="24 months of Fees"), GOLD)
    assert r.gate_passed and r.field_accuracy.total == 6 and r.field_accuracy.rate == 1
    assert r.flags_caught.hits == 2 and r.absent_recall.rate == 1


def test_a_missed_flag_accepted_without_review_fails_the_gate() -> None:
    r = score("r1", fields(change_of_control="notice_only"), GOLD)
    assert not r.gate_passed and r.flags_cleared == ["C01 change_of_control:consent_required"]
    assert r.by_trap["cross_reference"].hits == 5


def test_a_missed_flag_sent_to_review_does_not_fail_the_gate() -> None:
    r = score("r1", fields({"change_of_control": Status.NEEDS_REVIEW}, change_of_control="notice_only"), GOLD)
    assert r.gate_passed and r.flags_to_review == 1 and r.auto_lane_accuracy.rate == 1


def test_a_flag_of_the_wrong_type_still_counts_as_seen() -> None:
    r = score("r1", fields(change_of_control="termination_right"), GOLD)
    assert r.gate_passed and r.flags_wrong_type == 1 and not r.false_alarms


def test_false_alarms_and_absent_precision() -> None:
    r = score("r1", fields(exclusivity="target_bound"), GOLD)
    assert r.false_alarms == ["C01 exclusivity:target_bound"]
    assert r.absent_recall.hits == 1 and r.absent_recall.total == 2


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("New York", "the State of New York", True),
        ("the laws of England and Wales", "England and Wales", True),
        ("Netherlands", "the Netherlands", True),
        ("Ireland", "Northern Ireland", False),
    ],
)
def test_same_law(a: str, b: str, same: bool) -> None:
    assert same_law(a, b) is same


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("£2,500,000", "£2,500,000", True),
        ("$3,000,000", "US$3,000,000", True),
        ("€750,000", "£750,000", False),
        ("Unlimited", "unlimited", True),
        ("not_found", "£1", False),
    ],
)
def test_same_cap_text(a: str, b: str, same: bool) -> None:
    assert same_cap_text(a, b) is same


def test_enum_fields_need_an_exact_match() -> None:
    gold: dict[str, Any] = GOLD_SCHEDULE
    assert correct("assignment", "consent_required", gold) and not correct("assignment", "prohibited", gold)


def test_eval_command_writes_the_report_and_exits_nonzero_on_a_failed_gate(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import json

    from diligence_desk import cli, db, results

    gold = tmp_path / "gold.json"
    gold.write_text(json.dumps({"contracts": GOLD}), encoding="utf-8")
    monkeypatch.setattr(db, "get_engine", lambda: None)
    monkeypatch.setattr(results, "resolve_run", lambda engine, run: "r9")
    monkeypatch.setattr(
        results, "load_run", lambda engine, run: ({}, fields(change_of_control="notice_only"))
    )

    assert cli.main(["eval", "--gold", str(gold), "--out", str(tmp_path)]) == 1
    assert "FAIL" in capsys.readouterr().out
    assert json.loads((tmp_path / "eval_r9.json").read_text())["flags_cleared"] == [
        "C01 change_of_control:consent_required"
    ]
