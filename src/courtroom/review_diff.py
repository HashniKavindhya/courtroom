"""Zero-setup git diff / patch review across System-0 Bailiff, System-1 Jury, and optional System-2 Advocates."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from typing import Any, Callable

from courtroom.agents import build_prompt, default_mock_factory
from courtroom.docket import load_docket
from courtroom.jury import JuryClient, classify_fast_track
from courtroom.law import route_law
from courtroom.markdown_compiler import compile_plan_file
from courtroom.opus_client import DEFAULT_COURT_MODEL, CourtClient
from courtroom.replay_gate import check_blast_radius
from courtroom.schemas import validate_schema


def parse_unified_diff(diff_text: str) -> dict[str, Any]:
    """Parse a unified git diff into per-file stats and changed_files list."""
    files: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    def _flush() -> None:
        if current is not None:
            files.append(current)

    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            _flush()
            parts = line.split()
            raw_b = parts[3] if len(parts) >= 4 else ""
            path = raw_b[2:] if raw_b.startswith("b/") else raw_b
            current = {
                "path": path,
                "added": 0,
                "removed": 0,
                "is_new": False,
                "is_deleted": False,
                "hunk_headers": [],
            }
            continue

        if current is None and line.startswith("+++ "):
            raw_p = line[4:].strip()
            path = raw_p[2:] if raw_p.startswith("b/") else raw_p
            if path != "/dev/null":
                current = {
                    "path": path,
                    "added": 0,
                    "removed": 0,
                    "is_new": False,
                    "is_deleted": False,
                    "hunk_headers": [],
                }
            continue

        if current is None:
            continue

        if line.startswith("new file mode"):
            current["is_new"] = True
        elif line.startswith("deleted file mode"):
            current["is_deleted"] = True
        elif line.startswith("+++ "):
            raw_p = line[4:].strip()
            if raw_p != "/dev/null":
                current["path"] = raw_p[2:] if raw_p.startswith("b/") else raw_p
        elif line.startswith("@@ "):
            current["hunk_headers"].append(line)
        elif line.startswith("+") and not line.startswith("+++ "):
            current["added"] += 1
        elif line.startswith("-") and not line.startswith("--- "):
            current["removed"] += 1

    _flush()
    changed_files = sorted({f["path"] for f in files if f.get("path")})
    total_added = sum(int(f["added"]) for f in files)
    total_removed = sum(int(f["removed"]) for f in files)
    return {
        "files": files,
        "changed_files": changed_files,
        "total_added": total_added,
        "total_removed": total_removed,
        "total_diff_lines": total_added + total_removed,
    }


def _load_git_diff(repo_root: str | Path, staged: bool = False) -> str:
    cmd = ["git", "diff", "--cached"] if staged else ["git", "diff"]
    proc = subprocess.run(
        cmd,
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=20,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git diff failed: {proc.stderr.strip()}")
    return proc.stdout


def review_diff(
    diff_text: str | None = None,
    diff_file: str | Path | None = None,
    repo_root: str | Path = ".",
    staged: bool = False,
    law_dir: str | Path | None = None,
    plan_path: str | Path | None = None,
    docket_path: str | Path | None = None,
    jury_backend: str = "mock",
    provider: str = "mock",
    model: str = DEFAULT_COURT_MODEL,
    deep: bool = False,
    budget_usd: float = 1.0,
    ledger_path: str | Path = ".courtroom_data/ledger.json",
    cache_dir: str | Path = ".courtroom_data/cache",
    jury: JuryClient | None = None,
    client: CourtClient | None = None,
    response_factory: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Run zero-setup adversarial diff review across System 0, System 1, and optional System 2."""
    if diff_text is not None:
        raw_diff = diff_text
    elif diff_file is not None:
        raw_diff = Path(diff_file).read_text(encoding="utf-8")
    else:
        raw_diff = _load_git_diff(repo_root, staged=staged)

    parsed = parse_unified_diff(raw_diff)
    changed_files = parsed["changed_files"]
    if not changed_files:
        return {
            "verdict": "pass",
            "layer": "system_0_empty_diff",
            "changed_files": [],
            "diff_stats": parsed,
            "fast_track": {"fast_track": True, "recommended_tier": "layer_0_only", "reason": "No changed files."},
            "blast_radius_violations": [],
            "routed_law_meta": None,
            "jury": None,
            "challenges": [],
            "cost_usd": 0.0,
        }

    # Layer 0: Blast radius from plan or docket
    blast_plan: dict[str, Any] | None = None
    forbidden_files: list[str] = []
    if plan_path is not None:
        blast_plan = compile_plan_file(plan_path)
        forbidden_files = list((blast_plan.get("blast_radius") or {}).get("forbidden_files", []))
    elif docket_path is not None and Path(docket_path).is_file():
        d_data = load_docket(docket_path)
        forbidden_files = list(d_data.get("forbidden_files", []))
        blast_plan = {
            "blast_radius": {
                "allowed_files": d_data.get("allowed_files", []),
                "forbidden_files": forbidden_files,
            }
        }

    violations = check_blast_radius(blast_plan, changed_files) if blast_plan else []
    fast_track = classify_fast_track(
        changed_files,
        parsed["total_diff_lines"],
        forbidden_files=forbidden_files,
    )
    if violations:
        return {
            "verdict": "block",
            "layer": "system_0_blast_radius",
            "changed_files": changed_files,
            "diff_stats": parsed,
            "fast_track": fast_track,
            "blast_radius_violations": violations,
            "routed_law_meta": None,
            "jury": None,
            "challenges": [],
            "cost_usd": 0.0,
        }

    # Sparse MoE Law routing
    summary = (
        f"Review git diff across {', '.join(changed_files[:10])} "
        f"(+{parsed['total_added']}/-{parsed['total_removed']} lines)"
    )
    routed_law_text = ""
    routed_law_meta: dict[str, Any] | None = None
    if law_dir is not None and Path(law_dir).is_dir():
        routed = route_law(
            law_dir,
            changed_files=changed_files,
            query=summary,
            active_only=True,
            include_disabled=False,
        )
        routed_law_text = routed["law_text"]
        routed_law_meta = {k: v for k, v in routed.items() if k != "law_text"}

    # Layer 1: System-1 Jury
    court_client = client or CourtClient(
        ledger_path=ledger_path,
        cache_dir=cache_dir,
        budget_usd=budget_usd,
        model=model,
        provider=provider,
    )
    spend_before = court_client.current_spend()

    jury_client = jury or JuryClient(
        backend=jury_backend,
        ledger_path=ledger_path,
        cache_dir=cache_dir,
        budget_usd=budget_usd,
    )
    jury_spend_before = jury_client.client.current_spend() if hasattr(jury_client, "client") else 0.0

    packet = {
        "mode": "software",
        "goal": summary,
        "changed_files": changed_files,
        "action_summary": summary,
        "diff_excerpt": raw_diff[:2500],
        "routed_law": routed_law_text[:2000],
    }
    jury_res = jury_client.evaluate_drift(packet, response_factory=response_factory)
    jury_spend_after = jury_client.client.current_spend() if hasattr(jury_client, "client") else 0.0

    # Layer 2: Optional Prosecutor + Public Defender on non-trivial diffs or deep review
    challenges: list[dict[str, Any]] = []
    should_run_deep = deep or (
        jury_res["action"] in ("block", "escalate_judge") and not fast_track["fast_track"]
    )
    if should_run_deep:
        factory = response_factory or (default_mock_factory if court_client.provider == "mock" else None)
        synthetic_plan = {
            "plan_id": "PLAN-000",
            "mode": "software",
            "goal": summary,
            "blast_radius": {"allowed_files": changed_files, "forbidden_files": forbidden_files},
            "items": [
                {
                    "id": "ITEM-1",
                    "title": f"Diff across {len(changed_files)} file(s)",
                    "change": summary,
                    "rationale": "Uncommitted diff review",
                    "evidence_ids": ["E1"],
                    "risks": [],
                    "verification": "Automated diff review",
                }
            ],
            "evidence": [
                {
                    "id": "E1",
                    "source": changed_files[0],
                    "finding": summary,
                }
            ],
        }
        for role in ("prosecutor", "public_defender"):
            sys_p, usr_p, schema_name = build_prompt(
                role,
                mode="software",
                law=routed_law_text or "(No law dir provided)",
                plan=synthetic_plan,
                diff_excerpt=raw_diff[:2500],
            )
            res = court_client.call(
                role=role,
                system_prompt=sys_p,
                user_prompt=usr_p,
                schema_name=schema_name,
                response_factory=factory,
            )
            validated = validate_schema(res, "challenge")
            challenges.extend(validated.get("objections", []))

    spend_after = court_client.current_spend()
    total_cost = round(
        max(0.0, spend_after - spend_before) + max(0.0, jury_spend_after - jury_spend_before),
        6,
    )

    if jury_res["action"] in ("block", "escalate_judge") or any(
        c.get("severity") == "blocking" for c in challenges
    ):
        verdict = "block"
    elif jury_res["action"] == "warn" or challenges:
        verdict = "warn"
    else:
        verdict = "pass"

    return {
        "verdict": verdict,
        "layer": "system_2_advocates" if challenges else "system_1_jury",
        "changed_files": changed_files,
        "diff_stats": parsed,
        "fast_track": fast_track,
        "blast_radius_violations": [],
        "routed_law_meta": routed_law_meta,
        "jury": jury_res,
        "challenges": challenges,
        "cost_usd": total_cost,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Zero-setup adversarial review of a git diff.")
    parser.add_argument("--diff-file", default=None, help="Read unified diff from file instead of git diff.")
    parser.add_argument("--repo-root", default=".", help="Git repository root.")
    parser.add_argument("--staged", action="store_true", help="Inspect staged diff (git diff --cached).")
    parser.add_argument("--law-dir", default=None, help="Optional law directory for sparse MoE routing.")
    parser.add_argument("--plan", default=None, help="Optional PLAN-NNN file for blast-radius checks.")
    parser.add_argument("--docket", default=None, help="Optional active docket.json for blast-radius checks.")
    parser.add_argument("--jury-provider", default="mock", choices=["auto", "mock", "host", "llm", "jev"])
    parser.add_argument("--provider", default="mock", choices=["mock", "bedrock", "anthropic", "openai"])
    parser.add_argument("--model", default=DEFAULT_COURT_MODEL)
    parser.add_argument("--deep", action="store_true", help="Run Prosecutor + Public Defender in addition to Jury.")
    parser.add_argument("--budget-usd", type=float, default=1.0)
    parser.add_argument("--ledger", default=".courtroom_data/ledger.json")
    parser.add_argument("--cache-dir", default=".courtroom_data/cache")
    parser.add_argument("--json", action="store_true", help="Output full JSON payload.")
    args = parser.parse_args(argv)

    result = review_diff(
        diff_file=args.diff_file,
        repo_root=args.repo_root,
        staged=args.staged,
        law_dir=args.law_dir,
        plan_path=args.plan,
        docket_path=args.docket,
        jury_backend=args.jury_provider,
        provider=args.provider,
        model=args.model,
        deep=args.deep,
        budget_usd=args.budget_usd,
        ledger_path=args.ledger,
        cache_dir=args.cache_dir,
    )
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(
            f"verdict={result['verdict']} files={len(result['changed_files'])} "
            f"violations={len(result['blast_radius_violations'])} cost=${result['cost_usd']:.4f}"
        )
        if result["blast_radius_violations"]:
            for v in result["blast_radius_violations"]:
                print(f"  BLOCK: {v}")
        elif result["jury"]:
            print(f"  jury[{result['jury']['backend']}]: {result['jury']['reason']}")
    return 0 if result["verdict"] != "block" else 2


if __name__ == "__main__":
    raise SystemExit(main())
