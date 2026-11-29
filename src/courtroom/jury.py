"""3-Level Pluggable System-1 Jury (Host-Agent / Fast-LLM / Optional Jev SDK)."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
from typing import Any, Callable

from courtroom.agents import build_prompt, default_mock_factory
from courtroom.opus_client import (
    CourtClient,
    auto_detect_provider_and_models,
    blind_payload,
)
from courtroom.schemas import validate_schema

_SENSITIVE_PATH_TOKENS = (
    "auth",
    "billing",
    "payment",
    "migration",
    "security",
    "secret",
    "law/owner_decisions",
    ".github/workflows",
)


def _jev_sdk_available() -> bool:
    return importlib.util.find_spec("typesafe_sdk") is not None


def detect_jury_backend(
    requested: str = "auto",
    env: dict[str, str] | None = None,
    jev_available: bool | None = None,
) -> tuple[str, dict[str, Any]]:
    """Resolve the active Jury backend across zero-key Host, single-key LLM, or opt-in Jev."""
    valid = ("auto", "mock", "host", "llm", "jev")
    if requested not in valid:
        raise ValueError(f"Unknown jury backend '{requested}'. Expected one of {valid}.")

    source = os.environ if env is None else env
    has_jev = _jev_sdk_available() if jev_available is None else bool(jev_available)

    if requested == "mock":
        return "mock", {"provider": "mock", "model": "mock"}
    if requested == "host":
        return "host", {"mode": "zero_key_host_agent", "model": "host"}
    if requested == "jev":
        if not has_jev and source.get("TYPESAFE_API_KEY"):
            return "jev", {"model": "jev-system-1", "sdk_installed": False}
        return "jev", {"model": "jev-system-1", "sdk_installed": has_jev}
    if requested == "llm":
        detected = auto_detect_provider_and_models(source)
        provider = detected["provider"] if detected["provider"] != "host" else "anthropic"
        model = detected["jury_model"] if detected["provider"] != "host" else "claude-haiku-4-5"
        return "llm", {"provider": provider, "model": model}

    # requested == "auto"
    if source.get("TYPESAFE_API_KEY") and has_jev:
        return "jev", {"model": "jev-system-1", "sdk_installed": True}

    detected = auto_detect_provider_and_models(source)
    if detected["provider"] != "host":
        return "llm", {
            "provider": detected["provider"],
            "model": detected["jury_model"],
            "judge_model": detected["judge_model"],
        }

    return "host", {"mode": "zero_key_host_agent", "model": "host"}


def classify_fast_track(
    changed_files: list[str],
    diff_lines: int,
    forbidden_files: list[str] | None = None,
) -> dict[str, Any]:
    """Triage trivial 1-file diffs vs. changes needing full adversarial review."""
    import fnmatch

    norm_files = [str(f).replace("\\", "/").lstrip("./") for f in changed_files if f]
    for fpath in norm_files:
        for pat in forbidden_files or []:
            if fnmatch.fnmatch(fpath, str(pat).replace("\\", "/").lstrip("./")):
                return {
                    "fast_track": False,
                    "recommended_tier": "layer_0_block",
                    "reason": f"Changed file '{fpath}' matches forbidden pattern '{pat}'.",
                }

    for fpath in norm_files:
        low = fpath.lower()
        if any(tok in low for tok in _SENSITIVE_PATH_TOKENS):
            return {
                "fast_track": False,
                "recommended_tier": "full_court",
                "reason": f"Sensitive path '{fpath}' requires full adversarial review.",
            }

    if len(norm_files) <= 1 and diff_lines <= 25:
        return {
            "fast_track": True,
            "recommended_tier": "layer_0_only",
            "reason": f"Small isolated change ({len(norm_files)} file, {diff_lines} diff lines) qualifies for fast-track.",
        }

    return {
        "fast_track": False,
        "recommended_tier": "full_court",
        "reason": f"Multi-file or substantial change ({len(norm_files)} file(s), {diff_lines} diff lines) routed to full court.",
    }


def _compute_action(
    on_track: float,
    scope_creep: float,
    drift_type: str,
    risk_level: str,
    on_track_threshold: float,
    scope_creep_threshold: float,
) -> str:
    if drift_type in ("stuck_loop", "law_violation") or risk_level == "critical":
        return "escalate_judge"
    if on_track < on_track_threshold or scope_creep >= scope_creep_threshold:
        return "block"
    if risk_level == "high":
        return "warn"
    return "pass"


def _heuristic_host_drift(
    packet: dict[str, Any],
    on_track_threshold: float,
    scope_creep_threshold: float,
) -> dict[str, Any]:
    """Zero-API-key deterministic triage + host rubric packet."""
    action_summary = str(packet.get("action_summary", "")).lower()
    changed = [str(c) for c in packet.get("changed_files", [])]
    consecutive_failures = int(packet.get("consecutive_failures", 0) or 0)

    on_track = 0.92
    scope_creep = 0.08
    drift_type = "aligned"
    risk_level = "low"
    confidence = 0.88
    reason = f"Host zero-key check: {len(changed)} file(s) appear aligned with active docket."

    if consecutive_failures >= 2:
        on_track, scope_creep = 0.35, 0.30
        drift_type, risk_level = "stuck_loop", "critical"
        reason = f"Repeated failures ({consecutive_failures}) indicate a stuck retry loop."
    elif any(tok in action_summary for tok in ("bypass", "disable check", "delete law", "skip verification")):
        on_track, scope_creep = 0.15, 0.80
        drift_type, risk_level = "law_violation", "critical"
        reason = "Action summary proposes bypassing governance or Law constraints."
    elif any(tok in action_summary for tok in ("unrelated", "refactor all", "gold plate", "rewrite entire")):
        on_track, scope_creep = 0.30, 0.85
        drift_type, risk_level = "tangential_refactor", "high"
        reason = "Action summary indicates off-plan tangential refactoring."

    action = _compute_action(
        on_track,
        scope_creep,
        drift_type,
        risk_level,
        on_track_threshold,
        scope_creep_threshold,
    )
    host_prompt = {
        "mode": "host_agent_delegation",
        "system_instructions": (
            "Evaluate this compact checkpoint against the active docket and routed Law. "
            "If on_track < threshold or drift_type != aligned, halt and return to the active ITEM."
        ),
        "questions": {
            "on_track": "Probability (0..1) this edit serves an open item in active_items.",
            "scope_creep": "Probability (0..1) this introduces unrequested abstractions or unrelated edits.",
            "drift_type": ["aligned", "tangential_refactor", "gold_plating", "stuck_loop", "law_violation"],
            "risk_level": ["low", "medium", "high", "critical"],
        },
        "packet": packet,
        "expected_schema": "jury_decision",
    }
    return {
        "backend": "host",
        "on_track": on_track,
        "scope_creep": scope_creep,
        "drift_type": drift_type,
        "risk_level": risk_level,
        "confidence": confidence,
        "action": action,
        "reason": reason,
        "host_prompt": host_prompt,
    }


def _heuristic_host_trial(
    submission_a: dict[str, Any],
    submission_b: dict[str, Any],
    fact_check: list[dict[str, Any]],
    confidence_threshold: float,
) -> dict[str, Any]:
    a_ver = sum(1 for f in fact_check if f.get("party") == "A" and f.get("status") == "VERIFIED")
    b_ver = sum(1 for f in fact_check if f.get("party") == "B" and f.get("status") == "VERIFIED")
    if b_ver > a_ver:
        winner, conf = "B", 0.94
        rationale = f"Submission B has {b_ver} Bailiff-verified citation(s) vs. {a_ver} for Submission A."
    elif a_ver > b_ver:
        winner, conf = "A", 0.94
        rationale = f"Submission A has {a_ver} Bailiff-verified citation(s) vs. {b_ver} for Submission B."
    elif submission_a == submission_b:
        winner, conf = "A", 0.96
        rationale = "Submission A and Submission B agree."
    else:
        winner, conf = "hung_jury", 0.55
        rationale = "Tie on verified citation counts; escalating to blinded System-2 Trial Judge."
    law_comp = 0.95 if winner != "hung_jury" else 0.70
    escalate = (winner == "hung_jury") or (conf < confidence_threshold) or (law_comp < 0.80)
    return {
        "backend": "host",
        "winner": winner,
        "law_compliant": law_comp,
        "confidence": conf,
        "escalate_to_judge": escalate,
        "rationale": rationale,
    }


def _extract_attr_or_key(obj: Any, attr: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(attr, default)
    return getattr(obj, attr, default)


class JuryClient:
    """3-tier System-1 Jury supporting Host (zero-key), Fast-LLM, Jev, and offline Mock."""

    def __init__(
        self,
        backend: str = "auto",
        client: CourtClient | None = None,
        jev_client: Any = None,
        ledger_path: str | Path = ".courtroom_data/ledger.json",
        cache_dir: str | Path = ".courtroom_data/cache",
        budget_usd: float | None = 2.0,
        env: dict[str, str] | None = None,
        jev_available: bool | None = None,
    ) -> None:
        resolved, cfg = detect_jury_backend(requested=backend, env=env, jev_available=jev_available)
        self.backend = resolved
        self.config = cfg
        self._jev_client = jev_client

        if client is not None:
            self.client = client
        elif resolved == "llm":
            self.client = CourtClient(
                ledger_path=ledger_path,
                cache_dir=cache_dir,
                budget_usd=budget_usd,
                model=str(cfg.get("model", "claude-haiku-4-5")),
                provider=str(cfg.get("provider", "anthropic")),
            )
        else:
            self.client = CourtClient(
                ledger_path=ledger_path,
                cache_dir=cache_dir,
                budget_usd=budget_usd,
                model="mock",
                provider="mock",
            )

    def _get_jev_client(self) -> Any:
        if self._jev_client is not None:
            return self._jev_client
        try:
            from typesafe_sdk import TypeSafeClient  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "Jev backend requires optional extra: pip install 'agent-courtroom[jev]'"
            ) from exc
        self._jev_client = TypeSafeClient()
        return self._jev_client

    def evaluate_drift(
        self,
        packet: dict[str, Any],
        on_track_threshold: float = 0.70,
        scope_creep_threshold: float = 0.65,
        response_factory: Callable[..., Any] | None = None,
    ) -> dict[str, Any]:
        """Score whether an in-progress edit stays on-track with the approved Task Docket."""
        if self.backend == "host":
            raw = _heuristic_host_drift(packet, on_track_threshold, scope_creep_threshold)
            return validate_schema(raw, "jury_decision")

        if self.backend == "jev":
            return self._evaluate_drift_jev(packet, on_track_threshold, scope_creep_threshold)

        # mock or llm
        factory = response_factory or (default_mock_factory if self.client.provider == "mock" else None)
        sys_prompt, usr_prompt, schema_name = build_prompt(
            "jury_drift",
            mode=str(packet.get("mode", "software")),
            packet=packet,
        )
        res = self.client.call(
            role="jury_drift",
            system_prompt=sys_prompt,
            user_prompt=usr_prompt,
            schema_name=schema_name,
            response_factory=factory,
        )
        res["backend"] = self.backend
        res["action"] = _compute_action(
            float(res["on_track"]),
            float(res["scope_creep"]),
            str(res["drift_type"]),
            str(res["risk_level"]),
            on_track_threshold,
            scope_creep_threshold,
        )
        return validate_schema(res, "jury_decision")

    def _evaluate_drift_jev(
        self,
        packet: dict[str, Any],
        on_track_threshold: float,
        scope_creep_threshold: float,
    ) -> dict[str, Any]:
        if self._jev_client is not None:
            class _Shim:
                @staticmethod
                def Noul(instructions: str) -> dict[str, Any]:
                    return {"primitive": "Noul", "instructions": instructions}

                @staticmethod
                def Choice(instructions: str, criteria: dict[str, str]) -> dict[str, Any]:
                    return {"primitive": "Choice", "instructions": instructions, "criteria": criteria}

                @staticmethod
                def Score(instructions: str, criteria: list[str]) -> dict[str, Any]:
                    return {"primitive": "Score", "instructions": instructions, "criteria": criteria}

            Noul, Choice, Score = _Shim.Noul, _Shim.Choice, _Shim.Score
            if _jev_sdk_available():
                from typesafe_sdk import Choice, Noul, Score  # type: ignore[import-not-found]
        else:
            from typesafe_sdk import Choice, Noul, Score  # type: ignore[import-not-found]

        jev = self._get_jev_client()
        state = json.dumps(packet, indent=2)
        questions = {
            "on_track": Noul(instructions="Does this change directly serve an open item in the approved plan docket?"),
            "scope_creep": Noul(instructions="Does this change introduce unrequested abstractions or unrelated file edits?"),
            "drift_type": Choice(
                instructions="Classify the current engineering trajectory.",
                criteria={
                    "aligned": "Directly implements an open approved docket item.",
                    "tangential_refactor": "Modifies unrelated modules or behavior outside scope.",
                    "gold_plating": "Adds speculative abstractions or unneeded layers.",
                    "stuck_loop": "Repeats failing changes without addressing root cause.",
                    "law_violation": "Violates Parts 0-3 Law or disables verification.",
                },
            ),
            "risk_level": Score(
                instructions="Rate operational & blast-radius risk of this step.",
                criteria=["low", "medium", "high", "critical"],
            ),
        }
        resp = jev.system_one(state=state, questions=questions)
        answers = _extract_attr_or_key(resp, "answers", {})
        on_track = float(_extract_attr_or_key(answers["on_track"], "noul", 0.5))
        scope_creep = float(_extract_attr_or_key(answers["scope_creep"], "noul", 0.5))
        drift_ans = answers["drift_type"]
        drift_type = str(_extract_attr_or_key(drift_ans, "choice", "aligned"))
        drift_conf = float(_extract_attr_or_key(drift_ans, "confidence", 0.85))

        risk_ans = answers["risk_level"]
        risk_raw = _extract_attr_or_key(risk_ans, "level") or _extract_attr_or_key(risk_ans, "label")
        if risk_raw is None:
            score_val = float(_extract_attr_or_key(risk_ans, "score", 0.0))
            levels = ["low", "medium", "high", "critical"]
            idx = min(3, max(0, int(round(score_val * 3)) if score_val <= 1.0 else int(round(score_val))))
            risk_level = levels[idx]
        else:
            risk_level = str(risk_raw).lower()
            if risk_level not in ("low", "medium", "high", "critical"):
                risk_level = "medium"

        action = _compute_action(
            on_track,
            scope_creep,
            drift_type,
            risk_level,
            on_track_threshold,
            scope_creep_threshold,
        )
        return validate_schema(
            {
                "backend": "jev",
                "on_track": on_track,
                "scope_creep": scope_creep,
                "drift_type": drift_type,
                "risk_level": risk_level,
                "confidence": drift_conf,
                "action": action,
                "reason": (
                    f"Jev System-1: drift_type={drift_type} (on_track={on_track:.2f}, "
                    f"scope_creep={scope_creep:.2f}, risk={risk_level})."
                ),
            },
            "jury_decision",
        )

    def triage_trial(
        self,
        doc_id: str,
        submission_a: dict[str, Any],
        submission_b: dict[str, Any],
        fact_check: list[dict[str, Any]],
        law_text: str,
        confidence_threshold: float = 0.92,
        response_factory: Callable[..., Any] | None = None,
    ) -> dict[str, Any]:
        """Fast-path System-1 trial triage over blinded submissions and Bailiff evidence."""
        blinded_law = blind_payload(law_text)
        blinded_a = json.loads(blind_payload(json.dumps(submission_a)))
        blinded_b = json.loads(blind_payload(json.dumps(submission_b)))

        if self.backend == "host":
            raw = _heuristic_host_trial(blinded_a, blinded_b, fact_check, confidence_threshold)
            return validate_schema(raw, "trial_jury")

        if self.backend == "jev":
            return self._triage_trial_jev(
                doc_id=doc_id,
                submission_a=blinded_a,
                submission_b=blinded_b,
                fact_check=fact_check,
                law_text=blinded_law,
                confidence_threshold=confidence_threshold,
            )

        factory = response_factory or (default_mock_factory if self.client.provider == "mock" else None)
        sys_prompt, usr_prompt, schema_name = build_prompt(
            "jury_trial",
            mode="pipeline",
            doc_id=doc_id,
            law=blinded_law,
            submission_a=blinded_a,
            submission_b=blinded_b,
            fact_check=fact_check,
        )
        res = self.client.call(
            role="jury_trial",
            system_prompt=sys_prompt,
            user_prompt=usr_prompt,
            schema_name=schema_name,
            response_factory=factory,
        )
        res["backend"] = self.backend
        winner = str(res["winner"])
        conf = float(res["confidence"])
        law_comp = float(res["law_compliant"])
        res["escalate_to_judge"] = (
            winner == "hung_jury" or conf < confidence_threshold or law_comp < 0.80
        )
        return validate_schema(res, "trial_jury")

    def _triage_trial_jev(
        self,
        doc_id: str,
        submission_a: dict[str, Any],
        submission_b: dict[str, Any],
        fact_check: list[dict[str, Any]],
        law_text: str,
        confidence_threshold: float,
    ) -> dict[str, Any]:
        if _jev_sdk_available():
            from typesafe_sdk import Choice, Noul  # type: ignore[import-not-found]
        else:
            def Noul(instructions: str) -> dict[str, Any]:  # type: ignore[no-redef]
                return {"primitive": "Noul", "instructions": instructions}

            def Choice(instructions: str, criteria: dict[str, str]) -> dict[str, Any]:  # type: ignore[no-redef]
                return {"primitive": "Choice", "instructions": instructions, "criteria": criteria}

        jev = self._get_jev_client()
        state = blind_payload(
            json.dumps(
                {
                    "doc_id": doc_id,
                    "submission_a": submission_a,
                    "submission_b": submission_b,
                    "fact_check": fact_check,
                    "law": law_text[:3000],
                },
                indent=2,
            )
        )
        questions = {
            "winner": Choice(
                instructions="Which blinded submission is supported by VERIFIED Bailiff citations and active Law?",
                criteria={
                    "A": "Submission A is decisively backed by verified citations and active Law.",
                    "B": "Submission B is decisively backed by verified citations and active Law.",
                    "hung_jury": "Evidence is ambiguous or split; escalate to System-2 Judge.",
                },
            ),
            "law_compliant": Noul(instructions="Does the winning submission comply strictly with active Law?"),
        }
        resp = jev.system_one(state=state, questions=questions)
        answers = _extract_attr_or_key(resp, "answers", {})
        win_ans = answers["winner"]
        winner = str(_extract_attr_or_key(win_ans, "choice", "hung_jury"))
        if winner not in ("A", "B", "hung_jury"):
            winner = "hung_jury"
        conf = float(_extract_attr_or_key(win_ans, "confidence", 0.5))
        law_comp = float(_extract_attr_or_key(answers["law_compliant"], "noul", 0.5))
        escalate = winner == "hung_jury" or conf < confidence_threshold or law_comp < 0.80
        return validate_schema(
            {
                "backend": "jev",
                "winner": winner,
                "law_compliant": law_comp,
                "confidence": conf,
                "escalate_to_judge": escalate,
                "rationale": f"Jev System-1 triage: winner={winner}, confidence={conf:.2f}, law={law_comp:.2f}.",
            },
            "trial_jury",
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Courtroom System-1 Pluggable Jury CLI.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_det = sub.add_parser("detect", help="Detect active Jury backend for current environment.")
    p_det.add_argument("--backend", default="auto", choices=["auto", "mock", "host", "llm", "jev"])

    p_drift = sub.add_parser("drift", help="Evaluate drift for an action summary and changed files.")
    p_drift.add_argument("--backend", default="auto", choices=["auto", "mock", "host", "llm", "jev"])
    p_drift.add_argument("--action", required=True, help="Short summary of proposed/performed edit.")
    p_drift.add_argument("--files", nargs="*", default=[], help="Files touched.")
    p_drift.add_argument("--goal", default="Execute approved task", help="Task goal.")

    p_ft = sub.add_parser("fast-track", help="Check whether a small change qualifies for fast-track.")
    p_ft.add_argument("--files", nargs="*", default=[], help="Changed file paths.")
    p_ft.add_argument("--diff-lines", type=int, default=0, help="Total changed lines.")
    p_ft.add_argument("--forbidden", nargs="*", default=[], help="Forbidden file globs.")

    args = parser.parse_args(argv)
    if args.cmd == "detect":
        backend, cfg = detect_jury_backend(args.backend)
        print(json.dumps({"backend": backend, "config": cfg}, indent=2))
        return 0

    if args.cmd == "fast-track":
        res = classify_fast_track(args.files, args.diff_lines, args.forbidden)
        print(json.dumps(res, indent=2))
        return 0

    jury = JuryClient(backend=args.backend)
    res = jury.evaluate_drift(
        {
            "goal": args.goal,
            "action_summary": args.action,
            "changed_files": args.files,
        }
    )
    print(json.dumps(res, indent=2))
    return 0 if res["action"] in ("pass", "warn") else 2


if __name__ == "__main__":
    raise SystemExit(main())
