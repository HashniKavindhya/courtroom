"""Tests for 3-level Pluggable Jury (Host, Fast-LLM, Jev SDK, Mock) and Trial Fast-Path Triage."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
import pytest

from courtroom.court import run_court_round
from courtroom.jury import JuryClient, classify_fast_track, detect_jury_backend
from courtroom.law import record_owner_decision
from courtroom.opus_client import BudgetExceededError, CourtClient, auto_detect_provider_and_models


def test_auto_detect_provider_and_jury_backend_matrix() -> None:
    assert auto_detect_provider_and_models({})["provider"] == "host"
    assert auto_detect_provider_and_models({"ANTHROPIC_API_KEY": "sk-ant"}) == {
        "provider": "anthropic",
        "jury_model": "claude-haiku-4-5",
        "judge_model": "claude-sonnet-4-6",
    }
    assert auto_detect_provider_and_models({"OPENAI_API_KEY": "sk-oai"})["jury_model"] == "gpt-4o-mini"
    assert auto_detect_provider_and_models({"AWS_PROFILE": "dev"})["provider"] == "bedrock"

    # Backend resolution matrix
    b_host, _ = detect_jury_backend("auto", env={}, jev_available=False)
    assert b_host == "host"

    b_llm, cfg_llm = detect_jury_backend("auto", env={"ANTHROPIC_API_KEY": "k"}, jev_available=False)
    assert b_llm == "llm"
    assert cfg_llm["model"] == "claude-haiku-4-5"

    b_jev, cfg_jev = detect_jury_backend("auto", env={"TYPESAFE_API_KEY": "t"}, jev_available=True)
    assert b_jev == "jev"
    assert cfg_jev["sdk_installed"] is True

    # Missing SDK falls back gracefully when auto
    b_fb, _ = detect_jury_backend("auto", env={"TYPESAFE_API_KEY": "t"}, jev_available=False)
    assert b_fb == "host"

    b_mock, _ = detect_jury_backend("mock", env={})
    assert b_mock == "mock"


def test_host_zero_key_jury_and_llm_cache_budget(tmp_path: Path) -> None:
    # Level 0: Zero-key Host mode returns structured rubric + deterministic triage
    host_jury = JuryClient(backend="host", ledger_path=tmp_path / "l.json", cache_dir=tmp_path / "c")
    ok = host_jury.evaluate_drift(
        {"goal": "Fix checkout", "action_summary": "Validate promo expiry", "changed_files": ["src/checkout.py"]}
    )
    assert ok["backend"] == "host"
    assert ok["action"] == "pass"
    assert ok["host_prompt"] is not None
    assert ok["host_prompt"]["expected_schema"] == "jury_decision"

    stuck = host_jury.evaluate_drift(
        {
            "goal": "Fix checkout",
            "action_summary": "Retry failing test",
            "changed_files": ["src/checkout.py"],
            "consecutive_failures": 2,
        }
    )
    assert stuck["action"] == "escalate_judge"
    assert stuck["drift_type"] == "stuck_loop"

    # Level 1: LLM mode with CourtClient disk cache + budget cap
    llm_client = CourtClient(
        ledger_path=tmp_path / "llm_ledger.json",
        cache_dir=tmp_path / "llm_cache",
        budget_usd=0.05,
        model="claude-haiku-4-5",
        provider="mock",  # exercise CourtClient cache/budget path offline
    )
    llm_jury = JuryClient(backend="llm", client=llm_client)
    calls = {"n": 0}

    def _factory(role, sys_p, usr_p):
        calls["n"] += 1
        return {
            "backend": "llm",
            "on_track": 0.91,
            "scope_creep": 0.12,
            "drift_type": "aligned",
            "risk_level": "low",
            "confidence": 0.93,
            "action": "pass",
            "reason": "Aligned edit.",
        }

    pkt = {"goal": "Add promo", "action_summary": "Add promo expiry check", "changed_files": ["src/checkout.py"]}
    first = llm_jury.evaluate_drift(pkt, response_factory=_factory)
    second = llm_jury.evaluate_drift(pkt, response_factory=_factory)
    assert first["action"] == "pass"
    assert second["action"] == "pass"
    assert calls["n"] == 1  # Second hit came from SHA-256 disk cache

    # Budget exceeded guard blocks before spending
    tiny_client = CourtClient(
        ledger_path=tmp_path / "tiny_ledger.json",
        cache_dir=tmp_path / "tiny_cache",
        budget_usd=0.000001,
        model="claude-haiku-4-5",
        provider="mock",
    )
    tiny_jury = JuryClient(backend="llm", client=tiny_client)
    with pytest.raises(BudgetExceededError):
        tiny_jury.evaluate_drift(pkt, response_factory=_factory)


def test_jev_backend_with_fake_typesafe_sdk_and_blinding(tmp_path: Path) -> None:
    captured_states: list[str] = []

    class _FakeJevClient:
        def __init__(self, scenario: str = "aligned") -> None:
            self.scenario = scenario

        def system_one(self, state: str, questions: dict) -> SimpleNamespace:
            captured_states.append(state)
            if self.scenario == "drift":
                return SimpleNamespace(
                    answers={
                        "on_track": SimpleNamespace(noul=0.22),
                        "scope_creep": SimpleNamespace(noul=0.88),
                        "drift_type": SimpleNamespace(choice="tangential_refactor", confidence=0.91),
                        "risk_level": SimpleNamespace(level="high"),
                    }
                )
            if self.scenario == "trial_b":
                return SimpleNamespace(
                    answers={
                        "winner": SimpleNamespace(choice="B", confidence=0.96),
                        "law_compliant": SimpleNamespace(noul=0.94),
                    }
                )
            return SimpleNamespace(
                answers={
                    "on_track": SimpleNamespace(noul=0.95),
                    "scope_creep": SimpleNamespace(noul=0.05),
                    "drift_type": SimpleNamespace(choice="aligned", confidence=0.97),
                    "risk_level": SimpleNamespace(level="low"),
                }
            )

    jev_ok = JuryClient(backend="jev", jev_client=_FakeJevClient("aligned"), ledger_path=tmp_path / "l.json", cache_dir=tmp_path / "c")
    res_ok = jev_ok.evaluate_drift({"goal": "Checkout promo", "action_summary": "Validate code", "changed_files": ["src/checkout.py"]})
    assert res_ok["backend"] == "jev"
    assert res_ok["action"] == "pass"
    assert res_ok["on_track"] == pytest.approx(0.95)

    jev_drift = JuryClient(backend="jev", jev_client=_FakeJevClient("drift"), ledger_path=tmp_path / "l.json", cache_dir=tmp_path / "c")
    res_drift = jev_drift.evaluate_drift({"goal": "Checkout promo", "action_summary": "Refactor auth", "changed_files": ["src/auth.py"]})
    assert res_drift["action"] == "block"
    assert res_drift["drift_type"] == "tangential_refactor"

    # Provenance labels must be neutralized before Jev sees trial inputs
    jev_trial = JuryClient(backend="jev", jev_client=_FakeJevClient("trial_b"), ledger_path=tmp_path / "l.json", cache_dir=tmp_path / "c")
    tri = jev_trial.triage_trial(
        doc_id="DOC-2",
        submission_a={"note": "Party A (production) ours"},
        submission_b={"note": "Party B (independent)"},
        fact_check=[{"party": "B", "field": "status", "quote_or_ref": "REVOKED", "status": "VERIFIED"}],
        law_text="production output must match source",
    )
    assert tri["winner"] == "B"
    assert tri["escalate_to_judge"] is False
    assert "production output" not in captured_states[-1]
    assert "Party A (production)" not in captured_states[-1]


def test_court_trial_fast_path_skips_judge_when_confident_and_escalates_hung_jury(tmp_path: Path) -> None:
    law_dir = tmp_path / "law"
    record_owner_decision(law_dir, "OD-1", "2026-01-01", "Source text decides status.")

    manifest = {
        "documents": [
            {
                "doc_id": "DOC-1",
                "text": "<p>Application #B-202 is REVOKED due to expired bond.</p>",
                "oracle_hint": {"status": "REVOKED"},
            }
        ]
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    ours_path = tmp_path / "ours.json"
    ours_path.write_text(json.dumps({"DOC-1": {"status": "PENDING"}}), encoding="utf-8")

    judge_calls = {"count": 0}

    def _custom_factory(role, sys_p, usr_p):
        if role == "generator":
            return {"doc_id": "DOC-1", "extraction": {"status": "REVOKED"}, "blind_assertions": [], "notes": ""}
        if role == "advocate_a":
            return {
                "opening": "Submission A keeps PENDING.",
                "rebuttal": "",
                "conceded_fields": [],
                "citations": [{"field": "status", "quote": "Application #B-202"}],
            }
        if role == "advocate_b":
            return {
                "opening": "Submission B extracts REVOKED.",
                "rebuttal": "",
                "conceded_fields": [],
                "citations": [{"field": "status", "quote": "REVOKED due to expired bond."}],
            }
        if role == "trial_judge":
            judge_calls["count"] += 1
            return {
                "winner": "B",
                "field_rulings": {},
                "decisive_quote": "REVOKED due to expired bond.",
                "accepted_but_wrong": False,
                "rationale": "Judge fallback decided B.",
                "cited_rules": [],
            }
        raise ValueError(role)

    # 1. High-confidence Jury settles via fast-path with ZERO trial_judge calls
    fast_client = CourtClient(tmp_path / "l1.json", tmp_path / "c1", provider="mock")

    class _FastJury(JuryClient):
        def triage_trial(self, *args, **kwargs):
            return {
                "backend": "jev",
                "winner": "B",
                "law_compliant": 0.98,
                "confidence": 0.96,
                "escalate_to_judge": False,
                "rationale": "Verified quote proves REVOKED.",
            }

    run_court_round(
        ours_path=ours_path,
        manifest_path=manifest_path,
        law_dir=law_dir,
        out_dir=tmp_path / "round-fast",
        client=fast_client,
        response_factory=_custom_factory,
        jury=_FastJury(backend="mock", ledger_path=tmp_path / "jl1.json", cache_dir=tmp_path / "jc1"),
    )
    assert judge_calls["count"] == 0
    fast_trial = json.loads((tmp_path / "round-fast" / "trials" / "DOC-1.json").read_text(encoding="utf-8"))
    assert fast_trial["ruling"]["decided_by"] == "jury_fast_path"
    assert fast_trial["ruling"]["winner"] == "B"
    assert fast_trial["ruling"]["decisive_quote_verified"] is True

    # 2. Hung jury escalates to System-2 Trial Judge
    slow_client = CourtClient(tmp_path / "l2.json", tmp_path / "c2", provider="mock")

    class _HungJury(JuryClient):
        def triage_trial(self, *args, **kwargs):
            return {
                "backend": "jev",
                "winner": "hung_jury",
                "law_compliant": 0.72,
                "confidence": 0.58,
                "escalate_to_judge": True,
                "rationale": "Ambiguous evidence; escalate to Judge.",
            }

    run_court_round(
        ours_path=ours_path,
        manifest_path=manifest_path,
        law_dir=law_dir,
        out_dir=tmp_path / "round-escalate",
        client=slow_client,
        response_factory=_custom_factory,
        jury=_HungJury(backend="mock", ledger_path=tmp_path / "jl2.json", cache_dir=tmp_path / "jc2"),
    )
    assert judge_calls["count"] == 1
    esc_trial = json.loads((tmp_path / "round-escalate" / "trials" / "DOC-1.json").read_text(encoding="utf-8"))
    assert esc_trial["ruling"]["decided_by"] == "trial_judge"
    assert esc_trial["ruling"]["winner"] == "B"


def test_classify_fast_track() -> None:
    assert classify_fast_track(["src/utils/strings.py"], 8)["fast_track"] is True
    assert classify_fast_track(["src/auth/login.py"], 5)["fast_track"] is False
    assert classify_fast_track(["src/billing/x.py"], 4, forbidden_files=["src/billing/**"])["recommended_tier"] == "layer_0_block"
