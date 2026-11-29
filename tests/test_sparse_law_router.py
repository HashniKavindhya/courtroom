"""Tests for O(1) MoE-style Sparse Law Router, active-only compaction, and episodic memory."""

from __future__ import annotations

import json
from pathlib import Path

from courtroom.law import (
    assemble_law,
    bump_rulebook_version,
    compact_domain_lessons,
    load_memory_index,
    main as law_main,
    record_court_precedent,
    record_lesson,
    record_owner_decision,
    route_law,
    validate_owner_decisions_append_only,
)


def test_active_only_compaction_preserves_append_only_disk_file(tmp_path: Path) -> None:
    law_dir = tmp_path / "law"
    record_owner_decision(law_dir, "OD-1", "2026-01-01", "Legacy rule to retire.")
    record_owner_decision(law_dir, "OD-2", "2026-02-01", "Modern active rule.", supersedes="OD-1")

    full = assemble_law(law_dir)
    assert "OD-1 [SUPERSEDED]" in full
    assert "OD-2 [ACTIVE]" in full

    compacted = assemble_law(law_dir, active_only=True, include_disabled=False)
    assert "OD-1 [SUPERSEDED]" not in compacted
    assert "Legacy rule to retire." not in compacted
    assert "OD-2 [ACTIVE]" in compacted

    # Disk file remains strictly append-only and passes validator
    disk_text = (law_dir / "owner_decisions.md").read_text(encoding="utf-8")
    assert "OD-1" in disk_text and "OD-2" in disk_text
    assert validate_owner_decisions_append_only(disk_text) == []


def test_moe_sparse_law_router_scales_o1_across_hundreds_of_rules(tmp_path: Path) -> None:
    law_dir = tmp_path / "law"
    record_owner_decision(law_dir, "OD-1", "2026-01-01", "Never break billing invariants.")

    # Seed 120 precedents: 2 global, 3 billing-scoped, 115 unrelated domains
    precedents = [
        {"id": "PREC-GLOBAL-1", "delegation_ref": "OD-1", "holding": "Global invariant A.", "scope": "global", "global": True},
        {"id": "PREC-GLOBAL-2", "delegation_ref": "OD-1", "holding": "Global invariant B.", "scope": "*"},
        {"id": "PREC-BILL-1", "delegation_ref": "OD-1", "holding": "Verify webhook HMAC signatures.", "scope": "src/billing/**"},
        {"id": "PREC-BILL-2", "delegation_ref": "OD-1", "holding": "Preserve idempotency keys on retries.", "scope": "src/billing/webhooks.py"},
        {"id": "PREC-BILL-3", "delegation_ref": "OD-1", "holding": "Never log raw card PANs.", "scope": "src/billing/*"},
    ]
    for i in range(115):
        precedents.append(
            {
                "id": f"PREC-OTHER-{i}",
                "delegation_ref": "OD-1",
                "holding": f"Unrelated subsystem invariant #{i} for warehouse shipping.",
                "scope": f"src/warehouse/mod_{i}/**",
            }
        )
    law_dir.mkdir(parents=True, exist_ok=True)
    (law_dir / "CASE_LAW.json").write_text(json.dumps({"precedents": precedents}), encoding="utf-8")

    # Seed 60 rules: 2 global, 3 billing, 55 unrelated + 1 disabled
    rules = [
        {"id": "R-GLOB-1", "owner": "core", "status": "active", "enabled": True, "scope": "global", "description": "Always check blast radius.", "params": {}},
        {"id": "R-BILL-1", "owner": "billing", "status": "active", "enabled": True, "scope": "src/billing/**", "description": "Verify webhook signature before parsing.", "params": {}},
        {"id": "R-BILL-2", "owner": "billing", "status": "active", "enabled": True, "scope": "src/billing/webhooks.py", "description": "Handle duplicate Stripe events idempotently.", "params": {}},
        {"id": "R-DRAFT-1", "owner": "billing", "status": "proposed", "enabled": False, "scope": "src/billing/**", "description": "Unapproved draft proposal.", "params": {}},
    ]
    for i in range(55):
        rules.append(
            {
                "id": f"R-SHIP-{i}",
                "owner": "shipping",
                "status": "active",
                "enabled": True,
                "scope": f"src/shipping/carrier_{i}/**",
                "description": f"Unrelated shipping label rule #{i}.",
                "params": {},
            }
        )
    bump_rulebook_version(law_dir, "1.0.0", "Seeded large rulebook", rule_updates=rules)

    record_lesson(law_dir, "LES-BILL-1", "src/billing/**", "Remember to preserve webhook raw body before JSON parse.")
    record_lesson(law_dir, "LES-SHIP-1", "src/shipping/**", "Shipping carrier retry backoff is 5s.")

    full_text = assemble_law(law_dir)
    routed = route_law(
        law_dir,
        changed_files=["src/billing/webhooks.py"],
        query="webhook signature idempotency",
        top_k=4,
    )

    assert "PREC-GLOBAL-1" in routed["selected_precedent_ids"]
    assert "PREC-GLOBAL-2" in routed["selected_precedent_ids"]
    assert "PREC-BILL-1" in routed["selected_precedent_ids"]
    assert "PREC-BILL-2" in routed["selected_precedent_ids"]
    assert "R-GLOB-1" in routed["selected_rule_ids"]
    assert "R-BILL-1" in routed["selected_rule_ids"]
    assert "R-BILL-2" in routed["selected_rule_ids"]
    assert "R-DRAFT-1" not in routed["law_text"]
    assert "LES-BILL-1" in routed["selected_lesson_ids"]

    # Global prefix appears before domain-specific entries
    assert routed["law_text"].index("PREC-GLOBAL-1") < routed["law_text"].index("PREC-BILL-1")
    assert routed["omitted_precedent_count"] >= 110
    assert routed["omitted_rule_count"] >= 50
    assert len(routed["law_text"]) < len(full_text) / 3

    # Hard max_chars cap stays strictly O(1)
    capped = route_law(law_dir, changed_files=["src/billing/webhooks.py"], query="webhook", max_chars=450)
    assert len(capped["law_text"]) <= 450


def test_episodic_memory_dedup_and_compaction(tmp_path: Path, capsys) -> None:
    law_dir = tmp_path / "law"
    record_lesson(law_dir, "L1", "frontend", "Preserve savedCardId field on checkout submit.", max_per_scope=3)
    # Duplicate normalized summary in same scope should be deduplicated
    record_lesson(law_dir, "L2", "frontend", "preserve   savedCardId field on checkout submit!", max_per_scope=3)
    assert len(load_memory_index(law_dir)) == 1

    for idx in range(3, 8):
        record_lesson(law_dir, f"L{idx}", "frontend", f"Unique frontend lesson number {idx}.", max_per_scope=3)

    lessons = load_memory_index(law_dir)
    assert len(lessons) == 3
    assert [l["id"] for l in lessons] == ["L5", "L6", "L7"]

    # Direct compaction check when oversized file exists
    raw_many = [{"id": f"X{i}", "scope": "api", "summary": f"API rule {i}"} for i in range(12)]
    (law_dir / "MEMORY_INDEX.json").write_text(json.dumps({"lessons": raw_many}), encoding="utf-8")
    stats = compact_domain_lessons(law_dir, max_per_scope=4)
    assert stats["before_count"] == 12
    assert stats["after_count"] == 4
    assert stats["removed_count"] == 8

    record_owner_decision(law_dir, "OD-1", "2026-01-01", "Check CLI route.")
    rc = law_main(["--law-dir", str(law_dir), "--route", "--changed-files", "src/api/routes.py"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert "law_text" in out
