"""The answer key must hold the position after amendment, with evidence from the amending document;
otherwise the eval would reward an extractor that ignores later documents."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import gold
import pytest
from spec import build_spec


def _drafts(tmp_path: Path, spec: dict[str, Any]) -> None:
    for d in [*spec["contracts"], *spec["amendments"]]:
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
        if "amends" in d:
            field = next(iter(d["changes"]))
            ev["liability_cap" if field == "liability_cap_text" else field] = [
                f"amending sentence for {d['id']}"
            ]
        else:
            ev["governing_law"] = [f"base sentence for {d['id']}"]
        (tmp_path / f"{d['id']}.json").write_text(
            json.dumps({"title": f"Doc {d['id']}", "evidence": ev}), encoding="utf-8"
        )


@pytest.fixture
def key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    spec = build_spec()
    _drafts(tmp_path, spec)
    monkeypatch.setattr(gold, "SRC", tmp_path)
    return {"spec": spec, "gold": gold.build_gold(spec)}


def test_amended_values_and_evidence_come_from_the_amendment(key: dict[str, Any]) -> None:
    for a in key["spec"]["amendments"]:
        entry = key["gold"]["contracts"][a["amends"]]
        field, value = next(iter(a["changes"].items()))
        assert entry["schedule"][field] == value
        assert entry["base_schedule"][field] != value  # the change is real
        ev = entry["evidence"]["liability_cap" if field == "liability_cap_text" else field]
        assert ev == [{"doc": a["id"], "quote": f"amending sentence for {a['id']}"}]
        assert entry["amended_by"][0]["id"] == a["id"]


def test_red_flags_follow_the_amended_position(key: dict[str, Any]) -> None:
    added_coc = next(a for a in key["spec"]["amendments"] if "change_of_control" in a["changes"])
    assert "change_of_control:termination_right" in key["gold"]["contracts"][added_coc["amends"]]["red_flags"]
    lifted = next(a for a in key["spec"]["amendments"] if "exclusivity" in a["changes"])
    assert "exclusivity:target_bound" not in key["gold"]["contracts"][lifted["amends"]]["red_flags"]


def test_spot_check_covers_every_risky_kind(key: dict[str, Any]) -> None:
    g = key["gold"]
    ids = gold.spot_check_ids(g, seed=1)
    cs = [g["contracts"][i] for i in ids]
    assert len(set(ids)) == gold.SPOT_CHECK_N
    assert any(c["format"] == "scan" for c in cs)
    assert any(c["amended_by"] for c in cs)
    for trap in ("cross_reference", "misleading_heading", "injection"):
        assert any(trap in c["traps"] for c in cs), trap
    md = gold.spot_check_md(g, ids)
    assert md.count("- [ ] **red flags**") == gold.SPOT_CHECK_N
