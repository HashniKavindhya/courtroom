"""End-to-end tests for v0.2.0 CLI subcommands, wrappers, MCP tools, and full governed workflow."""

from __future__ import annotations

import json
from pathlib import Path

from courtroom.cli import init_workspace, main as cli_main
from courtroom.docket import load_docket, record_step_progress
from courtroom.hooks import run_hook_check
from courtroom.mcp_server import handle_request
from courtroom.plan_court import challenge, judge
from courtroom.opus_client import CourtClient


def test_cli_subcommands_and_tool_wrappers(tmp_path: Path, capsys) -> None:
    plan_file = tmp_path / "PLAN-100.json"
    plan_file.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-100",
                "mode": "software",
                "goal": "Add rate limiter",
                "blast_radius": {"allowed_files": ["src/rate.py"], "forbidden_files": ["src/billing/**"]},
                "items": [
                    {
                        "id": "ITEM-1",
                        "title": "Add limiter",
                        "change": "Redis limiter",
                        "rationale": "Scale",
                        "evidence_ids": ["E1"],
                        "verification": "pytest",
                    }
                ],
                "evidence": [{"id": "E1", "source": "src/rate.py", "finding": "module exists"}],
            }
        ),
        encoding="utf-8",
    )
    docket_file = tmp_path / "docket.json"

    assert cli_main(["docket", "create", "--plan", str(plan_file), "--out", str(docket_file)]) == 0
    assert cli_main(["docket", "checkpoint", "--docket", str(docket_file), "--files", "src/rate.py", "--jury-provider", "mock"]) == 0
    assert cli_main(["jury", "detect", "--backend", "mock"]) == 0
    assert cli_main(["install-hooks", "--dir", str(tmp_path), "--agent", "cursor"]) == 0

    diff_file = tmp_path / "patch.diff"
    diff_file.write_text(
        "diff --git a/src/rate.py b/src/rate.py\n--- a/src/rate.py\n+++ b/src/rate.py\n@@ -1 +1 @@\n-pass\n+LIMIT = 10\n",
        encoding="utf-8",
    )
    assert cli_main(["review-diff", "--diff-file", str(diff_file), "--plan", str(plan_file), "--jury-provider", "mock"]) == 0
    capsys.readouterr()

    # Standalone wrapper imports work
    repo_root = Path(__file__).resolve().parents[1]
    for wrapper in ("docket.py", "jury.py", "review_diff.py", "hooks.py"):
        assert (repo_root / "tools" / "courtroom" / wrapper).is_file()


def test_mcp_v02_tools_list_and_dispatch(tmp_path: Path) -> None:
    init_resp = handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert init_resp is not None
    assert init_resp["result"]["serverInfo"]["version"] == "0.3.0"

    list_resp = handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert list_resp is not None
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}
    assert {
        "court_verify_evidence",
        "court_assemble_law",
        "court_challenge",
        "court_judge",
        "court_replay_gate",
        "court_trial_round",
        "court_closing",
        "court_route_law",
        "court_docket_checkpoint",
        "court_jury_evaluate",
        "court_review_diff",
    } <= tool_names

    ws = init_workspace(tmp_path / "ws", preset="software-default")
    route_resp = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "court_route_law",
                "arguments": {
                    "law_dir": str(ws / "law"),
                    "changed_files": ["src/api.py"],
                    "query": "deterministic verification",
                },
            },
        }
    )
    assert route_resp is not None and route_resp["result"]["isError"] is False
    route_payload = json.loads(route_resp["result"]["content"][0]["text"])
    assert "PART 0" in route_payload["law_text"]

    jury_resp = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "court_jury_evaluate",
                "arguments": {
                    "backend": "host",
                    "packet": {
                        "goal": "Fix API bug",
                        "action_summary": "Add input check",
                        "changed_files": ["src/api.py"],
                    },
                },
            },
        }
    )
    assert jury_resp is not None and jury_resp["result"]["isError"] is False
    jury_payload = json.loads(jury_resp["result"]["content"][0]["text"])
    assert jury_payload["backend"] == "host"
    assert jury_payload["action"] == "pass"

    diff_resp = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "court_review_diff",
                "arguments": {
                    "diff_text": "diff --git a/src/api.py b/src/api.py\n--- a/src/api.py\n+++ b/src/api.py\n@@ -1 +1 @@\n-pass\n+x = 1\n",
                    "jury_backend": "mock",
                },
            },
        }
    )
    assert diff_resp is not None and diff_resp["result"]["isError"] is False
    diff_payload = json.loads(diff_resp["result"]["content"][0]["text"])
    assert diff_payload["verdict"] == "pass"


def test_full_governed_coding_lifecycle_end_to_end(tmp_path: Path) -> None:
    ws = init_workspace(tmp_path / "app", preset="software-default")
    src = ws / "src" / "checkout.ts"
    src.parent.mkdir(parents=True)
    src.write_text("export function submitCheckout(savedCardId?: string) { return savedCardId; }\n", encoding="utf-8")

    plan_path = ws / "plans" / "PLAN-001.json"
    plan_path.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-001",
                "mode": "software",
                "goal": "Support promo codes while preserving savedCardId.",
                "blast_radius": {
                    "allowed_files": ["src/checkout.ts", "tests/checkout.test.ts"],
                    "forbidden_files": ["src/billing/**"],
                },
                "items": [
                    {
                        "id": "ITEM-1",
                        "title": "Keep savedCardId",
                        "change": "Forward savedCardId in submitCheckout.",
                        "rationale": "Prevent checkout regression.",
                        "evidence_ids": ["E1"],
                        "verification": "Verify TS symbol and diff review.",
                    }
                ],
                "evidence": [
                    {
                        "id": "E1",
                        "source": "src/checkout.ts",
                        "finding": "submitCheckout function exists",
                        "ast_ref": "src/checkout.ts:submitCheckout",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    client = CourtClient(ws / ".courtroom_data" / "ledger.json", ws / ".courtroom_data" / "cache", provider="mock")
    chal = challenge(plan_path, ws / "law", client=client, repo_root=ws)
    reb_path = ws / "plans" / "PLAN-001.rebuttal.json"
    reb_path.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-001",
                "responses": [
                    {
                        "objection_id": o["id"],
                        "item_id": o["item_id"],
                        "stance": "defend",
                        "argument": "TS symbol E1 verified by Bailiff.",
                        "evidence_ids": ["E1"],
                    }
                    for o in chal["objections"]
                ],
            }
        ),
        encoding="utf-8",
    )
    docket_path = ws / ".courtroom_data" / "docket.json"
    verdict = judge(
        plan_path,
        reb_path,
        ws / "plans" / "PLAN-001.challenge.json",
        ws / "law",
        client=client,
        repo_root=ws,
        docket_path=docket_path,
    )
    assert verdict["overall"] == "approved"
    assert load_docket(docket_path)["status"] == "active"

    # Attempt out-of-scope edit -> blocked by hook (exit 2)
    c_bad, _ = run_hook_check("pre-edit", docket_path, file_path="src/billing/charge.ts")
    assert c_bad == 2

    # Allowed edit passes pre-edit hook (exit 0)
    c_ok, _ = run_hook_check("pre-edit", docket_path, file_path="src/checkout.ts")
    assert c_ok == 0

    # Stop hook refuses early completion -> exit 2
    c_early, _ = run_hook_check("stop", docket_path)
    assert c_early == 2

    # Mark item done -> stop hook passes (exit 0), MCP completion gate passes
    record_step_progress(docket_path, "ITEM-1", "verified", summary="savedCardId forwarded.")
    c_done, _ = run_hook_check("stop", docket_path)
    assert c_done == 0

    mcp_comp = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 99,
            "method": "tools/call",
            "params": {
                "name": "court_docket_checkpoint",
                "arguments": {"docket_path": str(docket_path), "check_completion": True},
            },
        }
    )
    assert mcp_comp is not None
    assert json.loads(mcp_comp["result"]["content"][0]["text"])["passed"] is True
