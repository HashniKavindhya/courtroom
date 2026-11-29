"""Tests for Anti-Drift Task Docket, O(1) context packets, and Retry Circuit Breaker."""

from __future__ import annotations

import json
from pathlib import Path
import pytest

from courtroom.docket import (
    MAX_RECENT_EVENTS,
    build_compact_context_packet,
    check_checkpoint,
    check_completion_gate,
    create_docket_from_plan,
    load_docket,
    record_step_progress,
)
from courtroom.jury import JuryClient
from courtroom.law import record_owner_decision
from courtroom.opus_client import CourtClient
from courtroom.plan_court import challenge, judge


def _write_sample_plan(tmp_path: Path) -> Path:
    src = tmp_path / "src" / "checkout.py"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text("def apply_promo(code):\n    return code.upper()\n", encoding="utf-8")

    plan = {
        "plan_id": "PLAN-021",
        "mode": "software",
        "goal": "Add promo codes without breaking saved-card checkout.",
        "blast_radius": {
            "allowed_files": ["src/checkout.py", "tests/test_checkout.py"],
            "forbidden_files": ["src/billing/**", "migrations/**"],
            "expected_deltas": {},
        },
        "items": [
            {
                "id": "ITEM-1",
                "title": "Validate promo expiry",
                "change": "Reject expired promo codes.",
                "rationale": "Prevent expired discounts.",
                "evidence_ids": ["E1"],
                "risks": [],
                "verification": "Unit test expired promo.",
            },
            {
                "id": "ITEM-2",
                "title": "Preserve savedCardId",
                "change": "Keep savedCardId in checkout payload.",
                "rationale": "Avoid checkout regression.",
                "evidence_ids": ["E1"],
                "risks": [],
                "verification": "Spec test saved-card submit.",
            },
        ],
        "evidence": [
            {
                "id": "E1",
                "source": "src/checkout.py",
                "finding": "apply_promo exists",
                "ast_ref": "src/checkout.py:apply_promo",
            }
        ],
    }
    plan_path = tmp_path / "PLAN-021.json"
    plan_path.write_text(json.dumps(plan, indent=2), encoding="utf-8")
    return plan_path


def test_docket_creation_blast_radius_zero_cost_and_o1_bounds(tmp_path: Path) -> None:
    plan_path = _write_sample_plan(tmp_path)
    docket_path = tmp_path / ".courtroom_data" / "docket.json"

    rejected_verdict = tmp_path / "rejected.verdict.json"
    rejected_verdict.write_text(json.dumps({"plan_id": "PLAN-021", "overall": "rejected"}), encoding="utf-8")
    with pytest.raises(ValueError, match="rejected"):
        create_docket_from_plan(plan_path, docket_path, verdict_path=rejected_verdict)

    docket = create_docket_from_plan(plan_path, docket_path)
    assert docket["status"] == "active"
    assert len(docket["items"]) == 2

    # Spy jury ensures Layer-0 blast-radius violation NEVER invokes Jury ($0.00)
    class _SpyJury(JuryClient):
        def __init__(self) -> None:
            super().__init__(backend="mock", ledger_path=tmp_path / "l.json", cache_dir=tmp_path / "c")
            self.calls = 0

        def evaluate_drift(self, packet, **kwargs):  # type: ignore[override]
            self.calls += 1
            return super().evaluate_drift(packet, **kwargs)

    spy_jury = _SpyJury()

    # Forbidden file blocked at Layer 0 with 0 jury calls
    res_forb = check_checkpoint(docket_path, ["src/billing/webhooks.py"], "tidy billing", jury=spy_jury)
    assert res_forb["action"] == "block"
    assert res_forb["layer"] == "system_0_blast_radius"
    assert res_forb["cost_usd"] == 0.0
    assert spy_jury.calls == 0

    # Unapproved file outside allowed_files blocked at Layer 0
    res_unapp = check_checkpoint(docket_path, ["src/auth/login.py"], "tweak auth", jury=spy_jury)
    assert res_unapp["action"] == "block"
    assert spy_jury.calls == 0

    # Allowed file passes Layer 0 and invokes System-1 Jury
    for idx in range(10):
        res_ok = check_checkpoint(
            docket_path,
            ["src/checkout.py"],
            f"Implement ITEM-1 step {idx}",
            jury=spy_jury,
        )
        assert res_ok["action"] == "pass"
        assert res_ok["layer"] == "system_1_jury"

    loaded = load_docket(docket_path)
    assert len(loaded["recent_events"]) <= MAX_RECENT_EVENTS

    # Compact context packet stays strictly bounded even with huge diff + law inputs
    huge_diff = "+" + ("x" * 20000)
    huge_law = "LAW " * 5000
    packet = build_compact_context_packet(
        loaded,
        changed_files=["src/checkout.py"],
        action_summary="Working on ITEM-1",
        diff_text=huge_diff,
        routed_law_text=huge_law,
        max_chars=3000,
    )
    assert len(json.dumps(packet)) <= 3200
    assert len(packet["diff_excerpt"]) <= 1500
    assert len(packet["routed_law"]) <= 2200


def test_circuit_breaker_and_completion_gate(tmp_path: Path) -> None:
    plan_path = _write_sample_plan(tmp_path)
    docket_path = tmp_path / "docket.json"
    create_docket_from_plan(plan_path, docket_path, max_retries=3)

    # Incomplete items fail completion gate
    gate_early = check_completion_gate(docket_path)
    assert gate_early["passed"] is False
    assert len(gate_early["open_items"]) == 2

    # 2 failures -> active; 3rd failure -> circuit breaker halts docket
    d1 = record_step_progress(docket_path, "ITEM-1", "in_progress", failed=True)
    assert d1["status"] == "active"
    assert d1["consecutive_failures"] == 1

    d2 = record_step_progress(docket_path, "ITEM-1", "in_progress", failed=True)
    assert d2["status"] == "active"

    d3 = record_step_progress(docket_path, "ITEM-1", "in_progress", failed=True)
    assert d3["status"] == "halted"
    assert "Circuit breaker" in (d3["halt_reason"] or "")

    # Subsequent checkpoints are immediately blocked at System 0
    blk = check_checkpoint(docket_path, ["src/checkout.py"], "keep trying")
    assert blk["action"] == "block"
    assert blk["layer"] == "system_0_circuit_breaker"

    # Successful verification resets consecutive_failures & folds summary
    d_ok1 = record_step_progress(
        docket_path, "ITEM-1", "verified", summary="Expired promo rejection verified by unit test."
    )
    assert d_ok1["status"] == "active"
    assert d_ok1["consecutive_failures"] == 0
    assert any(s.startswith("ITEM-1:") for s in d_ok1["completed_summaries"])

    d_ok2 = record_step_progress(docket_path, "ITEM-2", "done", summary="savedCardId preserved.")
    assert d_ok2["status"] == "completed"

    gate_done = check_completion_gate(docket_path)
    assert gate_done["passed"] is True


def test_plan_judge_auto_creates_docket(tmp_path: Path) -> None:
    plan_path = _write_sample_plan(tmp_path)
    law_dir = tmp_path / "law"
    record_owner_decision(law_dir, "OD-1", "2026-01-01", "Verify all AST refs.")

    client = CourtClient(tmp_path / "ledger.json", tmp_path / "cache", provider="mock")
    chal = challenge(plan_path, law_dir, client=client, repo_root=tmp_path)
    reb = {
        "plan_id": "PLAN-021",
        "responses": [
            {
                "objection_id": obj["id"],
                "item_id": obj["item_id"],
                "stance": "defend",
                "argument": "AST verified.",
                "evidence_ids": ["E1"],
            }
            for obj in chal["objections"]
        ],
    }
    reb_path = tmp_path / "PLAN-021.rebuttal.json"
    reb_path.write_text(json.dumps(reb), encoding="utf-8")

    docket_path = tmp_path / "auto_docket.json"
    verdict = judge(
        plan_path=plan_path,
        rebuttal_path=reb_path,
        challenge_path=tmp_path / "PLAN-021.challenge.json",
        law_dir=law_dir,
        client=client,
        repo_root=tmp_path,
        docket_path=docket_path,
    )
    assert verdict["overall"] == "approved"
    assert docket_path.is_file()
    loaded = load_docket(docket_path)
    assert loaded["plan_id"] == "PLAN-021"
    assert loaded["allowed_files"] == ["src/checkout.py", "tests/test_checkout.py"]
