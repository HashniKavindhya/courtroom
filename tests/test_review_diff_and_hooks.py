"""Tests for zero-setup review_diff and automatic Claude/Cursor/Antigravity lifecycle hooks."""

from __future__ import annotations

import json
from pathlib import Path

from courtroom.docket import create_docket_from_plan, record_step_progress
from courtroom.hooks import install_hooks, run_hook_check
from courtroom.law import bump_rulebook_version, record_owner_decision
from courtroom.review_diff import parse_unified_diff, review_diff


_SAMPLE_DIFF = """diff --git a/src/checkout.py b/src/checkout.py
index 1111111..2222222 100644
--- a/src/checkout.py
+++ b/src/checkout.py
@@ -1,2 +1,4 @@
 def apply_promo(code):
+    if not code:
+        return None
     return code.upper()
diff --git a/src/billing/webhooks.py b/src/billing/webhooks.py
new file mode 100644
--- /dev/null
+++ b/src/billing/webhooks.py
@@ -0,0 +1,2 @@
+def handle_event():
+    return True
"""


def test_parse_unified_diff_and_review_diff_gates(tmp_path: Path) -> None:
    parsed = parse_unified_diff(_SAMPLE_DIFF)
    assert parsed["changed_files"] == ["src/billing/webhooks.py", "src/checkout.py"]
    assert parsed["total_added"] == 4
    assert parsed["total_removed"] == 0
    assert parsed["files"][1]["is_new"] is True

    # Empty diff passes at $0.00
    empty = review_diff(diff_text="")
    assert empty["verdict"] == "pass"
    assert empty["cost_usd"] == 0.0

    # Blast-radius violation blocks immediately at $0.00
    plan_file = tmp_path / "PLAN-001.json"
    plan_file.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-001",
                "mode": "software",
                "goal": "Update checkout only",
                "blast_radius": {
                    "allowed_files": ["src/checkout.py"],
                    "forbidden_files": ["src/billing/**"],
                },
                "items": [
                    {
                        "id": "ITEM-1",
                        "title": "Promo validation",
                        "change": "Validate empty code",
                        "rationale": "Safety",
                        "evidence_ids": ["E1"],
                        "verification": "Unit test",
                    }
                ],
                "evidence": [{"id": "E1", "source": "src/checkout.py", "finding": "fn exists"}],
            }
        ),
        encoding="utf-8",
    )

    blocked = review_diff(
        diff_text=_SAMPLE_DIFF,
        plan_path=plan_file,
        ledger_path=tmp_path / "l.json",
        cache_dir=tmp_path / "c",
    )
    assert blocked["verdict"] == "block"
    assert blocked["layer"] == "system_0_blast_radius"
    assert blocked["cost_usd"] == 0.0
    assert any("billing" in v for v in blocked["blast_radius_violations"])

    # Clean scoped diff with sparse law routing + deep advocate review
    law_dir = tmp_path / "law"
    record_owner_decision(law_dir, "OD-1", "2026-01-01", "Keep checkout safe.")
    bump_rulebook_version(
        law_dir,
        "0.2.0",
        "Add checkout rule",
        rule_updates=[
            {
                "id": "R-CHK",
                "owner": "web",
                "status": "active",
                "enabled": True,
                "scope": "src/checkout.py",
                "description": "Preserve savedCardId.",
                "params": {},
            }
        ],
    )
    clean_diff = _SAMPLE_DIFF.split("diff --git a/src/billing/webhooks.py")[0]
    deep_res = review_diff(
        diff_text=clean_diff,
        plan_path=plan_file,
        law_dir=law_dir,
        jury_backend="mock",
        provider="mock",
        deep=True,
        ledger_path=tmp_path / "l2.json",
        cache_dir=tmp_path / "c2",
    )
    assert deep_res["verdict"] in ("pass", "warn")
    assert deep_res["fast_track"]["fast_track"] is True
    assert "R-CHK" in deep_res["routed_law_meta"]["selected_rule_ids"]
    assert len(deep_res["challenges"]) == 2


def test_install_hooks_idempotent_and_preserves_existing_settings(tmp_path: Path) -> None:
    claude_dir = tmp_path / ".claude"
    claude_dir.mkdir()
    (claude_dir / "settings.json").write_text(
        json.dumps({"theme": "dark", "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": []}]}}),
        encoding="utf-8",
    )

    res1 = install_hooks(tmp_path, agent="all")
    assert set(res1["installed_agents"]) == {"claude-code", "cursor", "antigravity"}

    # Re-running is idempotent and preserves existing user settings
    install_hooks(tmp_path, agent="all")
    claude_cfg = json.loads((claude_dir / "settings.json").read_text(encoding="utf-8"))
    assert claude_cfg["theme"] == "dark"
    assert len(claude_cfg["hooks"]["PreToolUse"]) == 2
    assert len(claude_cfg["hooks"]["Stop"]) == 1

    cursor_cfg = json.loads((tmp_path / ".cursor" / "hooks.json").read_text(encoding="utf-8"))
    assert len(cursor_cfg["hooks"]["beforeFileEdit"]) == 1
    assert len(cursor_cfg["hooks"]["onStop"]) == 1

    agy_cfg = json.loads((tmp_path / ".agents" / "hooks.json").read_text(encoding="utf-8"))
    guard = agy_cfg["courtroom-guard"]
    assert len(guard["PreToolUse"]) == 1
    assert len(guard["Stop"]) == 1
    assert "--format antigravity --stdin" in guard["PreToolUse"][0]["hooks"][0]["command"]


def test_hook_check_exit_codes_for_pre_edit_post_edit_and_stop(tmp_path: Path) -> None:
    docket_path = tmp_path / ".courtroom_data" / "docket.json"

    # Missing docket -> exit 0 so hooks never break unrelated repos
    code_missing, payload_missing = run_hook_check("pre-edit", docket_path, file_path="anything.py")
    assert code_missing == 0
    assert payload_missing["status"] == "no_active_docket"

    plan_path = tmp_path / "PLAN-005.json"
    plan_path.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-005",
                "mode": "software",
                "goal": "Edit checkout",
                "blast_radius": {
                    "allowed_files": ["src/checkout.py"],
                    "forbidden_files": ["src/billing/**"],
                },
                "items": [
                    {
                        "id": "ITEM-1",
                        "title": "Update checkout",
                        "change": "Fix promo",
                        "rationale": "Spec",
                        "evidence_ids": ["E1"],
                        "verification": "pytest",
                    }
                ],
                "evidence": [{"id": "E1", "source": "src/checkout.py", "finding": "fn"}],
            }
        ),
        encoding="utf-8",
    )
    create_docket_from_plan(plan_path, docket_path)

    # Allowed edit -> 0
    code_ok, _ = run_hook_check("pre-edit", docket_path, file_path="src/checkout.py")
    assert code_ok == 0

    # Forbidden edit via Claude Code JSON stdin payload -> exit 2
    stdin_json = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": "src/billing/webhooks.py"}})
    code_blk, payload_blk = run_hook_check("pre-edit", docket_path, stdin_payload=stdin_json)
    assert code_blk == 2
    assert payload_blk["action"] == "block"

    # Post-edit with off-plan action -> mock jury blocks (exit 2)
    code_post, _ = run_hook_check(
        "post-edit",
        docket_path,
        file_path="src/checkout.py",
        action_summary="unrelated refactor all modules",
        jury_backend="mock",
    )
    assert code_post == 2

    # Stop gate fails while ITEM-1 is incomplete -> exit 2
    code_stop_fail, _ = run_hook_check("stop", docket_path)
    assert code_stop_fail == 2

    # Complete ITEM-1 -> stop gate passes (exit 0)
    record_step_progress(docket_path, "ITEM-1", "done", summary="Promo fixed.")
    code_stop_ok, _ = run_hook_check("stop", docket_path)
    assert code_stop_ok == 0
