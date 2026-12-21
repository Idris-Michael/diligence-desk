"""The red-flag report, built from approved fields only.

A field is approved when the gate passed it (verified quote, high confidence, clean source) and no lawyer
has overruled it, or when a lawyer accepted or edited it. Everything else (sent to review and not yet
decided, or rejected) is left out of the schedule and listed as pending, so the report never reads
"clear" for a contract nobody has finished checking. Red flags come from approved values by the same
rule table the extraction eval uses. The export refuses to run if the review log's chain is broken.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from io import BytesIO
from typing import Any, Literal

from sqlalchemy import Engine

from diligence_desk.extract import FieldResult, Status
from diligence_desk.schedule import NOT_FOUND, field_flag

Basis = Literal["auto", "accepted", "edited"]
FIELD_LABELS = {
    "governing_law": "Governing law",
    "change_of_control": "Change of control",
    "assignment": "Assignment",
    "exclusivity": "Exclusivity",
    "liability_cap": "Liability cap",
    "liability_cap_text": "Cap as written",
    "termination_for_convenience": "Termination for convenience",
}


class ExportRefused(RuntimeError):
    """The report would not be trustworthy, so it is not produced."""


@dataclass(frozen=True)
class Approved:
    contract_id: str
    field: str
    value: str
    basis: Basis
    evidence: str  # verified quote(s), or the lawyer's reason for an edit
    by: str = ""
    flag: str | None = None


@dataclass(frozen=True)
class Pending:
    contract_id: str
    field: str
    extracted: str
    why: str


@dataclass
class Report:
    run_id: str
    generated_at: str
    log_entries: int
    log_head: str
    approved: list[Approved] = field(default_factory=list)
    pending: list[Pending] = field(default_factory=list)

    @property
    def flags(self) -> list[Approved]:
        return [a for a in self.approved if a.flag]

    def contracts(self) -> list[str]:
        return sorted({a.contract_id for a in self.approved} | {p.contract_id for p in self.pending})

    def pending_by_contract(self) -> dict[str, int]:
        out: dict[str, int] = defaultdict(int)
        for p in self.pending:
            out[p.contract_id] += 1
        return dict(out)


def _quotes(f: FieldResult) -> str:
    return " | ".join(f"[{q.doc_id}] {q.text}" for q in f.quotes if q.verified)


def build(
    run_id: str,
    fields: list[FieldResult],
    decisions: dict[tuple[str, str], dict[str, Any]],
    log_entries: int = 0,
    log_head: str = "",
) -> Report:
    """Pure: which fields are approved, which are pending, and the red flags among the approved."""
    report = Report(run_id, datetime.now(UTC).isoformat(timespec="seconds"), log_entries, log_head)
    for f in fields:
        d = decisions.get((f.contract_id, f.field))
        if d is None and f.status is Status.AUTO_OK:
            report.approved.append(_approved(f, f.value, "auto", _quotes(f) or "contract is silent"))
        elif d is None:
            why = ", ".join(f.reasons) or "sent to review"
            report.pending.append(Pending(f.contract_id, f.field, f.value, f"awaiting review: {why}"))
        elif d["action"] == "reject":
            report.pending.append(
                Pending(f.contract_id, f.field, f.value, f"rejected by {d['reviewer']}: {d['note']}")
            )
        elif d["action"] == "edit":
            report.approved.append(
                _approved(f, str(d["final_value"]), "edited", f"lawyer's reason: {d['note']}", d["reviewer"])
            )
        elif d["final_value"] != f.value:
            # Accepting a value an earlier edit set: the extracted quotes back the OLD value, so they are
            # not evidence for this one. The lawyer's edit (in the review log) is.
            note = f"; latest note: {d['note']}" if d["note"] else ""
            evidence = f"value set by a lawyer's edit (see review log){note}"
            report.approved.append(_approved(f, str(d["final_value"]), "edited", evidence, d["reviewer"]))
        else:
            evidence = _quotes(f) or ("contract is silent" if f.value == NOT_FOUND else "")
            if d["note"]:
                evidence = f"{evidence} | lawyer's note: {d['note']}".strip(" |")
            report.approved.append(_approved(f, str(d["final_value"]), "accepted", evidence, d["reviewer"]))
    return report


def _approved(f: FieldResult, value: str, basis: Basis, evidence: str, by: str = "") -> Approved:
    return Approved(f.contract_id, f.field, value, basis, evidence, by, field_flag(f.field, value))


def load(engine: Engine, run: str = "latest") -> Report:
    from diligence_desk.results import load_run, resolve_run
    from diligence_desk.review import latest, log, verify

    ok, message, n = verify(engine)
    if not ok:
        raise ExportRefused(f"review log failed verification ({message}); not exporting")
    run_id = resolve_run(engine, run)
    _, fields = load_run(engine, run_id)
    head = log(engine, limit=1)
    return build(run_id, fields, latest(engine, run_id), n, str(head[0]["hash"]) if head else "")


# ── Writers ───────────────────────────────────────────────────────────────────


def _provenance(r: Report) -> list[tuple[str, str]]:
    return [
        ("Extraction run", r.run_id),
        ("Generated (UTC)", r.generated_at),
        ("Review log", f"{r.log_entries} entries, chain verified at export"),
        ("Review log head hash", r.log_head or "(empty log)"),
        ("Rule", "Only approved fields appear; red flags are computed from approved values by code."),
        ("Data", "Synthetic data room. Decision support only: a solicitor remains responsible."),
    ]


def to_xlsx(r: Report) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    bold, red = Font(bold=True), PatternFill("solid", fgColor="F7E3DF")
    sheets: dict[str, tuple[list[str], Sequence[Approved | Pending]]] = {
        "Red flags": (["Contract", "Field", "Value", "Basis", "Approved by", "Evidence"], r.flags),
        "Schedule": (
            ["Contract", "Field", "Value", "Basis", "Approved by", "Red flag", "Evidence"],
            r.approved,
        ),
        "Pending review": (
            ["Contract", "Field", "Extracted value", "Why it is not in the schedule"],
            r.pending,
        ),
    }
    wb.remove(wb.worksheets[0])  # the default blank sheet
    for title, (head, rows) in sheets.items():
        ws = wb.create_sheet(title)
        ws.append(head)
        for c in ws[1]:
            c.font = bold
        for x in rows:
            label = FIELD_LABELS.get(x.field, x.field)
            if isinstance(x, Pending):
                ws.append([x.contract_id, label, x.extracted, x.why])
            elif title == "Schedule":
                ws.append([x.contract_id, label, x.value, x.basis, x.by, "yes" if x.flag else "", x.evidence])
                if x.flag:
                    for c in ws[ws.max_row]:
                        c.fill = red
            else:
                ws.append([x.contract_id, label, x.value, x.basis, x.by, x.evidence])
        for col, width in zip("ABCDEFG", (10, 26, 34, 10, 16, 12, 90), strict=False):
            ws.column_dimensions[col].width = width
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.freeze_panes = "A2"
    prov = wb.create_sheet("Provenance")
    for k, v in _provenance(r):
        prov.append([k, v])
        prov.cell(prov.max_row, 1).font = bold
    prov.column_dimensions["A"].width = 24
    prov.column_dimensions["B"].width = 100
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def to_docx(r: Report) -> bytes:
    from docx import Document

    doc = Document()
    doc.add_heading("Red-flag report: Project Brindlecote", 0)
    pending = r.pending_by_contract()
    doc.add_paragraph(
        f"{len(r.flags)} red flags in {len({a.contract_id for a in r.flags})} contracts, "
        f"from approved fields only. {len(r.pending)} fields in {len(pending)} contracts are still "
        "pending review and are not reflected below: those contracts are not cleared."
    )
    doc.add_heading("Red flags", 1)
    t = doc.add_table(rows=1, cols=4)
    t.style = "Light Grid Accent 1"
    for c, h in zip(t.rows[0].cells, ("Contract", "Issue", "Basis", "Evidence"), strict=True):
        c.text = h
    for a in r.flags:
        row = t.add_row().cells
        row[0].text = a.contract_id
        row[1].text = f"{FIELD_LABELS.get(a.field, a.field)}: {a.value.replace('_', ' ')}"
        row[2].text = a.basis + (f" ({a.by})" if a.by else "")
        row[3].text = a.evidence
    if pending:
        doc.add_heading("Not cleared: fields pending review", 1)
        for cid, n in sorted(pending.items()):
            doc.add_paragraph(f"{cid}: {n} field{'s' if n > 1 else ''} pending", style="List Bullet")
    doc.add_heading("Provenance", 1)
    for k, v in _provenance(r):
        doc.add_paragraph(f"{k}: {v}")
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()
