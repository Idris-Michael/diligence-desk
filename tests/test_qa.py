"""Cited QA. A claim reaches the lawyer only if its quote is word for word in the passage it names; the
model gets one chance to repair a bad quote, after which code drops the claim rather than trust it."""

from __future__ import annotations

from typing import Any

from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from diligence_desk.qa import (
    NO_ANSWER,
    Answer,
    Claim,
    Passages,
    answer_question,
    build_prompt,
    check_answer,
    make_agent,
)
from diligence_desk.search import Hit, fuse, or_query

CAP = "Each party's total liability under this Agreement is capped at £2,000,000."
COC = "The Supplier may terminate this Agreement if the Company undergoes a Change of Control."


def hit(chunk_id: int, body: str, doc: str = "C07", ref: str | None = "9") -> Hit:
    return Hit(chunk_id, doc, ref, "9. LIABILITY", body, 3, 0.0)


PASSAGES = Passages((hit(11, CAP), hit(12, COC, ref="12")))


def model_answering(*answers: dict[str, Any]) -> FunctionModel:
    calls = iter(answers)

    def fn(_: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, next(calls))])

    return FunctionModel(fn)


def claim(passage: str, quote: str, text: str = "claim") -> dict[str, str]:
    return {"text": text, "passage": passage, "quote": quote}


def test_prompt_gives_each_passage_a_unique_id_and_its_source() -> None:
    prompt = build_prompt("What is the cap?", PASSAGES)
    assert '<passage id="P11" source="C07 cl. 9"' in prompt
    assert prompt.endswith("Question: What is the cap?")


def test_verified_claim_is_kept_and_shows_its_source() -> None:
    out = Answer(answerable=True, claims=[Claim(text="Capped at £2m.", passage="P11", quote=CAP)])
    result = check_answer("q", out, PASSAGES)
    assert result.shown == "Capped at £2m."
    assert result.claims[0].source == "C07 cl. 9" and result.claims[0].verified


def test_quote_in_the_wrong_passage_is_dropped() -> None:
    out = Answer(answerable=True, claims=[Claim(text="x", passage="P12", quote=CAP)])
    result = check_answer("q", out, PASSAGES)
    assert result.claims == [] and result.dropped[0].text == "x"
    assert not result.answerable and result.shown == NO_ANSWER


def test_unknown_passage_id_is_dropped() -> None:
    out = Answer(answerable=True, claims=[Claim(text="x", passage="C07 cl. 9", quote=CAP)])
    assert check_answer("q", out, PASSAGES).dropped


def test_bad_quote_gets_one_repair_then_is_dropped_not_trusted() -> None:
    bad = {
        "answerable": True,
        "claims": [claim("P11", "liability is limited to two million pounds in total")],
    }
    agent = make_agent(model_answering(bad, bad))
    result = answer_question(agent, "What is the cap?", list(PASSAGES.hits))
    assert result.claims == [] and len(result.dropped) == 1


def test_repaired_quote_is_accepted() -> None:
    bad = {
        "answerable": True,
        "claims": [claim("P11", "liability is limited to two million pounds in total")],
    }
    good = {"answerable": True, "claims": [claim("P11", CAP, "Capped at £2m.")]}
    result = answer_question(make_agent(model_answering(bad, good)), "q", list(PASSAGES.hits))
    assert result.shown == "Capped at £2m."


def test_unanswerable_is_reported_as_such() -> None:
    result = answer_question(make_agent(model_answering({"answerable": False, "claims": []})), "q", [])
    assert result.shown == NO_ANSWER


def test_or_query_drops_stopwords_and_duplicates() -> None:
    assert or_query("What is the cap? The CAP!") == "cap"
    assert or_query("?!") == ""


def test_fuse_rewards_agreement_between_rankers() -> None:
    a, b, c = hit(1, "a"), hit(2, "b"), hit(3, "c")
    fused = fuse([[a, b], [c, b]])
    assert fused[0].chunk_id == 2  # in both lists
    assert {h.chunk_id for h in fused} == {1, 2, 3}


# ── qa-v2: schedule passages and the contracts list ──────────────────────────


def test_named_contracts_are_kept_only_when_a_verified_claim_backs_them() -> None:
    from diligence_desk.qa import SchedulePassage

    row = SchedulePassage("S1", "C03", "C03 schedule: Change of control", "Change of control = x", COC)
    passages = Passages((hit(11, CAP), row))
    out = Answer(
        answerable=True,
        claims=[Claim(text="C03 lets the supplier terminate.", passage="S1", quote=COC)],
        contracts=["c03", "C09", "C03"],
    )
    result = check_answer("q", out, passages)
    assert result.contracts == ["C03"]  # normalised, de-duplicated
    assert result.unsupported_contracts == ["C09"]  # named, but no verified claim behind it
    assert result.passages == ["P11 (C07 cl. 9)"]  # schedule rows are not listed as retrieved clauses


def test_an_amendment_counts_for_the_contract_it_amends() -> None:
    from diligence_desk.qa import contract_of

    assert contract_of(hit(1, CAP, doc="C31-A1")) == "C31"


def test_schedule_passages_skip_rows_with_nothing_to_quote() -> None:
    from diligence_desk.qa import schedule_passages
    from diligence_desk.report import Approved

    rows = schedule_passages(
        [
            Approved("C03", "change_of_control", "termination_right", "auto", f"[C03] {COC}"),
            Approved("C04", "exclusivity", "not_found", "auto", "contract is silent"),
        ]
    )
    assert [(r.key, r.contract_id, r.label) for r in rows] == [
        ("S1", "C03", "C03 schedule: Change of control")
    ]
    assert "termination right" in rows[0].heading
