"""Tier-1 Lightweight Brownfield Contract Governance (zero 4-file plan ceremony)."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from courtroom.docket import check_completion_gate, save_docket
from courtroom.jury import _SENSITIVE_PATH_TOKENS, analyze_diff_smells
from courtroom.paths import is_governance_file, normalize_glob_pattern, normalize_rel_path
from courtroom.replay_gate import check_blast_radius
from courtroom.review_diff import _load_git_diff, parse_unified_diff


def _assess_contract_tier(
    goal: str,
    allowed_files: list[str],
) -> tuple[str, list[str]]:
    advisories: list[str] = []
    combined = " ".join([goal, *allowed_files]).lower()
    matched_tokens = [tok for tok in _SENSITIVE_PATH_TOKENS if tok in combined]
    if matched_tokens:
        advisories.append(
            f"Sensitive scope ({', '.join(matched_tokens)}) detected — consider escalating to Tier-2 full Plan Hearing."
        )
        return "tier_2_full_court", advisories
    return "tier_1_contract", advisories


def create_contract(
    goal: str,
    allowed_files: list[str],
    forbidden_files: list[str] | None = None,
    criteria: list[str] | None = None,
    contract_path: str | Path = ".courtroom_data/contract.yaml",
    docket_path: str | Path | None = ".courtroom_data/docket.json",
    max_retries: int = 3,
    contract_id: str = "CONTRACT-001",
) -> dict[str, Any]:
    """Write a concise ~15-line gitignored YAML contract and initialize an active Task Docket."""
    norm_allowed = [normalize_glob_pattern(p) for p in allowed_files if p]
    norm_forbidden = [normalize_glob_pattern(p) for p in (forbidden_files or []) if p]
    crit_list = [str(c).strip() for c in (criteria or []) if str(c).strip()] or [goal]

    recommended_tier, advisories = _assess_contract_tier(goal, norm_allowed)
    contract_data = {
        "plan_id": contract_id,
        "tier": "tier_1_contract",
        "recommended_tier": recommended_tier,
        "goal": goal.strip(),
        "allowed_files": norm_allowed,
        "forbidden_files": norm_forbidden,
        "acceptance_criteria": crit_list,
    }

    c_path = Path(contract_path)
    c_path.parent.mkdir(parents=True, exist_ok=True)
    c_path.write_text(yaml.safe_dump(contract_data, sort_keys=False), encoding="utf-8")

    docket_created: str | None = None
    if docket_path is not None:
        items = [
            {
                "item_id": f"ITEM-{idx}",
                "title": crit[:120],
                "status": "pending",
                "summary": "",
                "evidence_ids": [],
                "retry_count": 0,
            }
            for idx, crit in enumerate(crit_list, start=1)
        ]
        docket_payload = {
            "plan_id": contract_id,
            "mode": "software",
            "goal": goal.strip(),
            "status": "active",
            "allowed_files": norm_allowed,
            "forbidden_files": norm_forbidden,
            "items": items,
            "max_retries": int(max_retries),
            "consecutive_failures": 0,
            "halt_reason": None,
            "completed_summaries": [],
            "recent_events": [
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "action": "contract_created",
                    "files": [],
                    "result": "pass",
                    "reason": f"Lightweight contract {contract_id} initialized ({recommended_tier}).",
                }
            ],
        }
        save_docket(docket_path, docket_payload)
        docket_created = str(docket_path)

    return {
        "contract_path": str(c_path),
        "docket_path": docket_created,
        "recommended_tier": recommended_tier,
        "advisories": advisories,
        "contract": contract_data,
    }


def load_contract(contract_path: str | Path = ".courtroom_data/contract.yaml") -> dict[str, Any]:
    """Load and validate a YAML contract file."""
    p = Path(contract_path)
    data = yaml.safe_load(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected YAML mapping in {p}")
    return data


def check_contract(
    contract_path: str | Path = ".courtroom_data/contract.yaml",
    repo_root: str | Path = ".",
    docket_path: str | Path | None = ".courtroom_data/docket.json",
    diff_text: str | None = None,
    staged: bool = False,
) -> dict[str, Any]:
    """Verify working tree changes and docket status against a lightweight contract ($0.00)."""
    contract = load_contract(contract_path)
    raw_diff = (
        diff_text
        if diff_text is not None
        else _load_git_diff(repo_root, staged=staged, include_untracked=True)
    )
    parsed = parse_unified_diff(raw_diff)
    allowed_patterns = list(contract.get("allowed_files", []))
    forbidden_patterns = list(contract.get("forbidden_files", []))
    explicit_gov = any(
        is_governance_file(p) for p in [*allowed_patterns, *forbidden_patterns]
    )
    changed_files: list[str] = []
    for raw_f in parsed["changed_files"]:
        norm = normalize_rel_path(raw_f, repo_root=repo_root)
        if not norm:
            continue
        if norm == ".courtroom_data" or norm.startswith(".courtroom_data/"):
            continue
        if not explicit_gov and is_governance_file(norm):
            continue
        changed_files.append(norm)

    pseudo_plan = {
        "blast_radius": {
            "allowed_files": allowed_patterns,
            "forbidden_files": forbidden_patterns,
        }
    }
    violations = check_blast_radius(pseudo_plan, changed_files, repo_root=repo_root)
    allowed_set = set(changed_files) | {"<diff>"}
    smells = [s for s in analyze_diff_smells(raw_diff, changed_files) if s["file"] in allowed_set]
    critical_or_high = [s for s in smells if s["severity"] in ("critical", "high")]

    completion: dict[str, Any] | None = None
    if docket_path is not None and Path(docket_path).is_file():
        completion = check_completion_gate(docket_path)

    passed = (not violations) and (not any(s["severity"] == "critical" for s in smells))
    return {
        "passed": passed,
        "plan_id": contract.get("plan_id", "CONTRACT-001"),
        "recommended_tier": contract.get("recommended_tier", "tier_1_contract"),
        "changed_files": changed_files,
        "blast_radius_violations": violations,
        "smells": smells,
        "high_or_critical_smells": critical_or_high,
        "docket_completion": completion,
        "cost_usd": 0.0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tier-1 Lightweight Brownfield Contract CLI.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_cr = sub.add_parser("create", help="Create .courtroom_data/contract.yaml and active docket.json.")
    p_cr.add_argument("--goal", required=True)
    p_cr.add_argument("--allowed", nargs="+", required=True, help="Allowed file globs.")
    p_cr.add_argument("--forbidden", nargs="*", default=[], help="Forbidden file globs.")
    p_cr.add_argument("--criteria", nargs="*", default=[], help="Acceptance criteria items.")
    p_cr.add_argument("--out", default=".courtroom_data/contract.yaml")
    p_cr.add_argument("--docket", default=".courtroom_data/docket.json")
    p_cr.add_argument("--max-retries", type=int, default=3)

    p_chk = sub.add_parser("check", help="Check diff & docket against lightweight contract ($0.00).")
    p_chk.add_argument("--contract", default=".courtroom_data/contract.yaml")
    p_chk.add_argument("--repo-root", default=".")
    p_chk.add_argument("--docket", default=".courtroom_data/docket.json")
    p_chk.add_argument("--staged", action="store_true")

    p_show = sub.add_parser("show", help="Print current contract JSON.")
    p_show.add_argument("--contract", default=".courtroom_data/contract.yaml")

    args = parser.parse_args(argv)
    if args.cmd == "create":
        res = create_contract(
            goal=args.goal,
            allowed_files=args.allowed,
            forbidden_files=args.forbidden,
            criteria=args.criteria,
            contract_path=args.out,
            docket_path=args.docket,
            max_retries=args.max_retries,
        )
        print(json.dumps(res, indent=2))
        return 0
    if args.cmd == "check":
        res = check_contract(
            contract_path=args.contract,
            repo_root=args.repo_root,
            docket_path=args.docket,
            staged=args.staged,
        )
        print(json.dumps(res, indent=2))
        return 0 if res["passed"] else 2

    print(json.dumps(load_contract(args.contract), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
