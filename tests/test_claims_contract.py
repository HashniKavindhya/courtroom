"""Marketing-claims contract gate ensuring docs, site, presets, and runtime behavior stay >95% aligned."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from courtroom.cli import init_workspace, main as cli_main
from courtroom.doc_check import run_doc_check
from courtroom.mcp_server import MCP_TOOLS
from courtroom.opus_client import DEFAULT_COURT_MODEL

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_docs_and_site_mcp_tools_match_runtime() -> None:
    actual_tools = {t["name"] for t in MCP_TOOLS}
    assert len(actual_tools) == 13

    for rel in ("docs/HOW_IT_WORKS.md", "site/index.html"):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        documented = set(re.findall(r"\bcourt_[a-z_]+\b", text))
        assert documented == actual_tools, f"Mismatch in {rel}: extra={documented - actual_tools}, missing={actual_tools - documented}"


def test_docs_and_site_cli_commands_are_registered() -> None:
    expected_cli_subcommands = {
        "init",
        "render-skill",
        "law",
        "plan",
        "docket",
        "contract",
        "jury",
        "bailiff",
        "blind-test",
        "review-diff",
        "install-hooks",
        "hook-check",
        "doctor",
        "replay-gate",
        "run-pipeline",
        "trial",
        "closing",
        "report",
        "losses",
        "show-title",
        "show-trial",
        "build-sample",
        "doc-check",
        "mcp",
    }
    cli_re = re.compile(
        r"(?:^|[`>$]\s*|uv\s+run\s+|uvx\s+--from\s+agent-courtroom\s+)courtroom[ \t]+([a-z][a-z-]+)\b",
        re.MULTILINE,
    )
    for rel in ("README.md", "docs/HOW_IT_WORKS.md", "site/index.html"):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        referenced = set(cli_re.findall(text))
        unknown = referenced - expected_cli_subcommands
        assert not unknown, f"Undocumented/unregistered CLI commands in {rel}: {unknown}"


def test_antigravity_paths_and_no_leaked_internal_references() -> None:
    forbidden_strings = (
        "~/.gemini/antigravity/skills",
        ".gemini/hooks/courtroom-guard.json",
        "woodmac-ai",
        "scrapers/boe",
    )
    files_to_scan = [
        REPO_ROOT / "README.md",
        REPO_ROOT / "docs" / "HOW_IT_WORKS.md",
        REPO_ROOT / "site" / "index.html",
        REPO_ROOT / "skills" / "courtroom" / "presets" / "boe-pipeline.json",
        REPO_ROOT / "skills" / "courtroom" / "presets" / "software-default.json",
        REPO_ROOT / "skills" / "courtroom" / "presets" / "arch-default.json",
        REPO_ROOT / "examples" / "sample_workspace" / "SKILL.md",
    ]
    for path in files_to_scan:
        content = path.read_text(encoding="utf-8")
        for bad in forbidden_strings:
            assert bad not in content, f"Stale/leaked reference '{bad}' found in {path}"

    assert DEFAULT_COURT_MODEL != "us.anthropic.claude-opus-5-5"
    pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert '"skills/courtroom" = "courtroom/_skills"' in pyproject


def test_all_presets_render_and_pass_doc_check(tmp_path: Path) -> None:
    for preset in ("software-default", "arch-default", "boe-pipeline"):
        ws = init_workspace(tmp_path / preset, preset=preset)
        res = run_doc_check(ws / "SKILL.md", law_dir=ws / "law", require_rendered=True)
        assert res["passed"] is True, f"Preset {preset} failed doc_check: {res}"


def test_readme_offline_sample_lifecycle_runs_at_zero_real_cost(tmp_path: Path, capsys) -> None:
    sample_dst = tmp_path / "sample_workspace"
    shutil.copytree(REPO_ROOT / "examples" / "sample_workspace", sample_dst)
    data_dir = sample_dst / ".courtroom_data"
    ledger = data_dir / "ledger.json"
    cache = data_dir / "cache"
    docket = data_dir / "docket.json"
    ours = data_dir / "ours-r1.json"
    round_dir = data_dir / "round-1"

    assert cli_main([
        "plan", "challenge",
        "--plan", str(sample_dst / "plans" / "PLAN-001.json"),
        "--law-dir", str(sample_dst / "law"),
        "--ledger", str(ledger),
        "--cache-dir", str(cache),
        "--provider", "mock",
    ]) == 0

    assert cli_main([
        "plan", "judge",
        "--plan", str(sample_dst / "plans" / "PLAN-001.json"),
        "--rebuttal", str(sample_dst / "plans" / "PLAN-001.rebuttal.json"),
        "--law-dir", str(sample_dst / "law"),
        "--docket", str(docket),
        "--ledger", str(ledger),
        "--cache-dir", str(cache),
        "--provider", "mock",
    ]) == 0

    assert cli_main([
        "run-pipeline",
        "--manifest", str(sample_dst / "manifest.json"),
        "--law-dir", str(sample_dst / "law"),
        "--out", str(ours),
    ]) == 0

    assert cli_main([
        "replay-gate",
        "--baseline", str(sample_dst / "baseline.json"),
        "--candidate", str(ours),
        "--expect", "DOC-001.status=GRANTED",
        "--plan", str(sample_dst / "plans" / "PLAN-001.json"),
        "--changed-files", "law/rulebook.json",
    ]) == 0

    assert cli_main([
        "trial",
        "--ours", str(ours),
        "--manifest", str(sample_dst / "manifest.json"),
        "--law-dir", str(sample_dst / "law"),
        "--out", str(round_dir),
        "--budget-usd", "5.0",
        "--ledger", str(ledger),
        "--cache-dir", str(cache),
        "--provider", "mock",
    ]) == 0

    assert cli_main(["report", "--round", str(round_dir)]) == 0
    assert cli_main(["show-trial", "--round", str(round_dir), "--id", "DOC-002"]) == 0
    assert cli_main([
        "closing",
        "--round", str(round_dir),
        "--brief", str(sample_dst / "BRIEF.json"),
        "--law-dir", str(sample_dst / "law"),
        "--tracker", str(sample_dst / "tracker.md"),
        "--budget-usd", "2.0",
        "--ledger", str(ledger),
        "--cache-dir", str(cache),
        "--provider", "mock",
    ]) == 0
    assert cli_main([
        "doc-check",
        "--skill", str(sample_dst / "SKILL.md"),
        "--law-dir", str(sample_dst / "law"),
        "--require-rendered",
    ]) == 0
    capsys.readouterr()

    ledger_entries = json.loads(ledger.read_text(encoding="utf-8"))
    assert len(ledger_entries) > 0
    assert all(e["cost_usd"] == 0.0 and e["simulated"] is True for e in ledger_entries)
    summary = json.loads((round_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["round_cost_usd"] == 0.0
    assert summary["party_a_losses"] == ["DOC-002"]
