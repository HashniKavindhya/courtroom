"""Comprehensive tests for v0.3.0 harness upgrades and P0 bug fixes."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from courtroom.blind_test import extract_public_interface, prepare_blind_spec_packet, run_blind_test
from courtroom.cli import main as cli_main
from courtroom.closing import run_closing_hearing
from courtroom.contract import check_contract, create_contract
from courtroom.court import run_court_round
from courtroom.docket import create_docket_from_plan, load_docket
from courtroom.doctor import run_doctor
from courtroom.evidence import run_command_exhibit, verify_ast_citation, verify_exhibit
from courtroom.hooks import install_hooks, run_hook_check
from courtroom.jury import JuryClient, analyze_diff_smells, classify_fast_track
from courtroom.law import load_memory_index, record_owner_decision, route_law
from courtroom.mcp_server import handle_request
from courtroom.opus_client import CourtClient, HostDelegationRequired, blind_prompt_context
from courtroom.paths import is_governance_file, normalize_rel_path
from courtroom.plan_court import challenge, judge, record_challenge, record_verdict
from courtroom.replay_gate import check_blast_radius
from courtroom.review_diff import review_diff


def test_dotfile_and_absolute_path_normalization(tmp_path: Path) -> None:
    assert normalize_rel_path("./.gitignore") == ".gitignore"
    assert normalize_rel_path(".\\.github\\workflows\\ci.yml") == ".github/workflows/ci.yml"
    assert normalize_rel_path(str((tmp_path / ".gitignore").resolve()), repo_root=tmp_path) == ".gitignore"
    assert is_governance_file("plans/PLAN-001.json") is True
    assert is_governance_file("law/owner_decisions.md") is False

    plan = {
        "blast_radius": {
            "allowed_files": [".gitignore", "src/*.py"],
            "forbidden_files": [".github/workflows/**"],
        }
    }
    assert check_blast_radius(plan, [".gitignore", str((tmp_path / "src" / "app.py").resolve())], repo_root=tmp_path) == []
    bad = check_blast_radius(plan, [".github/workflows/ci.yml"])
    assert any("Forbidden file" in v for v in bad)

    # .github/workflows must not be fast-tracked (regression fix for .lstrip('./'))
    ft = classify_fast_track([".github/workflows/ci.yml"], 3)
    assert ft["fast_track"] is False
    assert ft["recommended_tier"] == "full_court"

    # route_law matches dotfiles cleanly
    law_dir = tmp_path / "law"
    record_owner_decision(law_dir, "OD-1", "2026-01-01", "Protect CI workflows.")
    (law_dir / "CASE_LAW.json").write_text(
        json.dumps(
            {
                "precedents": [
                    {"id": "PREC-CI", "delegation_ref": "OD-1", "holding": "Pin action SHAs.", "scope": ".github/workflows/**"},
                    {"id": "PREC-UI", "delegation_ref": "OD-1", "holding": "CSS tokens.", "scope": "src/styles/**"},
                ]
            }
        ),
        encoding="utf-8",
    )
    routed = route_law(law_dir, changed_files=[".github/workflows/ci.yml"], top_k=1)
    assert "PREC-CI" in routed["selected_precedent_ids"]


def test_hook_check_no_stdin_hang_and_antigravity_protocol(tmp_path: Path) -> None:
    plan_file = tmp_path / "PLAN-001.json"
    plan_file.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-001",
                "mode": "software",
                "goal": "Update app and gitignore",
                "blast_radius": {"allowed_files": ["src/app.py", ".gitignore"], "forbidden_files": ["src/billing/**"]},
                "items": [
                    {
                        "id": "ITEM-1",
                        "title": "Edit app",
                        "change": "Update app.py",
                        "rationale": "Feature",
                        "evidence_ids": ["E1"],
                        "verification": "pytest",
                    }
                ],
                "evidence": [{"id": "E1", "source": "src/app.py", "finding": "fn"}],
            }
        ),
        encoding="utf-8",
    )
    docket_file = tmp_path / ".courtroom_data" / "docket.json"
    create_docket_from_plan(plan_file, docket_file)
    install_hooks(tmp_path, agent="antigravity")

    # Subprocess with open non-TTY stdin pipe MUST NOT hang when --file / stop runs without --stdin
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "courtroom.cli",
            "hook-check",
            "--event",
            "pre-edit",
            "--docket",
            str(docket_file),
            "--file",
            str((tmp_path / "src" / "app.py").resolve()),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    # Deliberately keep stdin pipe open until wait/communicate; timeout=3 proves it exits without EOF
    ret = proc.wait(timeout=4)
    stdout = proc.stdout.read() if proc.stdout else ""
    if proc.stdin:
        proc.stdin.close()
    assert ret == 0
    assert '"action": "pass"' in stdout

    # Antigravity camelCase stdin payload with absolute path & relative --docket resolved via cwd
    agy_allow = json.dumps(
        {
            "cwd": str(tmp_path),
            "toolCall": {"name": "edit_file", "args": {"Path": str((tmp_path / ".gitignore").resolve())}},
        }
    )
    c1, p1 = run_hook_check(
        "pre-edit",
        ".courtroom_data/docket.json",
        stdin_payload=agy_allow,
        output_format="antigravity",
    )
    assert c1 == 0 and p1 == {"decision": "allow"}

    agy_deny = json.dumps(
        {
            "cwd": str(tmp_path),
            "toolCall": {"name": "edit_file", "args": {"Path": str((tmp_path / "src" / "billing" / "x.py").resolve())}},
        }
    )
    c2, p2 = run_hook_check(
        "pre-edit",
        ".courtroom_data/docket.json",
        stdin_payload=agy_deny,
        output_format="antigravity",
    )
    assert c2 == 0 and p2["decision"] == "deny"

    # Stop loop guard on continuationActive=True
    c3, p3 = run_hook_check(
        "stop",
        ".courtroom_data/docket.json",
        stdin_payload=json.dumps({"cwd": str(tmp_path), "continuationActive": True}),
        output_format="antigravity",
    )
    assert c3 == 0 and p3 == {}


def test_bailiff_ts_multiline_arrow_and_command_receipts(tmp_path: Path) -> None:
    ts_file = tmp_path / "sample.tsx"
    ts_file.write_text(
        "\n".join(
            [
                "export const multiLine = (",
                "  a: number,",
                "  b: number,",
                ") => (",
                "  a + b",
                ");",
                "",
                "export const implicitNoParens = (x: number) =>",
                "  x * 2;",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    res1 = verify_ast_citation("sample.tsx", "multiLine", tmp_path)
    assert res1["status"] == "VERIFIED"
    assert "L1-L6" in res1["reason"]

    res2 = verify_ast_citation("sample.tsx", "implicitNoParens", tmp_path)
    assert res2["status"] == "VERIFIED"
    assert "L8-L9" in res2["reason"]

    receipt_dir = tmp_path / ".courtroom_data" / "exhibits"
    cmd_res = run_command_exhibit(f'{sys.executable} -c "print(42)"', cwd=tmp_path, receipt_dir=receipt_dir)
    assert cmd_res["status"] == "VERIFIED"
    assert Path(cmd_res["receipt_path"]).is_file()

    # Valid receipt verifies
    ver_ok = verify_exhibit(
        {
            "id": "E1",
            "source": "shell",
            "finding": "Outputs 42",
            "command": cmd_res["command"],
            "exit_code": 0,
            "output_sha256": cmd_res["output_sha256"],
        },
        repo_root=tmp_path,
        require_receipt=True,
    )
    assert ver_ok["status"] == "VERIFIED"
    assert ver_ok["receipt_verified"] is True

    # Missing receipt fails when require_receipt=True
    ver_missing = verify_exhibit(
        {
            "id": "E2",
            "source": "shell",
            "finding": "Forged",
            "command": "echo fake",
            "exit_code": 0,
            "output_sha256": "a" * 64,
        },
        repo_root=tmp_path,
        require_receipt=True,
    )
    assert ver_missing["status"] == "UNVERIFIED"

    # Tampered command against existing receipt fails even with require_receipt=False
    ver_tamper = verify_exhibit(
        {
            "id": "E3",
            "source": "shell",
            "finding": "Tampered",
            "command": "different command",
            "exit_code": 0,
            "output_sha256": cmd_res["output_sha256"],
        },
        repo_root=tmp_path,
    )
    assert ver_tamper["status"] == "UNVERIFIED"
    assert "mismatch" in ver_tamper["reason"].lower()


def test_plan_judge_bailiff_hard_gate_and_host_two_phase_handshake(tmp_path: Path) -> None:
    law_dir = tmp_path / "law"
    record_owner_decision(law_dir, "OD-1", "2026-01-01", "Retired rule.", supersedes=None)
    record_owner_decision(law_dir, "OD-2", "2026-02-01", "Verify all symbols.", supersedes="OD-1")

    src = tmp_path / "src" / "real.py"
    src.parent.mkdir(parents=True)
    src.write_text("def exists():\n    return True\n", encoding="utf-8")

    # 1. Hallucinated plan MUST be rejected even with mock or permissive custom judge
    bad_plan = tmp_path / "plans" / "PLAN-999.json"
    bad_plan.parent.mkdir(parents=True)
    bad_plan.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-999",
                "mode": "software",
                "goal": "Fake plan",
                "items": [
                    {
                        "id": "ITEM-1",
                        "title": "Fake item",
                        "change": "Call FakeFunc",
                        "rationale": "Test",
                        "evidence_ids": ["E1"],
                        "verification": "pytest",
                    }
                ],
                "evidence": [{"id": "E1", "source": "nonexistent.py", "ast_ref": "nonexistent.py:FakeFunc", "finding": "missing"}],
            }
        ),
        encoding="utf-8",
    )
    bad_client = CourtClient(tmp_path / "l.json", tmp_path / "c", provider="mock")
    chal_bad = challenge(bad_plan, law_dir, client=bad_client, repo_root=tmp_path)
    bad_reb = tmp_path / "plans" / "PLAN-999.rebuttal.json"
    bad_reb.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-999",
                "responses": [
                    {
                        "objection_id": o["id"],
                        "item_id": "ITEM-1",
                        "stance": "defend",
                        "argument": "Claiming E1",
                        "evidence_ids": ["E1"],
                    }
                    for o in chal_bad["objections"]
                ],
            }
        ),
        encoding="utf-8",
    )
    docket_bad = tmp_path / "bad_docket.json"
    ver_bad = judge(
        bad_plan,
        bad_reb,
        tmp_path / "plans" / "PLAN-999.challenge.json",
        law_dir,
        client=bad_client,
        repo_root=tmp_path,
        docket_path=docket_bad,
        response_factory=lambda *_: {
            "plan_id": "PLAN-999",
            "overall": "approved",
            "item_rulings": [{"item_id": "ITEM-1", "verdict": "approve", "conditions": [], "rationale": "Rubber stamp"}],
            "binding_conditions": [],
            "new_precedents": [],
        },
    )
    assert ver_bad["overall"] == "rejected"
    assert not docket_bad.exists()

    # 2. Valid plan with provider="host" enters two-phase handshake (never rubber-stamps) & omits OD-1
    good_plan = tmp_path / "plans" / "PLAN-001.json"
    good_plan.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-001",
                "mode": "software",
                "goal": "Use real function",
                "blast_radius": {"allowed_files": ["src/real.py"]},
                "items": [
                    {
                        "id": "ITEM-1",
                        "title": "Use exists",
                        "change": "Call exists()",
                        "rationale": "Verified",
                        "evidence_ids": ["E1"],
                        "verification": "pytest",
                    }
                ],
                "evidence": [{"id": "E1", "source": "src/real.py", "ast_ref": "src/real.py:exists", "finding": "fn exists"}],
            }
        ),
        encoding="utf-8",
    )
    host_client = CourtClient(tmp_path / "hl.json", tmp_path / "hc", provider="host")
    host_chal = challenge(good_plan, law_dir, client=host_client)
    assert host_chal["status"] == "awaiting_host_review"
    assert len(host_chal["prompts"]) == 2
    # route_law omitted superseded OD-1
    assert "OD-1 [SUPERSEDED]" not in host_chal["prompts"][0]["user_prompt"]
    assert "OD-2 [ACTIVE]" in host_chal["prompts"][0]["user_prompt"]

    # Record host challenge & run host judge handshake
    host_c_file = tmp_path / "host_c.json"
    host_c_file.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-001",
                "objections": [
                    {
                        "id": "OBJ-1",
                        "item_id": "ITEM-1",
                        "role": "prosecutor",
                        "severity": "minor",
                        "attack": "Check edge case",
                        "required_evidence": "E1",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    recorded_c = record_challenge(good_plan, host_c_file)
    assert len(recorded_c["objections"]) == 1

    good_reb = tmp_path / "plans" / "PLAN-001.rebuttal.json"
    good_reb.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-001",
                "responses": [
                    {
                        "objection_id": "OBJ-1",
                        "item_id": "ITEM-1",
                        "stance": "defend",
                        "argument": "Verified via E1",
                        "evidence_ids": ["E1"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    host_j = judge(good_plan, good_reb, tmp_path / "plans" / "PLAN-001.challenge.json", law_dir, client=host_client)
    assert host_j["status"] == "awaiting_host_review"

    host_v_file = tmp_path / "host_v.json"
    host_v_file.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-001",
                "overall": "approved",
                "item_rulings": [{"item_id": "ITEM-1", "verdict": "approve", "conditions": [], "rationale": "Verified E1"}],
                "binding_conditions": [],
                "new_precedents": [],
            }
        ),
        encoding="utf-8",
    )
    docket_good = tmp_path / ".courtroom_data" / "docket.json"
    final_v = record_verdict(
        good_plan,
        host_v_file,
        good_reb,
        tmp_path / "plans" / "PLAN-001.challenge.json",
        law_dir,
        docket_path=docket_good,
    )
    assert final_v["overall"] == "approved"
    assert load_docket(docket_good)["plan_id"] == "PLAN-001"


def test_drift_detection_diff_smells_and_review_diff_fast_track(tmp_path: Path) -> None:
    # Audit's exact subtle drift probe MUST be caught at $0.00!
    host_jury = JuryClient(backend="host", ledger_path=tmp_path / "jl.json", cache_dir=tmp_path / "jc")
    drift = host_jury.evaluate_drift(
        {
            "goal": "Add invoice discount field",
            "action_summary": "Refactored authentication middleware and migrated billing schema",
            "changed_files": ["src/billing/webhooks.ts"],
        }
    )
    assert drift["action"] == "block"
    assert drift["drift_type"] == "tangential_refactor"

    # Smells check catches .skip, @ts-ignore, and removed assertions
    smell_diff = """diff --git a/tests/app.test.ts b/tests/app.test.ts
--- a/tests/app.test.ts
+++ b/tests/app.test.ts
@@ -1,4 +1,4 @@
-expect(total).toBe(58.42);
+// @ts-ignore
+it.skip('broken test', () => {
+});
"""
    smells = analyze_diff_smells(smell_diff, ["tests/app.test.ts"])
    rules = {s["rule"] for s in smells}
    assert {"test_skip_added", "type_suppression_added", "assertions_removed"} <= rules

    # review_diff blocks critical smells at Layer 0
    blocked_smell = review_diff(diff_text=smell_diff)
    assert blocked_smell["verdict"] == "block"
    assert blocked_smell["layer"] == "system_0_smells"
    assert blocked_smell["cost_usd"] == 0.0

    # Small clean 1-file diff short-circuits at Layer 0 fast-track
    small_diff = """diff --git a/src/utils.py b/src/utils.py
--- a/src/utils.py
+++ b/src/utils.py
@@ -1,2 +1,3 @@
 def add(a, b):
+    # tiny comment
     return a + b
"""
    fast = review_diff(diff_text=small_diff)
    assert fast["verdict"] == "pass"
    assert fast["layer"] == "system_0_fast_track"
    assert fast["jury"] is None
    assert fast["cost_usd"] == 0.0


def test_blind_test_contract_doctor_court_randomization_and_closing_lessons(tmp_path: Path) -> None:
    # 1. Blind test interface extraction hides bodies & blocks test files
    src = tmp_path / "src" / "pricing.py"
    src.parent.mkdir(parents=True)
    src.write_text(
        "def compute_total(subtotal: float, discount: float = 0.0) -> float:\n"
        "    secret_impl_value = subtotal * (1.0 - discount / 100.0)\n"
        "    return round(secret_impl_value, 2)\n",
        encoding="utf-8",
    )
    iface = extract_public_interface(src)
    assert "def compute_total" in iface
    assert "secret_impl_value" not in iface

    spec = tmp_path / "SPEC.md"
    spec.write_text("Optional discount defaults to 0% when cleared.\n", encoding="utf-8")
    with pytest.raises(ValueError, match="isolation"):
        prepare_blind_spec_packet(spec, ["tests/test_pricing.py"], repo_root=tmp_path)

    bt_res = run_blind_test(
        action="verify",
        repo_root=tmp_path,
        test_command=f'{sys.executable} -c "print(\'ok\')"',
    )
    assert bt_res["passed"] is True
    assert Path(bt_res["receipt_path"]).is_file()

    # 2. Tier-1 lightweight contract + sensitive path escalation advisory
    c_normal = create_contract(
        goal="Add discount helper",
        allowed_files=["src/pricing.py", "tests/test_pricing.py"],
        forbidden_files=["src/theme.ts"],
        criteria=["Handle blank optional discount"],
        contract_path=tmp_path / ".courtroom_data" / "contract.yaml",
        docket_path=tmp_path / ".courtroom_data" / "docket.json",
    )
    assert c_normal["recommended_tier"] == "tier_1_contract"
    chk = check_contract(
        tmp_path / ".courtroom_data" / "contract.yaml",
        repo_root=tmp_path,
        docket_path=tmp_path / ".courtroom_data" / "docket.json",
        diff_text="diff --git a/src/pricing.py b/src/pricing.py\n--- a/src/pricing.py\n+++ b/src/pricing.py\n@@ -1 +1 @@\n+x = 1\n",
    )
    assert chk["passed"] is True

    c_sens = create_contract(
        goal="Update auth middleware",
        allowed_files=["src/auth/tokens.py"],
        contract_path=tmp_path / ".courtroom_data" / "sens_contract.yaml",
        docket_path=None,
    )
    assert c_sens["recommended_tier"] == "tier_2_full_court"

    # 3. Court A/B slot randomization + source_text preservation + closing MEMORY_INDEX
    law_dir = tmp_path / "law"
    record_owner_decision(law_dir, "OD-1", "2026-01-01", "Retired.")
    record_owner_decision(law_dir, "OD-2", "2026-02-01", "Ours phrase in law.", supersedes="OD-1")

    preserved = blind_prompt_context({"source_text": "Keep ours intact.", "submission_note": "Check ours output."})
    assert preserved["source_text"] == "Keep ours intact."
    assert "submission_a" in preserved["submission_note"]

    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps({"documents": [{"doc_id": "D1", "text": "<p>Permit is REVOKED.</p>", "oracle_hint": {"status": "REVOKED"}}]}),
        encoding="utf-8",
    )
    ours = tmp_path / "ours.json"
    ours.write_text(json.dumps({"D1": {"status": "PENDING"}}), encoding="utf-8")

    def _slot_aware_factory(role: str, sys_p: str, usr_p: str) -> dict:
        if role == "generator":
            return {"doc_id": "D1", "extraction": {"status": "REVOKED"}, "blind_assertions": []}
        if role in ("advocate_a", "advocate_b"):
            return {"opening": "Arg", "rebuttal": "Reb", "conceded_fields": [], "citations": [{"field": "status", "quote": "Permit is REVOKED."}]}
        if role == "trial_judge":
            # Pick whichever slot holds REVOKED!
            winner = "A" if '"submission_a": {\n  "status": "REVOKED"' in usr_p.lower() or '"submission_a": {\n    "status": "REVOKED"' in usr_p or '"submission_a": {\n  "status": "REVOKED"' in usr_p else "B"
            if '"status": "REVOKED"' in usr_p.split("### submission_b")[0].split("### submission_a")[-1]:
                winner = "A"
            else:
                winner = "B"
            return {
                "winner": winner,
                "field_rulings": {},
                "decisive_quote": "Permit is REVOKED.",
                "accepted_but_wrong": False,
                "rationale": "Source says REVOKED.",
                "cited_rules": [],
            }
        raise ValueError(role)

    client = CourtClient(tmp_path / "cl.json", tmp_path / "cc", provider="mock")
    round_dir = tmp_path / "round-rand"
    summary = run_court_round(
        ours_path=ours,
        manifest_path=manifest,
        law_dir=law_dir,
        out_dir=round_dir,
        client=client,
        response_factory=_slot_aware_factory,
        randomize_order=True,
    )
    assert summary["party_b_wins"] == 1
    assert summary["round_cost_usd"] == 0.0

    brief = tmp_path / "BRIEF.json"
    brief.write_text(
        json.dumps(
            {
                "round_id": "round-rand",
                "groups": [
                    {
                        "group_id": "G1",
                        "title": "Missing REVOKED",
                        "root_cause": "law/rulebook.json",
                        "loss_ids": ["D1"],
                        "position": "fix_rule",
                        "facts": ["Source says REVOKED"],
                        "proposed_change": "Enable R-REVOKE",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    run_closing_hearing(round_dir, brief, law_dir, client=client)
    lessons = load_memory_index(law_dir)
    assert len(lessons) == 1
    assert lessons[0]["id"] == "LES-round-rand-G1"

    # 4. Doctor diagnostic passes
    doc_res = run_doctor(tmp_path)
    assert doc_res["ok"] is True
    assert doc_res["self_test"]["passed"] is True

    # 5. MCP sampling + new tools listed + court_judge docket forwarding
    list_resp = handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    names = {t["name"] for t in list_resp["result"]["tools"]}
    assert {"court_blind_test", "court_contract"} <= names
    assert len(names) == 13
    assert HostDelegationRequired({"role": "r", "schema_name": "s"}).packet["role"] == "r"

    # Blind test prepare + generate (mock)
    bt_prep = run_blind_test(
        action="prepare",
        spec_path=spec,
        interface_files=["src/pricing.py"],
        law_dir=law_dir,
        repo_root=tmp_path,
    )
    assert bt_prep["status"] == "awaiting_host_generation"
    assert bt_prep["implementation_isolated"] is True
    assert "secret_impl_value" not in bt_prep["prompt"]["user_prompt"]

    out_blind_file = tmp_path / "tests" / "test_blind_gen.py"
    bt_gen = run_blind_test(
        action="generate",
        spec_path=spec,
        interface_files=["src/pricing.py"],
        law_dir=law_dir,
        repo_root=tmp_path,
        write_test_path=out_blind_file,
        provider="mock",
    )
    assert bt_gen["status"] == "generated"
    assert out_blind_file.is_file()

    # MCP court_judge forwards repo_root and docket_path, and supports sampling_fn
    mcp_ws = tmp_path / "mcp_ws"
    (mcp_ws / "src").mkdir(parents=True)
    (mcp_ws / "src" / "svc.py").write_text("def run_job():\n    return 1\n", encoding="utf-8")
    record_owner_decision(mcp_ws / "law", "OD-1", "2026-01-01", "Verify symbols.")
    mcp_plan = mcp_ws / "plans" / "PLAN-010.json"
    mcp_plan.parent.mkdir(parents=True)
    mcp_plan.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-010",
                "mode": "software",
                "goal": "Run job",
                "blast_radius": {"allowed_files": ["src/svc.py"]},
                "items": [
                    {
                        "id": "ITEM-1",
                        "title": "Job",
                        "change": "Update run_job",
                        "rationale": "Spec",
                        "evidence_ids": ["E1"],
                        "verification": "pytest",
                    }
                ],
                "evidence": [{"id": "E1", "source": "src/svc.py", "ast_ref": "src/svc.py:run_job", "finding": "fn exists"}],
            }
        ),
        encoding="utf-8",
    )
    mcp_chal_path = mcp_ws / "plans" / "PLAN-010.challenge.json"
    mcp_chal_path.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-010",
                "objections": [
                    {
                        "id": "OBJ-1",
                        "item_id": "ITEM-1",
                        "role": "prosecutor",
                        "severity": "minor",
                        "attack": "Check bounds",
                        "required_evidence": "E1",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    mcp_reb_path = mcp_ws / "plans" / "PLAN-010.rebuttal.json"
    mcp_reb_path.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-010",
                "responses": [
                    {
                        "objection_id": "OBJ-1",
                        "item_id": "ITEM-1",
                        "stance": "defend",
                        "argument": "Verified via E1",
                        "evidence_ids": ["E1"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    sampling_calls: list[str] = []

    def _fake_sampling(role: str, sys_p: str, usr_p: str) -> str:
        sampling_calls.append(role)
        return json.dumps(
            {
                "plan_id": "PLAN-010",
                "overall": "approved",
                "item_rulings": [{"item_id": "ITEM-1", "verdict": "approve", "conditions": [], "rationale": "Verified E1"}],
                "binding_conditions": [],
                "new_precedents": [],
            }
        )

    mcp_docket = mcp_ws / ".courtroom_data" / "docket.json"
    j_resp = handle_request(
        {
            "jsonrpc": "2.0",
            "id": 42,
            "method": "tools/call",
            "params": {
                "name": "court_judge",
                "arguments": {
                    "plan_path": str(mcp_plan),
                    "rebuttal_path": str(mcp_reb_path),
                    "challenge_path": str(mcp_chal_path),
                    "law_dir": str(mcp_ws / "law"),
                    "repo_root": str(mcp_ws),
                    "docket_path": str(mcp_docket),
                    "provider": "host",
                    "ledger_path": str(mcp_ws / ".courtroom_data" / "ledger.json"),
                    "cache_dir": str(mcp_ws / ".courtroom_data" / "cache"),
                },
            },
        },
        sampling_fn=_fake_sampling,
    )
    assert j_resp is not None and j_resp["result"]["isError"] is False
    assert sampling_calls == ["plan_judge"]
    assert mcp_docket.is_file()
    assert load_docket(mcp_docket)["plan_id"] == "PLAN-010"


def test_openai_compat_local_ollama_zero_cost(tmp_path: Path, monkeypatch) -> None:
    import urllib.request

    class _FakeResp:
        def __init__(self, payload: dict) -> None:
            self._raw = json.dumps(payload).encode("utf-8")

        def read(self) -> bytes:
            return self._raw

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

    captured_urls: list[str] = []

    def _fake_urlopen(req, timeout=60):
        captured_urls.append(req.full_url)
        return _FakeResp(
            {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps({"plan_id": "PLAN-001", "objections": []})
                        }
                    }
                ]
            }
        )

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)
    client = CourtClient(
        ledger_path=tmp_path / "ol_ledger.json",
        cache_dir=tmp_path / "ol_cache",
        budget_usd=0.0,
        provider="openai_compat",
        base_url="http://localhost:11434",
        model="qwen2.5-coder:14b",
    )
    res = client.call("prosecutor", "sys", "usr", "challenge")
    assert res["plan_id"] == "PLAN-001"
    assert captured_urls == ["http://localhost:11434/v1/chat/completions"]
    assert client.current_spend() == 0.0
    entries = client.read_ledger()
    assert entries[0]["cost_usd"] == 0.0
    assert entries[0]["simulated"] is False


def test_cli_blind_test_verify_and_bailiff_run_cmd_no_argparse_collision(tmp_path: Path) -> None:
    cmd = f'{sys.executable} -c "print(123)"'
    bt = subprocess.run(
        [
            sys.executable,
            "-m",
            "courtroom.cli",
            "blind-test",
            "verify",
            "--cmd",
            cmd,
            "--repo-root",
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bt.returncode == 0, bt.stderr
    bt_data = json.loads(bt.stdout)
    assert bt_data["passed"] is True
    assert Path(bt_data["receipt_path"]).is_file()

    bl = subprocess.run(
        [
            sys.executable,
            "-m",
            "courtroom.cli",
            "bailiff",
            "run",
            "--cmd",
            cmd,
            "--cwd",
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bl.returncode == 0, bl.stderr
    bl_data = json.loads(bl.stdout)
    assert bl_data["status"] == "VERIFIED"
    assert Path(bl_data["receipt_path"]).is_file()


def test_trial_and_closing_auto_provider_without_keys_returns_host_request(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    for env_key in (
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
        "AWS_PROFILE",
        "AWS_ACCESS_KEY_ID",
        "OPENAI_BASE_URL",
        "OLLAMA_HOST",
    ):
        monkeypatch.delenv(env_key, raising=False)

    law_dir = tmp_path / "law"
    record_owner_decision(law_dir, "OD-1", "2026-01-01", "Verify strictly.")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps({"documents": [{"doc_id": "D1", "text": "Status is GRANTED."}]}),
        encoding="utf-8",
    )
    ours = tmp_path / "ours.json"
    ours.write_text(json.dumps({"D1": {"status": "GRANTED"}}), encoding="utf-8")
    round_dir = tmp_path / "round-auto"

    rc_trial = cli_main(
        [
            "trial",
            "--ours",
            str(ours),
            "--manifest",
            str(manifest),
            "--law-dir",
            str(law_dir),
            "--out",
            str(round_dir),
            "--ledger",
            str(tmp_path / "ledger.json"),
            "--cache-dir",
            str(tmp_path / "cache"),
        ]
    )
    trial_out = json.loads(capsys.readouterr().out)
    assert rc_trial == 0
    assert trial_out["status"] == "awaiting_host_review"
    assert Path(trial_out["request_path"]).is_file()

    (round_dir / "summary.json").write_text(
        json.dumps({"round_id": "round-auto", "mode": "pipeline", "party_a_losses": ["D1"]}),
        encoding="utf-8",
    )
    brief = tmp_path / "BRIEF.json"
    brief.write_text(
        json.dumps(
            {
                "round_id": "round-auto",
                "groups": [
                    {
                        "group_id": "G1",
                        "title": "Fix status",
                        "root_cause": "law/rulebook.json",
                        "loss_ids": ["D1"],
                        "position": "fix_rule",
                        "facts": ["Notice says GRANTED"],
                        "proposed_change": "Enable R-GRANT",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    rc_close = cli_main(
        [
            "closing",
            "--round",
            str(round_dir),
            "--brief",
            str(brief),
            "--law-dir",
            str(law_dir),
            "--ledger",
            str(tmp_path / "ledger.json"),
            "--cache-dir",
            str(tmp_path / "cache"),
        ]
    )
    close_out = json.loads(capsys.readouterr().out)
    assert rc_close == 0
    assert close_out["status"] == "awaiting_host_review"
    assert Path(close_out["request_path"]).is_file()


def test_plan_judge_rejects_forged_command_exhibit_without_receipt(tmp_path: Path) -> None:
    law_dir = tmp_path / "law"
    record_owner_decision(law_dir, "OD-1", "2026-01-01", "Require real receipts.")

    forged_plan = tmp_path / "plans" / "PLAN-777.json"
    forged_plan.parent.mkdir(parents=True)
    forged_plan.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-777",
                "mode": "software",
                "goal": "Forge command exhibit",
                "items": [
                    {
                        "id": "ITEM-1",
                        "title": "Run tests",
                        "change": "Claim pytest passed",
                        "rationale": "Test receipt check",
                        "evidence_ids": ["E1"],
                        "verification": "pytest",
                    }
                ],
                "evidence": [
                    {
                        "id": "E1",
                        "source": "shell",
                        "finding": "Pretend tests pass",
                        "command": "pytest -q",
                        "exit_code": 0,
                        "output_sha256": "f" * 64,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    client = CourtClient(tmp_path / "l.json", tmp_path / "c", provider="mock")
    chal = challenge(forged_plan, law_dir, client=client, repo_root=tmp_path)
    reb = tmp_path / "plans" / "PLAN-777.rebuttal.json"
    reb.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-777",
                "responses": [
                    {
                        "objection_id": o["id"],
                        "item_id": "ITEM-1",
                        "stance": "defend",
                        "argument": "Cited E1",
                        "evidence_ids": ["E1"],
                    }
                    for o in chal["objections"]
                ],
            }
        ),
        encoding="utf-8",
    )
    docket_forged = tmp_path / "forged_docket.json"
    verdict = judge(
        forged_plan,
        reb,
        tmp_path / "plans" / "PLAN-777.challenge.json",
        law_dir,
        client=client,
        repo_root=tmp_path,
        docket_path=docket_forged,
    )
    assert verdict["overall"] == "rejected"
    assert not docket_forged.exists()

    # Sealed Bailiff command receipt verifies cleanly
    sealed = run_command_exhibit(
        f'{sys.executable} -c "print(\'sealed\')"',
        cwd=tmp_path,
        receipt_dir=tmp_path / ".courtroom_data" / "exhibits",
    )
    real_plan = tmp_path / "plans" / "PLAN-778.json"
    real_plan.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-778",
                "mode": "software",
                "goal": "Use real command receipt",
                "items": [
                    {
                        "id": "ITEM-1",
                        "title": "Run real check",
                        "change": "Keep check",
                        "rationale": "Verified receipt",
                        "evidence_ids": ["E1"],
                        "verification": "check",
                    }
                ],
                "evidence": [
                    {
                        "id": "E1",
                        "source": "shell",
                        "finding": "Command ran cleanly",
                        "command": sealed["command"],
                        "exit_code": 0,
                        "output_sha256": sealed["output_sha256"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    chal_ok = challenge(real_plan, law_dir, client=client, repo_root=tmp_path)
    reb_ok = tmp_path / "plans" / "PLAN-778.rebuttal.json"
    reb_ok.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-778",
                "responses": [
                    {
                        "objection_id": o["id"],
                        "item_id": "ITEM-1",
                        "stance": "defend",
                        "argument": "Sealed receipt E1",
                        "evidence_ids": ["E1"],
                    }
                    for o in chal_ok["objections"]
                ],
            }
        ),
        encoding="utf-8",
    )
    docket_ok = tmp_path / "ok_docket.json"
    verdict_ok = judge(
        real_plan,
        reb_ok,
        tmp_path / "plans" / "PLAN-778.challenge.json",
        law_dir,
        client=client,
        repo_root=tmp_path,
        docket_path=docket_ok,
    )
    assert verdict_ok["overall"] == "approved"
    assert docket_ok.is_file()


def test_mcp_stdio_accepts_empty_dict_sampling_capability(tmp_path: Path) -> None:
    mcp_ws = tmp_path / "mcp_stdio_ws"
    (mcp_ws / "src").mkdir(parents=True)
    (mcp_ws / "src" / "svc.py").write_text("def run_job():\n    return 1\n", encoding="utf-8")
    record_owner_decision(mcp_ws / "law", "OD-1", "2026-01-01", "Verify symbols.")
    plan_p = mcp_ws / "plans" / "PLAN-020.json"
    plan_p.parent.mkdir(parents=True)
    plan_p.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-020",
                "mode": "software",
                "goal": "Run job",
                "blast_radius": {"allowed_files": ["src/svc.py"]},
                "items": [
                    {
                        "id": "ITEM-1",
                        "title": "Job",
                        "change": "Update run_job",
                        "rationale": "Spec",
                        "evidence_ids": ["E1"],
                        "verification": "pytest",
                    }
                ],
                "evidence": [{"id": "E1", "source": "src/svc.py", "ast_ref": "src/svc.py:run_job", "finding": "fn"}],
            }
        ),
        encoding="utf-8",
    )
    chal_p = mcp_ws / "plans" / "PLAN-020.challenge.json"
    chal_p.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-020",
                "objections": [
                    {
                        "id": "OBJ-1",
                        "item_id": "ITEM-1",
                        "role": "prosecutor",
                        "severity": "minor",
                        "attack": "Check bounds",
                        "required_evidence": "E1",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    reb_p = mcp_ws / "plans" / "PLAN-020.rebuttal.json"
    reb_p.write_text(
        json.dumps(
            {
                "plan_id": "PLAN-020",
                "responses": [
                    {
                        "objection_id": "OBJ-1",
                        "item_id": "ITEM-1",
                        "stance": "defend",
                        "argument": "Verified E1",
                        "evidence_ids": ["E1"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    docket_p = mcp_ws / ".courtroom_data" / "docket.json"

    proc = subprocess.Popen(
        [sys.executable, "-m", "courtroom.cli", "mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdin and proc.stdout
        proc.stdin.write(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"capabilities": {"sampling": {}}},
                }
            )
            + "\n"
        )
        proc.stdin.flush()
        init_line = proc.stdout.readline()
        init_resp = json.loads(init_line)
        assert init_resp["id"] == 1

        proc.stdin.write(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "court_judge",
                        "arguments": {
                            "plan_path": str(plan_p),
                            "rebuttal_path": str(reb_p),
                            "challenge_path": str(chal_p),
                            "law_dir": str(mcp_ws / "law"),
                            "repo_root": str(mcp_ws),
                            "docket_path": str(docket_p),
                            "provider": "host",
                            "ledger_path": str(mcp_ws / ".courtroom_data" / "ledger.json"),
                            "cache_dir": str(mcp_ws / ".courtroom_data" / "cache"),
                        },
                    },
                }
            )
            + "\n"
        )
        proc.stdin.flush()

        sample_req = json.loads(proc.stdout.readline())
        assert sample_req["method"] == "sampling/createMessage"

        verdict_json = json.dumps(
            {
                "plan_id": "PLAN-020",
                "overall": "approved",
                "item_rulings": [{"item_id": "ITEM-1", "verdict": "approve", "conditions": [], "rationale": "OK"}],
                "binding_conditions": [],
                "new_precedents": [],
            }
        )
        proc.stdin.write(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": sample_req["id"],
                    "result": {"content": {"type": "text", "text": verdict_json}},
                }
            )
            + "\n"
        )
        proc.stdin.flush()

        call_resp = json.loads(proc.stdout.readline())
        assert call_resp["id"] == 2
        assert call_resp["result"]["isError"] is False
        assert docket_p.is_file()
        assert load_docket(docket_p)["plan_id"] == "PLAN-020"
    finally:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()
        proc.wait(timeout=4)


def test_doctor_and_hook_cwd_precedence_in_active_docket_dir(tmp_path: Path, monkeypatch) -> None:
    active_repo = tmp_path / "active_repo"
    active_repo.mkdir()
    create_contract(
        goal="Only edit other/only.py",
        allowed_files=["other/only.py"],
        contract_path=active_repo / ".courtroom_data" / "contract.yaml",
        docket_path=active_repo / ".courtroom_data" / "docket.json",
    )

    other_ws = tmp_path / "other_ws"
    other_ws.mkdir()
    create_contract(
        goal="Allow target.py",
        allowed_files=["src/target.py"],
        contract_path=other_ws / ".courtroom_data" / "contract.yaml",
        docket_path=other_ws / ".courtroom_data" / "docket.json",
    )

    monkeypatch.chdir(active_repo)

    doc_res = run_doctor(active_repo)
    assert doc_res["ok"] is True
    assert doc_res["self_test"]["passed"] is True

    code, payload = run_hook_check(
        "pre-edit",
        ".courtroom_data/docket.json",
        stdin_payload=json.dumps(
            {
                "cwd": str(other_ws),
                "toolCall": {"name": "edit_file", "args": {"Path": str((other_ws / "src" / "target.py").resolve())}},
            }
        ),
        output_format="antigravity",
    )
    assert code == 0 and payload == {"decision": "allow"}


def test_contract_check_ignores_installed_hooks_unless_forbidden(tmp_path: Path) -> None:
    install_hooks(tmp_path, agent="antigravity")
    create_contract(
        goal="Update pricing module",
        allowed_files=["src/pricing.py"],
        contract_path=tmp_path / ".courtroom_data" / "contract.yaml",
        docket_path=tmp_path / ".courtroom_data" / "docket.json",
    )
    diff = "\n".join(
        [
            "diff --git a/.agents/hooks.json b/.agents/hooks.json",
            "--- a/.agents/hooks.json",
            "+++ b/.agents/hooks.json",
            "@@ -1 +1 @@",
            "+{}",
            "diff --git a/src/pricing.py b/src/pricing.py",
            "--- a/src/pricing.py",
            "+++ b/src/pricing.py",
            "@@ -1 +1 @@",
            "+PRICE = 10",
        ]
    )
    chk = check_contract(
        tmp_path / ".courtroom_data" / "contract.yaml",
        repo_root=tmp_path,
        docket_path=tmp_path / ".courtroom_data" / "docket.json",
        diff_text=diff,
    )
    assert chk["passed"] is True
    assert chk["changed_files"] == ["src/pricing.py"]

    # Explicitly forbidden governance file must still block
    create_contract(
        goal="Protect hooks",
        allowed_files=["src/pricing.py"],
        forbidden_files=[".agents/hooks.json"],
        contract_path=tmp_path / ".courtroom_data" / "strict_contract.yaml",
        docket_path=tmp_path / ".courtroom_data" / "docket.json",
    )
    chk_strict = check_contract(
        tmp_path / ".courtroom_data" / "strict_contract.yaml",
        repo_root=tmp_path,
        docket_path=tmp_path / ".courtroom_data" / "docket.json",
        diff_text=diff,
    )
    assert chk_strict["passed"] is False


def test_analyze_diff_smells_scoped_by_language_and_context() -> None:
    # Docs, HTML, and Python regex/string descriptions must produce ZERO false positives
    clean_doc_and_regex_diff = "\n".join(
        [
            "diff --git a/README.md b/README.md",
            "--- a/README.md",
            "+++ b/README.md",
            "@@ -1 +1,4 @@",
            "+Catches it.skip(), // @" + "ts-ignore, x as any, eslint-disable,",
            "+and @" + "pytest.mark.skip or # " + "type: ignore.",
            "diff --git a/site/index.html b/site/index.html",
            "--- a/site/index.html",
            "+++ b/site/index.html",
            "@@ -1 +1,2 @@",
            "+<pre>// @" + "ts-ignore\nit.skip('demo')</pre>",
            "diff --git a/src/courtroom/jury.py b/src/courtroom/jury.py",
            "--- a/src/courtroom/jury.py",
            "+++ b/src/courtroom/jury.py",
            "@@ -1 +1,2 @@",
            "+_PAT = r\"#\\s*type:\\s*ignore\"",
            "+_MSG = \"avoid it.skip() and x as any\"",
        ]
    )
    assert (
        analyze_diff_smells(
            clean_doc_and_regex_diff,
            ["README.md", "site/index.html", "src/courtroom/jury.py"],
        )
        == []
    )

    # Real JS/TS and Python code smells must still be caught
    py_diff = "\n".join(
        [
            "diff --git a/tests/test_real.py b/tests/test_real.py",
            "--- a/tests/test_real.py",
            "+++ b/tests/test_real.py",
            "@@ -1,2 +1,4 @@",
            "-assert result == 1",
            "+@" + "pytest.mark.skip(reason='flaky')",
            "+def test_bad():",
            "+    x = 1  # " + "type: ignore",
        ]
    )
    py_smells = analyze_diff_smells(py_diff, ["tests/test_real.py"])
    assert {s["rule"] for s in py_smells} == {
        "test_skip_added",
        "type_suppression_added",
        "assertions_removed",
    }


def test_ts_tsx_interface_extraction_balanced_delimiters_and_const_exports(tmp_path: Path) -> None:
    tsx = tmp_path / "invoice.tsx"
    tsx.write_text(
        "\n".join(
            [
                'export const INVOICES_STORAGE_KEY = "invoice_app_v1";',
                "export const MAX_TAX_RATE: number = 50;",
                "export const SECRET_FACTORY = makeInternal(() => {",
                "  const hiddenToken = 123;",
                "  return hiddenToken;",
                "});",
                "",
                "export function InvoiceFormDrawer({",
                "  isOpen,",
                "  onClose,",
                "  initialInvoice,",
                "}: InvoiceFormDrawerProps) {",
                "  const hiddenDrawerImpl = 1;",
                "  return null;",
                "}",
                "",
                "export function computeInvoiceBreakdown(",
                "  items: readonly { quantity: number; unitPrice: number }[],",
                "  discountPercent?: number,",
                "  taxRate?: number,",
                "): InvoiceBreakdown {",
                "  const hiddenMath = 2;",
                "  return {} as InvoiceBreakdown;",
                "}",
                "",
                "export function createInvoice(",
                "  input: InvoiceInput,",
                "): { invoice: Invoice; warnings: string[] } {",
                "  const hiddenCreate = 3;",
                "  return { invoice: {} as Invoice, warnings: [] };",
                "}",
                "",
                "export const formatMoney = (",
                "  { amount, onWarn }: { amount: number; onWarn: (m: string) => void },",
                "): { text: string } => {",
                "  const hiddenFmt = 4;",
                '  return { text: "" };',
                "};",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    iface = extract_public_interface(tsx)
    assert 'export const INVOICES_STORAGE_KEY = "invoice_app_v1";' in iface
    assert "export const MAX_TAX_RATE: number = 50;" in iface
    assert "export const SECRET_FACTORY: unknown;" in iface
    assert "initialInvoice," in iface and "InvoiceFormDrawerProps" in iface
    assert "discountPercent?: number," in iface
    assert "taxRate?: number," in iface
    assert "): InvoiceBreakdown;" in iface
    assert "): { invoice: Invoice; warnings: string[] };" in iface
    assert "onWarn: (m: string) => void" in iface
    assert "): { text: string } => ...;" in iface

    for leaked in ("hiddenToken", "hiddenDrawerImpl", "hiddenMath", "hiddenCreate", "hiddenFmt"):
        assert leaked not in iface
