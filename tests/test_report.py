"""Red-flag report. Intent: only approved fields reach the report; anything undecided or rejected is listed
as pending, so no contract reads as clear before a lawyer has finished with it; a broken review log stops
the export rather than producing a report nobody can stand behind."""

from __future__ import annotations

from io import BytesIO
from typing import Any

import pytest
from sqlalchemy import Engine, text

from diligence_desk.extract import FieldResult, Status, VerifiedQuote
from diligence_desk.report import ExportRefused, build, load, to_docx, to_xlsx


def fr(
    field: str, value: str, status: Status = Status.AUTO_OK, verified: bool = True, cid: str = "C01"
) -> FieldResult:
    quotes = (
        [VerifiedQuote(doc_id=cid, text=f"quote for {field}", verified=verified)]
        if value != "not_found"
        else []
    )
    reasons = [] if status is Status.AUTO_OK else ["confidence_medium"]
    return FieldResult(
        contract_id=cid,
        field=field,
        value=value,
        confidence="high",
        quotes=quotes,
        status=status,
        reasons=reasons,
    )


def dec(action: str, final: str | None, note: str = "") -> dict[str, Any]:
    return {"action": action, "final_value": final, "reviewer": "a.solicitor", "note": note}


def test_auto_ok_fields_are_approved_and_flagged_by_code() -> None:
    r = build("R", [fr("change_of_control", "consent_required"), fr("exclusivity", "non_exclusive")], {})
    assert [(a.field, a.basis, a.flag) for a in r.approved] == [
        ("change_of_control", "auto", "change_of_control:consent_required"),
        ("exclusivity", "auto", None),
    ]
    assert r.pending == []


def test_undecided_review_fields_are_pending_not_reported() -> None:
    r = build("R", [fr("assignment", "prohibited", Status.NEEDS_REVIEW)], {})
    assert r.approved == [] and r.flags == []
    assert r.pending[0].why == "awaiting review: confidence_medium"


def test_a_lawyer_edit_replaces_the_value_and_can_raise_a_flag() -> None:
    f = fr("assignment", "consent_required", Status.NEEDS_REVIEW)
    r = build("R", [f], {("C01", "assignment"): dec("edit", "prohibited", "cl. 14.2 bars assignment")})
    a = r.approved[0]
    assert (a.value, a.basis, a.flag, a.by) == (
        "prohibited",
        "edited",
        "assignment:prohibited",
        "a.solicitor",
    )
    assert "cl. 14.2" in a.evidence


def test_an_edit_can_also_clear_a_flag_the_model_raised() -> None:
    f = fr("liability_cap", "uncapped", Status.NEEDS_REVIEW)
    r = build("R", [f], {("C01", "liability_cap"): dec("edit", "fixed_amount", "amendment caps it")})
    assert r.flags == []


def test_rejected_fields_stay_pending_even_if_the_gate_passed_them() -> None:
    f = fr("governing_law", "Scotland")
    r = build("R", [f], {("C01", "governing_law"): dec("reject", None, "wrong contract")})
    assert r.approved == [] and r.pending[0].why.startswith("rejected by a.solicitor")


def test_accepted_review_field_carries_its_quote_and_note() -> None:
    f = fr("exclusivity", "target_bound", Status.NEEDS_REVIEW)
    r = build("R", [f], {("C01", "exclusivity"): dec("accept", "target_bound", "read the schedule too")})
    a = r.approved[0]
    assert a.basis == "accepted" and a.flag == "exclusivity:target_bound"
    assert "quote for exclusivity" in a.evidence and "read the schedule too" in a.evidence


def test_accepting_an_edited_value_does_not_cite_the_quotes_for_the_old_value() -> None:
    # Found on the real data: C31's cap was edited £500,000 -> £4,000,000, then accepted. The extracted
    # quote says £500,000, so it must not be shown as evidence for £4,000,000.
    f = fr("liability_cap_text", "£500,000", Status.NEEDS_REVIEW)
    r = build("R", [f], {("C01", "liability_cap_text"): dec("accept", "£4,000,000", "C31-A1 cl. 2.1")})
    a = r.approved[0]
    assert a.value == "£4,000,000" and a.basis == "edited"
    assert "quote for" not in a.evidence and "review log" in a.evidence


def test_unverified_quotes_never_appear_as_evidence() -> None:
    f = fr("governing_law", "Scotland", Status.NEEDS_REVIEW, verified=False)
    r = build("R", [f], {("C01", "governing_law"): dec("accept", "Scotland", "checked the signed copy")})
    assert "quote for" not in r.approved[0].evidence


def test_writers_produce_files_that_open_with_the_right_content() -> None:
    from docx import Document
    from openpyxl import load_workbook

    r = build(
        "R",
        [
            fr("change_of_control", "termination_right"),
            fr("assignment", "prohibited", Status.NEEDS_REVIEW, cid="C02"),
        ],
        {},
        log_entries=3,
        log_head="ab" * 32,
    )
    wb = load_workbook(BytesIO(to_xlsx(r)))
    assert wb.sheetnames == ["Red flags", "Schedule", "Pending review", "Provenance"]
    assert wb["Red flags"]["C2"].value == "termination_right"
    assert wb["Pending review"]["A2"].value == "C02"
    assert "ab" * 32 in [c.value for c in wb["Provenance"]["B"]]
    body = "\n".join(p.text for p in Document(BytesIO(to_docx(r))).paragraphs)
    assert "1 red flags in 1 contracts" in body and "C02: 1 field pending" in body


@pytest.mark.integration
def test_export_is_refused_when_the_review_log_was_tampered_with(run: Engine) -> None:
    from diligence_desk.review import Decision, record

    record(
        run,
        Decision(
            run_id="R1",
            contract_id="C05",
            field="governing_law",
            action="accept",
            seen_value="Scotland",
            reviewer="a.solicitor",
        ),
    )
    assert load(run, "R1").approved[0].basis == "accepted"
    with run.begin() as conn:
        conn.execute(text("alter table review_decisions disable trigger review_decisions_no_change"))
        conn.execute(text("update review_decisions set action = 'accept', note = 'quietly changed'"))
        conn.execute(text("alter table review_decisions enable trigger review_decisions_no_change"))
    with pytest.raises(ExportRefused, match="contents changed"):
        load(run, "R1")
