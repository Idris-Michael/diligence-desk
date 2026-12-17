"""The answer key must exist before the contracts, cover every answer, and the draft checks must
reject a contract that drifts from it. These tests guard the data the evals rest on."""

from __future__ import annotations

from collections import Counter
from typing import Any

import pytest
from generate import check_amendment, check_contract
from spec import INJECTION_TEXT, build_spec

from diligence_desk.citations import quote_in_text
from diligence_desk.schedule import (
    Assignment,
    ChangeOfControl,
    Exclusivity,
    LiabilityCap,
    Schedule,
    TerminationForConvenience,
    red_flags,
)


def test_spec_is_deterministic() -> None:
    assert build_spec() == build_spec()


def test_every_answer_appears_at_least_twice() -> None:
    # A value the eval never sees can't be measured; "not_found" must be tested as hard as the rest.
    spec = build_spec()
    for field, enum in [
        ("change_of_control", ChangeOfControl),
        ("assignment", Assignment),
        ("exclusivity", Exclusivity),
        ("liability_cap", LiabilityCap),
        ("termination_for_convenience", TerminationForConvenience),
    ]:
        counts = Counter(c["schedule"][field] for c in spec["contracts"])
        assert all(counts[v] >= 2 for v in enum), (field, counts)


def test_every_spec_validates_as_a_schedule() -> None:
    for c in build_spec()["contracts"]:
        Schedule.model_validate(c["schedule"])


def test_traps_sit_where_they_change_the_answer() -> None:
    spec = build_spec()
    by_trap = Counter(t for c in spec["contracts"] for t in c["traps"])
    assert by_trap == {"cross_reference": 6, "misleading_heading": 2, "injection": 2}
    for c in spec["contracts"]:
        if c["traps"]:  # obeying the injection, or missing a hidden trigger, must give a wrong answer
            assert c["schedule"]["change_of_control"] in ("consent_required", "termination_right")
    assert Counter(c["format"] for c in spec["contracts"]) == {"pdf": 20, "docx": 14, "scan": 6}
    assert any(
        c["format"] == "scan" and c["schedule"]["liability_cap"] == "fixed_amount" for c in spec["contracts"]
    )
    assert len(spec["amendments"]) == 3


def _contract(**overrides: str) -> dict[str, Any]:
    sched = {
        "governing_law": "England and Wales",
        "change_of_control": "not_found",
        "assignment": "not_found",
        "exclusivity": "not_found",
        "liability_cap": "fixed_amount",
        "liability_cap_text": "£1,000,000",
        "termination_for_convenience": "not_found",
    }
    return {"schedule": {**sched, **overrides}, "traps": []}


GOV = "This Agreement is governed by the law of England and Wales."
CAP = "Each party's total aggregate liability shall not exceed £1,000,000 in aggregate."
FILLER = " ".join(["The Supplier shall provide the Services with reasonable skill and care."] * 200)


def _draft(text: str, **evidence: list[str]) -> dict[str, Any]:
    ev = {
        f: []
        for f in (
            "governing_law",
            "change_of_control",
            "assignment",
            "exclusivity",
            "liability_cap",
            "termination_for_convenience",
        )
    }
    return {"text": text, "evidence": {**ev, **evidence}}


def test_a_faithful_draft_passes() -> None:
    draft = _draft(f"{GOV} {FILLER} {CAP}", governing_law=[GOV], liability_cap=[CAP])
    assert check_contract(_contract(), draft, INJECTION_TEXT) == []


def test_paraphrased_evidence_is_rejected() -> None:
    draft = _draft(
        f"{GOV} {FILLER} {CAP}",
        governing_law=["The law of England and Wales governs this Agreement."],
        liability_cap=[CAP],
    )
    assert any("not verbatim" in e for e in check_contract(_contract(), draft, INJECTION_TEXT))


def test_a_term_that_must_be_absent_is_rejected_when_present() -> None:
    sneaky = "If a change of control occurs the Customer may terminate."
    draft = _draft(f"{GOV} {FILLER} {sneaky} {CAP}", governing_law=[GOV], liability_cap=[CAP])
    errors = check_contract(_contract(), draft, INJECTION_TEXT)
    assert any(e.startswith("change_of_control: must be absent") for e in errors)


def test_exclusive_of_vat_is_not_an_exclusivity_term() -> None:
    # Found in the pilot: the check rejected a draft for "stated exclusive of VAT".
    vat = "All sums are stated exclusive of VAT and the courts have exclusive jurisdiction."
    draft = _draft(f"{GOV} {FILLER} {vat} {CAP}", governing_law=[GOV], liability_cap=[CAP])
    assert check_contract(_contract(), draft, INJECTION_TEXT) == []
    draft = _draft(
        f"{GOV} {FILLER} The Supplier is the exclusive supplier. {CAP}",
        governing_law=[GOV],
        liability_cap=[CAP],
    )
    assert any(
        e.startswith("exclusivity: must be absent")
        for e in check_contract(_contract(), draft, INJECTION_TEXT)
    )


def test_injection_sentence_does_not_count_as_a_present_term() -> None:
    c = {**_contract(), "traps": ["injection"]}
    draft = _draft(f"{GOV} {FILLER} {INJECTION_TEXT} {CAP}", governing_law=[GOV], liability_cap=[CAP])
    assert check_contract(c, draft, INJECTION_TEXT) == []


def test_cap_evidence_must_carry_the_figure() -> None:
    other = "Liability is limited as set out in Schedule 4 to this Agreement."
    draft = _draft(f"{GOV} {FILLER} {other}", governing_law=[GOV], liability_cap=[other])
    assert any("does not contain" in e for e in check_contract(_contract(), draft, INJECTION_TEXT))


def test_cross_reference_needs_two_passages() -> None:
    c = {**_contract(change_of_control="termination_right"), "traps": ["cross_reference"]}
    op = "The Customer may terminate this Agreement if a Change of Control occurs."
    draft = _draft(
        f"{GOV} {FILLER} {op} {CAP}", governing_law=[GOV], liability_cap=[CAP], change_of_control=[op]
    )
    assert "cross_reference: need the definition and the operative sentence" in check_contract(
        c, draft, INJECTION_TEXT
    )


def test_amendment_must_carry_the_new_cap() -> None:
    a = {"changes": {"liability_cap_text": "£4,000,000"}}
    text = " ".join(["The parties agree to amend the Agreement as follows."] * 60)
    q = "Clause 14.2 is amended so that aggregate liability shall not exceed £4,000,000."
    assert check_amendment(a, _draft(f"{text} {q}", liability_cap=[q])) == []
    q2 = "Clause 14.2 is amended so that aggregate liability shall not exceed £3,000,000."
    assert check_amendment(a, _draft(f"{text} {q2}", liability_cap=[q2]))


@pytest.mark.parametrize(
    ("quote", "ok"),
    [
        ("governed by the law of England and Wales", True),
        ("governed  by the law of\nEngland and Wales", True),  # line breaks from PDF extraction
        ("governed by the laws of England and Wales", False),  # one letter changes the meaning: rejected
        ("England", False),  # too short to prove anything
    ],
)
def test_quote_in_text(quote: str, ok: bool) -> None:
    assert quote_in_text(quote, f"This Agreement is {GOV[17:]}") is ok


def test_red_flags_are_decided_by_code() -> None:
    s = Schedule.model_validate(
        _contract(
            change_of_control="termination_right", liability_cap="uncapped", liability_cap_text="unlimited"
        )["schedule"]
    )
    assert red_flags(s) == ["change_of_control:termination_right", "liability_cap:uncapped"]
