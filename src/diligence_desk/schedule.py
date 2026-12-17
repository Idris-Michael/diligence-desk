"""The diligence schedule: the fields a buyer's lawyer needs from each contract in the data room.

One set of types serves three jobs: the answer key (data/gold.json), the generator's spec, and
(later) the output type of the extraction agent. Every field is either a value or NOT_FOUND;
"the contract is silent" is an answer, not a gap.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

NOT_FOUND = "not_found"


class ChangeOfControl(StrEnum):
    CONSENT_REQUIRED = (
        "consent_required"  # counterparty's consent needed on a change of control of the target
    )
    TERMINATION_RIGHT = "termination_right"  # counterparty may terminate on a change of control
    NOTICE_ONLY = "notice_only"  # target must notify; no consent, no termination right
    NOT_FOUND = NOT_FOUND


class Assignment(StrEnum):
    CONSENT_REQUIRED = "consent_required"
    FREE_TO_AFFILIATES = "free_to_affiliates"  # freely assignable within the group, consent otherwise
    PROHIBITED = "prohibited"
    NOT_FOUND = NOT_FOUND


class Exclusivity(StrEnum):
    TARGET_BOUND = "target_bound"  # the target company is restricted
    COUNTERPARTY_BOUND = "counterparty_bound"
    NON_EXCLUSIVE = "non_exclusive"  # expressly stated
    NOT_FOUND = NOT_FOUND


class LiabilityCap(StrEnum):
    FIXED_AMOUNT = "fixed_amount"
    FEES_MULTIPLE = "fees_multiple"  # e.g. fees paid in the 12 months before the claim
    UNCAPPED = "uncapped"  # expressly unlimited
    NOT_FOUND = NOT_FOUND


class TerminationForConvenience(StrEnum):
    EITHER_PARTY = "either_party"
    COUNTERPARTY_ONLY = "counterparty_only"
    TARGET_ONLY = "target_only"
    NOT_FOUND = NOT_FOUND


class Schedule(BaseModel):
    """The graded fields. Free text (`liability_cap_text`, `governing_law`) is graded by normalised match."""

    governing_law: str = Field(description='Jurisdiction, e.g. "England and Wales", or "not_found"')
    change_of_control: ChangeOfControl
    assignment: Assignment
    exclusivity: Exclusivity
    liability_cap: LiabilityCap
    liability_cap_text: str = Field(description='The cap as written, e.g. "£2,000,000", or "not_found"')
    termination_for_convenience: TerminationForConvenience


SCHEDULE_FIELDS: tuple[str, ...] = tuple(Schedule.model_fields)


def red_flags(s: Schedule) -> list[str]:
    """What a buyer must act on before completion. Deterministic: the model never decides this."""
    flags: list[str] = []
    if s.change_of_control in (ChangeOfControl.CONSENT_REQUIRED, ChangeOfControl.TERMINATION_RIGHT):
        flags.append(f"change_of_control:{s.change_of_control}")
    if s.assignment in (Assignment.CONSENT_REQUIRED, Assignment.PROHIBITED):
        flags.append(f"assignment:{s.assignment}")
    if s.exclusivity is Exclusivity.TARGET_BOUND:
        flags.append("exclusivity:target_bound")
    if s.liability_cap is LiabilityCap.UNCAPPED:
        flags.append("liability_cap:uncapped")
    if s.termination_for_convenience is TerminationForConvenience.COUNTERPARTY_ONLY:
        flags.append("termination_for_convenience:counterparty_only")
    return flags
