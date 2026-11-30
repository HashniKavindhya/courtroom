"""Zero-setup git diff / patch review across System-0 Bailiff, System-1 Jury, and optional System-2 Advocates."""

from __future__ import annotations

import argparse
import ast
import json
import subprocess
from pathlib import Path
from typing import Any, Callable

from courtroom.agents import build_prompt, default_mock_factory
from courtroom.docket import load_docket
from courtroom.jury import (
    _SENSITIVE_PATH_TOKENS,
    JuryClient,
    analyze_diff_smells,
    classify_fast_track,
)
from courtroom.law import route_law
from courtroom.markdown_compiler import compile_plan_file
from courtroom.opus_client import (
    CourtClient,
    HostDelegationRequired,
    resolve_provider_and_model,
)
from courtroom.paths import is_governance_file, normalize_rel_path
from courtroom.replay_gate import check_blast_radius
from courtroom.schemas import validate_schema

_IGNORED_UNTRACKED_DIRS = (
    ".git/",
    "node_modules/",
    ".venv/",
    "venv/",
    "__pycache__/",
    "dist/",
    "build/",
    ".pytest_cache/",
    ".courtroom_data/",
)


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
    changed_files = sorted({normalize_rel_path(f["path"]) for f in files if f.get("path")})
    for f in files:
        f["path"] = normalize_rel_path(f["path"])
    total_added = sum(int(f["added"]) for f in files)
    total_removed = sum(int(f["removed"]) for f in files)
    return {
        "files": files,
        "changed_files": changed_files,
        "total_added": total_added,
        "total_removed": total_removed,
        "total_diff_lines": total_added + total_removed,
    }


def _synthesize_untracked_diffs(repo_root: str | Path) -> str:
    status_proc = subprocess.run(
        ["git", "status", "--porcelain", "-uall"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=20,
    )
    if status_proc.returncode != 0:
        return ""

    root = Path(repo_root)
    chunks: list[str] = []
    for raw_line in status_proc.stdout.splitlines():
        if not raw_line.startswith("?? "):
            continue
        rel = raw_line[3:].strip().strip('"')
        norm = normalize_rel_path(rel)
        if not norm or any(norm == d.rstrip("/") or norm.startswith(d) for d in _IGNORED_UNTRACKED_DIRS):
            continue
        fpath = root / norm
        if not fpath.is_file() or fpath.stat().st_size > 262_144:
            continue
        raw_bytes = fpath.read_bytes()
        if b"\x00" in raw_bytes[:4096]:
            continue
        text = raw_bytes.decode("utf-8", errors="replace")
        lines = text.splitlines()
        hunk_hdr = f"@@ -0,0 +1,{len(lines)} @@" if lines else "@@ -0,0 +0,0 @@"
        body = "\n".join(f"+{ln}" for ln in lines)
        chunk = (
            f"diff --git a/{norm} b/{norm}\n"
            f"new file mode 100644\n"
            f"--- /dev/null\n"
            f"+++ b/{norm}\n"
            f"{hunk_hdr}\n"
            f"{body}\n"
        )
        chunks.append(chunk)
    return "".join(chunks)


def _load_git_diff(repo_root: str | Path, staged: bool = False, include_untracked: bool = True) -> str:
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
    diff_out = proc.stdout
    if not staged and include_untracked:
        extra = _synthesize_untracked_diffs(repo_root)
        if extra:
            diff_out = (diff_out.rstrip("\n") + "\n" + extra) if diff_out.strip() else extra
    return diff_out


def build_structured_diff_context(
    raw_diff: str,
    parsed: dict[str, Any],
    smells: list[dict[str, Any]],
    max_chars: int = 4000,
) -> str:
    """Build a bounded diff summary prioritizing files with smells or sensitive paths."""
    header_lines = ["# Diff File Summary"]
    for f in parsed.get("files", []):
        header_lines.append(f"- {f['path']} (+{f['added']}/-{f['removed']})")
    if smells:
        header_lines.append("\n# System-0 Smells")
        for s in smells[:10]:
            header_lines.append(f"- [{s['severity']}] {s['rule']}: {s['detail']}")
    header = "\n".join(header_lines) + "\n\n# Prioritized Hunks\n"
    if len(header) >= max_chars:
        return header[:max_chars]

    sections = [seg for seg in raw_diff.split("diff --git ") if seg.strip()]
    if not sections:
        return (header + raw_diff)[:max_chars]

    smell_files = {s["file"] for s in smells}

    def _priority(seg: str) -> tuple[int, str]:
        first_line = seg.splitlines()[0]
        parts = first_line.split()
        raw_b = parts[1] if len(parts) >= 2 else first_line
        path = normalize_rel_path(raw_b[2:] if raw_b.startswith("b/") else raw_b)
        is_smell = path in smell_files
        is_sens = any(tok in path.lower() for tok in _SENSITIVE_PATH_TOKENS)
        rank = 0 if is_smell else (1 if is_sens else 2)
        return (rank, path)

    ordered = sorted(sections, key=_priority)
    buf = header
    for seg in ordered:
        block = "diff --git " + seg
        remaining = max_chars - len(buf)
        if remaining <= 40:
            break
        if len(block) <= remaining:
            buf += block
        else:
            buf += block[: remaining - 24] + "\n...[diff truncated]\n"
            break
    return buf


def _check_python_syntax(parsed_files: list[dict[str, Any]], repo_root: str | Path) -> list[dict[str, str]]:
    root = Path(repo_root)
    errors: list[dict[str, str]] = []
    for entry in parsed_files:
        if entry.get("is_deleted"):
            continue
        rel = entry.get("path", "")
        if not rel.endswith(".py"):
            continue
        fpath = root / rel
        if not fpath.is_file():
            continue
        try:
            ast.parse(fpath.read_text(encoding="utf-8", errors="replace"), filename=str(fpath))
        except SyntaxError as exc:
            errors.append({"file": rel, "error": f"L{exc.lineno}: {exc.msg}"})
    return errors


def review_diff(
    diff_text: str | None = None,
    diff_file: str | Path | None = None,
    repo_root: str | Path = ".",
    staged: bool = False,
    law_dir: str | Path | None = None,
    plan_path: str | Path | None = None,
    docket_path: str | Path | None = None,
    jury_backend: str = "auto",
    provider: str = "auto",
    model: str | None = None,
    deep: bool = False,
    budget_usd: float = 1.0,
    ledger_path: str | Path = ".courtroom_data/ledger.json",
    cache_dir: str | Path = ".courtroom_data/cache",
    jury: JuryClient | None = None,
    client: CourtClient | None = None,
    response_factory: Callable[..., Any] | None = None,
    include_governance: bool = False,
    include_untracked: bool = True,
) -> dict[str, Any]:
    """Run zero-setup adversarial diff review across System 0, System 1, and optional System 2."""
    if diff_text is not None:
        raw_diff = diff_text
    elif diff_file is not None:
        raw_diff = Path(diff_file).read_text(encoding="utf-8")
    else:
        raw_diff = _load_git_diff(repo_root, staged=staged, include_untracked=include_untracked)

    parsed = parse_unified_diff(raw_diff)

    # Load plan / docket context first so we know if governance files are explicitly part of plan
    blast_plan: dict[str, Any] | None = None
    forbidden_files: list[str] = []
    plan_goal: str | None = None
    explicit_gov_allowed = False
    if plan_path is not None:
        blast_plan = compile_plan_file(plan_path)
        forbidden_files = list((blast_plan.get("blast_radius") or {}).get("forbidden_files", []))
        plan_goal = str(blast_plan.get("goal", "") or "") or None
        allowed_list = (blast_plan.get("blast_radius") or {}).get("allowed_files", [])
        explicit_gov_allowed = any(is_governance_file(p) for p in allowed_list)
    elif docket_path is not None and Path(docket_path).is_file():
        d_data = load_docket(docket_path)
        forbidden_files = list(d_data.get("forbidden_files", []))
        plan_goal = str(d_data.get("goal", "") or "") or None
        allowed_list = d_data.get("allowed_files", [])
        explicit_gov_allowed = any(is_governance_file(p) for p in allowed_list)
        blast_plan = {
            "goal": d_data.get("goal", ""),
            "blast_radius": {
                "allowed_files": allowed_list,
                "forbidden_files": forbidden_files,
            },
        }

    # Filter out .courtroom_data/** always, and governance artifacts unless requested/planned
    filtered_files: list[dict[str, Any]] = []
    for f_entry in parsed["files"]:
        fpath = f_entry["path"]
        if fpath == ".courtroom_data" or fpath.startswith(".courtroom_data/"):
            continue
        if not include_governance and not explicit_gov_allowed and is_governance_file(fpath):
            continue
        filtered_files.append(f_entry)

    parsed = {
        "files": filtered_files,
        "changed_files": sorted({f["path"] for f in filtered_files if f.get("path")}),
        "total_added": sum(int(f["added"]) for f in filtered_files),
        "total_removed": sum(int(f["removed"]) for f in filtered_files),
        "total_diff_lines": sum(int(f["added"]) + int(f["removed"]) for f in filtered_files),
    }
    changed_files = parsed["changed_files"]
    if not changed_files:
        return {
            "verdict": "pass",
            "layer": "system_0_empty_diff",
            "changed_files": [],
            "diff_stats": parsed,
            "fast_track": {"fast_track": True, "recommended_tier": "layer_0_only", "reason": "No changed files."},
            "blast_radius_violations": [],
            "smells": [],
            "syntax_errors": [],
            "routed_law_meta": None,
            "jury": None,
            "challenges": [],
            "awaiting_host_review": False,
            "host_deep_review_prompts": [],
            "cost_usd": 0.0,
        }

    # Layer 0: Blast radius, diff smells, Python syntax check, and fast-track triage
    violations = check_blast_radius(blast_plan, changed_files, repo_root=repo_root) if blast_plan else []
    allowed_set = set(changed_files) | {"<diff>"}
    smells = [s for s in analyze_diff_smells(raw_diff, changed_files) if s["file"] in allowed_set]
    syntax_errors = _check_python_syntax(filtered_files, repo_root=repo_root)
    fast_track = classify_fast_track(
        changed_files,
        parsed["total_diff_lines"],
        forbidden_files=forbidden_files,
        repo_root=repo_root,
    )
    if violations:
        return {
            "verdict": "block",
            "layer": "system_0_blast_radius",
            "changed_files": changed_files,
            "diff_stats": parsed,
            "fast_track": fast_track,
            "blast_radius_violations": violations,
            "smells": smells,
            "syntax_errors": syntax_errors,
            "routed_law_meta": None,
            "jury": None,
            "challenges": [],
            "awaiting_host_review": False,
            "host_deep_review_prompts": [],
            "cost_usd": 0.0,
        }

    if syntax_errors:
        return {
            "verdict": "block",
            "layer": "system_0_syntax",
            "changed_files": changed_files,
            "diff_stats": parsed,
            "fast_track": fast_track,
            "blast_radius_violations": [],
            "smells": smells,
            "syntax_errors": syntax_errors,
            "routed_law_meta": None,
            "jury": None,
            "challenges": [],
            "awaiting_host_review": False,
            "host_deep_review_prompts": [],
            "cost_usd": 0.0,
        }

    critical_smells = [s for s in smells if s["severity"] == "critical"]
    if critical_smells:
        return {
            "verdict": "block",
            "layer": "system_0_smells",
            "changed_files": changed_files,
            "diff_stats": parsed,
            "fast_track": fast_track,
            "blast_radius_violations": [],
            "smells": smells,
            "syntax_errors": [],
            "routed_law_meta": None,
            "jury": None,
            "challenges": [],
            "awaiting_host_review": False,
            "host_deep_review_prompts": [],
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
            query=plan_goal or summary,
            active_only=True,
            include_disabled=False,
        )
        routed_law_text = routed["law_text"]
        routed_law_meta = {k: v for k, v in routed.items() if k != "law_text"}

    has_high_smells = any(s["severity"] == "high" for s in smells)
    if fast_track["fast_track"] and not deep and not has_high_smells:
        return {
            "verdict": "pass",
            "layer": "system_0_fast_track",
            "changed_files": changed_files,
            "diff_stats": parsed,
            "fast_track": fast_track,
            "blast_radius_violations": [],
            "smells": smells,
            "syntax_errors": [],
            "routed_law_meta": routed_law_meta,
            "jury": None,
            "challenges": [],
            "awaiting_host_review": False,
            "host_deep_review_prompts": [],
            "cost_usd": 0.0,
        }

    # Layer 1: System-1 Jury
    resolved_prov, resolved_mod = resolve_provider_and_model(
        requested_provider=provider,
        requested_model=model,
        role_tier="judge",
    )
    court_client = client or CourtClient(
        ledger_path=ledger_path,
        cache_dir=cache_dir,
        budget_usd=budget_usd,
        model=resolved_mod,
        provider=resolved_prov,
    )
    spend_before = court_client.current_spend()

    jury_client = jury or JuryClient(
        backend=jury_backend,
        ledger_path=ledger_path,
        cache_dir=cache_dir,
        budget_usd=budget_usd,
    )
    jury_spend_before = jury_client.client.current_spend() if hasattr(jury_client, "client") else 0.0

    structured_diff = build_structured_diff_context(raw_diff, parsed, smells, max_chars=4000)
    packet = {
        "mode": "software",
        "goal": plan_goal or summary,
        "changed_files": changed_files,
        "action_summary": summary,
        "diff_excerpt": structured_diff,
        "routed_law": routed_law_text[:2000],
    }
    jury_res = jury_client.evaluate_drift(packet, response_factory=response_factory)
    jury_spend_after = jury_client.client.current_spend() if hasattr(jury_client, "client") else 0.0

    # Layer 2: Optional Prosecutor + Public Defender on non-trivial diffs or deep review
    challenges: list[dict[str, Any]] = []
    host_deep_prompts: list[dict[str, Any]] = []
    awaiting_host = False
    should_run_deep = deep or (
        jury_res["action"] in ("block", "escalate_judge") and not fast_track["fast_track"]
    )
    if should_run_deep:
        factory = response_factory or (default_mock_factory if court_client.provider == "mock" else None)
        synthetic_plan = {
            "plan_id": "PLAN-000",
            "mode": "software",
            "goal": plan_goal or summary,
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
                diff_excerpt=structured_diff,
                smells=smells,
            )
            try:
                res = court_client.call(
                    role=role,
                    system_prompt=sys_p,
                    user_prompt=usr_p,
                    schema_name=schema_name,
                    response_factory=factory,
                )
                validated = validate_schema(res, "challenge")
                challenges.extend(validated.get("objections", []))
            except HostDelegationRequired as exc:
                awaiting_host = True
                host_deep_prompts.append(exc.packet)

    spend_after = court_client.current_spend()
    total_cost = round(
        max(0.0, spend_after - spend_before) + max(0.0, jury_spend_after - jury_spend_before),
        6,
    )

    if jury_res["action"] in ("block", "escalate_judge") or any(
        c.get("severity") == "blocking" for c in challenges
    ):
        verdict = "block"
    elif jury_res["action"] == "warn" or challenges or has_high_smells or awaiting_host:
        verdict = "warn"
    else:
        verdict = "pass"

    layer = (
        "system_2_awaiting_host"
        if awaiting_host
        else ("system_2_advocates" if challenges else "system_1_jury")
    )
    return {
        "verdict": verdict,
        "layer": layer,
        "changed_files": changed_files,
        "diff_stats": parsed,
        "fast_track": fast_track,
        "blast_radius_violations": [],
        "smells": smells,
        "syntax_errors": [],
        "routed_law_meta": routed_law_meta,
        "jury": jury_res,
        "challenges": challenges,
        "awaiting_host_review": awaiting_host,
        "host_deep_review_prompts": host_deep_prompts,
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
    parser.add_argument("--jury-provider", default="auto", choices=["auto", "mock", "host", "llm", "jev"])
    parser.add_argument(
        "--provider",
        default="auto",
        choices=["auto", "mock", "host", "bedrock", "anthropic", "openai", "openai_compat"],
    )
    parser.add_argument("--model", default=None)
    parser.add_argument("--deep", action="store_true", help="Run Prosecutor + Public Defender in addition to Jury.")
    parser.add_argument("--include-governance", action="store_true", help="Include governance files (plans/, SKILL.md) in diff checks.")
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
        include_governance=args.include_governance,
    )
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(
            f"verdict={result['verdict']} layer={result['layer']} files={len(result['changed_files'])} "
            f"violations={len(result['blast_radius_violations'])} smells={len(result.get('smells', []))} cost=${result['cost_usd']:.4f}"
        )
        for v in result["blast_radius_violations"]:
            print(f"  BLOCK: {v}")
        for se in result.get("syntax_errors", []):
            print(f"  SYNTAX: {se['file']} ({se['error']})")
        for sm in result.get("smells", []):
            print(f"  SMELL [{sm['severity']}]: {sm['detail']}")
        if result["jury"]:
            print(f"  jury[{result['jury']['backend']}]: {result['jury']['reason']}")
        if result.get("awaiting_host_review"):
            print(
                f"  host_review: {len(result['host_deep_review_prompts'])} prompt packet(s) ready "
                "(re-run with --json to inspect)."
            )
    return 0 if result["verdict"] != "block" else 2


if __name__ == "__main__":
    raise SystemExit(main())
