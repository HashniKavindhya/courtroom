"""Anti-Drift Task Docket, O(1) Rolling Context Packet, and Retry Circuit Breaker."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from courtroom.jury import JuryClient
from courtroom.law import route_law
from courtroom.markdown_compiler import compile_plan_file
from courtroom.paths import normalize_rel_path
from courtroom.replay_gate import check_blast_radius
from courtroom.schemas import validate_schema

MAX_RECENT_EVENTS = 5
DEFAULT_MAX_PACKET_CHARS = 6000


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_docket(docket_path: str | Path) -> dict[str, Any]:
    """Load and validate a Task Docket JSON file."""
    path = Path(docket_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    return validate_schema(data, "docket")


def save_docket(docket_path: str | Path, docket: dict[str, Any]) -> dict[str, Any]:
    """Trim recent_events to MAX_RECENT_EVENTS, validate, and save docket JSON."""
    payload = dict(docket)
    events = list(payload.get("recent_events", []))
    if len(events) > MAX_RECENT_EVENTS:
        payload["recent_events"] = events[-MAX_RECENT_EVENTS:]
    validated = validate_schema(payload, "docket")
    path = Path(docket_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(validated, indent=2) + "\n", encoding="utf-8")
    return validated


def create_docket_from_plan(
    plan_path: str | Path,
    docket_path: str | Path,
    verdict_path: str | Path | None = None,
    max_retries: int = 3,
) -> dict[str, Any]:
    """Initialize an active Task Docket from an approved PLAN-NNN artifact."""
    plan = compile_plan_file(plan_path)
    if verdict_path is not None:
        v_data = json.loads(Path(verdict_path).read_text(encoding="utf-8"))
        if v_data.get("overall") == "rejected":
            raise ValueError("Cannot create active docket from a rejected verdict.")

    br = plan.get("blast_radius") or {}
    items = [
        {
            "item_id": str(it["id"]),
            "title": str(it["title"]),
            "status": "pending",
            "summary": "",
            "evidence_ids": list(it.get("evidence_ids", [])),
            "retry_count": 0,
        }
        for it in plan.get("items", [])
    ]
    docket_data = {
        "plan_id": str(plan["plan_id"]),
        "mode": str(plan.get("mode", "software")),
        "goal": str(plan["goal"]),
        "status": "active",
        "allowed_files": list(br.get("allowed_files", [])),
        "forbidden_files": list(br.get("forbidden_files", [])),
        "items": items,
        "max_retries": int(max_retries),
        "consecutive_failures": 0,
        "halt_reason": None,
        "completed_summaries": [],
        "recent_events": [
            {
                "timestamp": _now_iso(),
                "action": "docket_created",
                "files": [],
                "result": "pass",
                "reason": f"Docket initialized for {plan['plan_id']} with {len(items)} item(s).",
            }
        ],
    }
    return save_docket(docket_path, docket_data)


def _fold_summary(item_id: str, title: str, summary: str) -> str:
    clean = " ".join((summary or title).split())
    line = f"{item_id}: {clean}"
    return line[:137] + "..." if len(line) > 140 else line


def record_step_progress(
    docket_path: str | Path,
    item_id: str,
    status: str,
    summary: str = "",
    evidence_ids: list[str] | None = None,
    failed: bool = False,
) -> dict[str, Any]:
    """Update a docket item, fold completed summaries, and enforce retry circuit breaker."""
    docket = load_docket(docket_path)
    target_item: dict[str, Any] | None = None
    for item in docket["items"]:
        if item["item_id"] == item_id:
            target_item = item
            break
    if target_item is None:
        raise KeyError(f"Unknown docket item_id '{item_id}' in {docket_path}.")

    target_item["status"] = status
    if summary:
        target_item["summary"] = summary
    if evidence_ids is not None:
        merged = list(dict.fromkeys([*target_item.get("evidence_ids", []), *evidence_ids]))
        target_item["evidence_ids"] = merged

    max_retries = int(docket.get("max_retries", 3))
    if failed:
        target_item["retry_count"] = int(target_item.get("retry_count", 0)) + 1
        docket["consecutive_failures"] = int(docket.get("consecutive_failures", 0)) + 1
        event_result = "warn"
        event_reason = (
            f"Failure on {item_id} (consecutive={docket['consecutive_failures']}/{max_retries})."
        )
        if (
            docket["consecutive_failures"] >= max_retries
            or target_item["retry_count"] >= max_retries
        ):
            docket["status"] = "halted"
            docket["halt_reason"] = (
                f"Circuit breaker tripped after {docket['consecutive_failures']} consecutive failure(s) "
                f"on {item_id}. Escalate or re-plan."
            )
            event_result = "block"
            event_reason = docket["halt_reason"]
    else:
        docket["consecutive_failures"] = 0
        event_result = "pass"
        event_reason = f"Updated {item_id} -> {status}."
        if status in ("verified", "done"):
            folded = _fold_summary(item_id, target_item["title"], summary or target_item.get("summary", ""))
            existing = [
                s for s in docket.get("completed_summaries", []) if not s.startswith(f"{item_id}:")
            ]
            existing.append(folded)
            docket["completed_summaries"] = existing

        if all(it["status"] in ("verified", "done") for it in docket["items"]):
            docket["status"] = "completed"
            docket["halt_reason"] = None
        elif docket["status"] == "halted":
            docket["status"] = "active"
            docket["halt_reason"] = None

    events = list(docket.get("recent_events", []))
    events.append(
        {
            "timestamp": _now_iso(),
            "action": f"progress:{item_id}",
            "files": [],
            "result": event_result,
            "reason": event_reason,
        }
    )
    docket["recent_events"] = events[-MAX_RECENT_EVENTS:]
    return save_docket(docket_path, docket)


def build_compact_context_packet(
    docket: dict[str, Any],
    changed_files: list[str],
    action_summary: str,
    diff_text: str = "",
    routed_law_text: str = "",
    max_chars: int = DEFAULT_MAX_PACKET_CHARS,
) -> dict[str, Any]:
    """Assemble an O(1)-bounded context packet without growing raw chat transcripts."""
    active_items = [
        {"item_id": it["item_id"], "title": it["title"], "status": it["status"]}
        for it in docket.get("items", [])
        if it.get("status") not in ("verified", "done")
    ]
    packet: dict[str, Any] = {
        "plan_id": docket.get("plan_id"),
        "mode": docket.get("mode", "software"),
        "goal": str(docket.get("goal", ""))[:300],
        "consecutive_failures": int(docket.get("consecutive_failures", 0)),
        "active_items": active_items[:6],
        "completed_summaries": list(docket.get("completed_summaries", []))[-6:],
        "recent_events": list(docket.get("recent_events", []))[-MAX_RECENT_EVENTS:],
        "changed_files": list(changed_files)[:20],
        "action_summary": str(action_summary)[:400],
        "diff_excerpt": str(diff_text)[:1500],
        "routed_law": str(routed_law_text)[:2200],
    }
    serialized = json.dumps(packet)
    if max_chars > 0 and len(serialized) > max_chars:
        overage = len(serialized) - max_chars
        if packet["routed_law"]:
            trim_law = min(len(packet["routed_law"]), overage + 64)
            packet["routed_law"] = packet["routed_law"][: max(0, len(packet["routed_law"]) - trim_law)]
        serialized = json.dumps(packet)
    if max_chars > 0 and len(serialized) > max_chars:
        overage = len(serialized) - max_chars
        if packet["diff_excerpt"]:
            trim_diff = min(len(packet["diff_excerpt"]), overage + 64)
            packet["diff_excerpt"] = packet["diff_excerpt"][: max(0, len(packet["diff_excerpt"]) - trim_diff)]
    return packet


def _next_open_item(docket: dict[str, Any]) -> dict[str, Any] | None:
    for item in docket.get("items", []):
        if item.get("status") not in ("verified", "done"):
            return {"item_id": item["item_id"], "title": item["title"], "status": item["status"]}
    return None


def check_checkpoint(
    docket_path: str | Path,
    changed_files: list[str],
    action_summary: str = "",
    law_dir: str | Path | None = None,
    jury: JuryClient | None = None,
    diff_text: str = "",
    max_packet_chars: int = DEFAULT_MAX_PACKET_CHARS,
    repo_root: str | Path | None = None,
) -> dict[str, Any]:
    """Run Layer-0 deterministic gates ($0.00) then optional Layer-1 Jury anti-drift check."""
    docket = load_docket(docket_path)
    next_item = _next_open_item(docket)
    norm_changed = [normalize_rel_path(f, repo_root=repo_root) for f in changed_files if f]

    if docket.get("status") == "halted":
        reason = docket.get("halt_reason") or "Docket halted by retry circuit breaker."
        return {
            "action": "block",
            "layer": "system_0_circuit_breaker",
            "violations": [reason],
            "next_open_item": next_item,
            "cost_usd": 0.0,
            "packet_chars": 0,
            "jury": None,
        }

    pseudo_plan = {
        "blast_radius": {
            "allowed_files": docket.get("allowed_files", []),
            "forbidden_files": docket.get("forbidden_files", []),
        }
    }
    violations = check_blast_radius(pseudo_plan, norm_changed, repo_root=repo_root)
    if violations:
        events = list(docket.get("recent_events", []))
        events.append(
            {
                "timestamp": _now_iso(),
                "action": "checkpoint:blast_radius",
                "files": norm_changed,
                "result": "block",
                "reason": violations[0],
            }
        )
        docket["recent_events"] = events[-MAX_RECENT_EVENTS:]
        save_docket(docket_path, docket)
        return {
            "action": "block",
            "layer": "system_0_blast_radius",
            "violations": violations,
            "next_open_item": next_item,
            "cost_usd": 0.0,
            "packet_chars": 0,
            "jury": None,
        }

    if jury is None:
        events = list(docket.get("recent_events", []))
        events.append(
            {
                "timestamp": _now_iso(),
                "action": "checkpoint:layer_0",
                "files": norm_changed,
                "result": "pass",
                "reason": "Blast-radius & circuit-breaker check passed ($0.00).",
            }
        )
        docket["recent_events"] = events[-MAX_RECENT_EVENTS:]
        save_docket(docket_path, docket)
        return {
            "action": "pass",
            "layer": "system_0_blast_radius",
            "violations": [],
            "next_open_item": next_item,
            "cost_usd": 0.0,
            "packet_chars": 0,
            "jury": None,
        }

    routed_law_text = ""
    if law_dir is not None and Path(law_dir).is_dir():
        routed = route_law(
            law_dir,
            changed_files=norm_changed,
            query=action_summary,
            active_only=True,
            include_disabled=False,
        )
        routed_law_text = routed["law_text"]

    packet = build_compact_context_packet(
        docket=docket,
        changed_files=norm_changed,
        action_summary=action_summary or "Checkpoint review",
        diff_text=diff_text,
        routed_law_text=routed_law_text,
        max_chars=max_packet_chars,
    )
    packet_chars = len(json.dumps(packet))

    spend_before = jury.client.current_spend() if hasattr(jury, "client") else 0.0
    decision = jury.evaluate_drift(packet)
    spend_after = jury.client.current_spend() if hasattr(jury, "client") else 0.0
    cost = round(max(0.0, spend_after - spend_before), 6)

    ev_res = "pass" if decision["action"] == "pass" else ("warn" if decision["action"] == "warn" else "block")
    events = list(docket.get("recent_events", []))
    events.append(
        {
            "timestamp": _now_iso(),
            "action": "checkpoint:jury",
            "files": norm_changed,
            "result": ev_res,
            "reason": decision["reason"],
        }
    )
    docket["recent_events"] = events[-MAX_RECENT_EVENTS:]
    save_docket(docket_path, docket)

    return {
        "action": decision["action"],
        "layer": "system_1_jury",
        "violations": [],
        "jury": decision,
        "next_open_item": next_item,
        "packet_chars": packet_chars,
        "cost_usd": cost,
    }


def check_completion_gate(docket_path: str | Path) -> dict[str, Any]:
    """Verify all approved docket items are verified/done and docket is not halted."""
    docket = load_docket(docket_path)
    open_items = [
        {"item_id": it["item_id"], "title": it["title"], "status": it["status"]}
        for it in docket.get("items", [])
        if it.get("status") not in ("verified", "done")
    ]
    halted = docket.get("status") == "halted"
    halt_reason = docket.get("halt_reason")
    passed = (not halted) and (len(open_items) == 0)

    if halted:
        reason = halt_reason or "Docket halted by circuit breaker."
    elif open_items:
        ids = ", ".join(it["item_id"] for it in open_items)
        reason = f"Incomplete approved items remain on docket: {ids}."
    else:
        reason = f"All {len(docket.get('items', []))} approved docket item(s) verified/done."

    return {
        "passed": passed,
        "status": docket.get("status"),
        "open_items": open_items,
        "halted": halted,
        "halt_reason": halt_reason,
        "reason": reason,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Courtroom Anti-Drift Task Docket CLI.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_create = sub.add_parser("create", help="Create docket.json from a PLAN-NNN file.")
    p_create.add_argument("--plan", required=True)
    p_create.add_argument("--out", default=".courtroom_data/docket.json")
    p_create.add_argument("--verdict", default=None)
    p_create.add_argument("--max-retries", type=int, default=3)

    p_prog = sub.add_parser("progress", help="Update item status or record a failure.")
    p_prog.add_argument("--docket", default=".courtroom_data/docket.json")
    p_prog.add_argument("--item", required=True)
    p_prog.add_argument("--status", required=True, choices=["pending", "in_progress", "verified", "done"])
    p_prog.add_argument("--summary", default="")
    p_prog.add_argument("--evidence", nargs="*", default=None)
    p_prog.add_argument("--failed", action="store_true")

    p_chk = sub.add_parser("checkpoint", help="Run Layer-0 + optional System-1 Jury checkpoint.")
    p_chk.add_argument("--docket", default=".courtroom_data/docket.json")
    p_chk.add_argument("--files", nargs="*", default=[])
    p_chk.add_argument("--action", default="")
    p_chk.add_argument("--law-dir", default=None)
    p_chk.add_argument("--jury-provider", default="none", choices=["none", "auto", "mock", "host", "llm", "jev"])

    p_comp = sub.add_parser("complete-check", help="Verify all approved items on docket are finished.")
    p_comp.add_argument("--docket", default=".courtroom_data/docket.json")

    p_show = sub.add_parser("show", help="Print current docket JSON.")
    p_show.add_argument("--docket", default=".courtroom_data/docket.json")

    args = parser.parse_args(argv)
    if args.cmd == "create":
        res = create_docket_from_plan(
            args.plan, args.out, verdict_path=args.verdict, max_retries=args.max_retries
        )
        print(json.dumps(res, indent=2))
        return 0
    if args.cmd == "progress":
        res = record_step_progress(
            args.docket,
            item_id=args.item,
            status=args.status,
            summary=args.summary,
            evidence_ids=args.evidence,
            failed=args.failed,
        )
        print(json.dumps(res, indent=2))
        return 0 if res["status"] != "halted" else 2
    if args.cmd == "checkpoint":
        jury_client = None if args.jury_provider == "none" else JuryClient(backend=args.jury_provider)
        res = check_checkpoint(
            args.docket,
            changed_files=args.files,
            action_summary=args.action,
            law_dir=args.law_dir,
            jury=jury_client,
        )
        print(json.dumps(res, indent=2))
        return 0 if res["action"] in ("pass", "warn") else 2
    if args.cmd == "complete-check":
        res = check_completion_gate(args.docket)
        print(json.dumps(res, indent=2))
        return 0 if res["passed"] else 2

    res = load_docket(args.docket)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
