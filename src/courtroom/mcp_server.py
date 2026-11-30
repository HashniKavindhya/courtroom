"""Zero-dependency stdio JSON-RPC MCP server exposing Courtroom tools."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable

from courtroom.blind_test import run_blind_test
from courtroom.closing import run_closing_hearing
from courtroom.contract import check_contract, create_contract
from courtroom.court import run_court_round
from courtroom.docket import check_checkpoint, check_completion_gate
from courtroom.evidence import verify_exhibit
from courtroom.jury import JuryClient
from courtroom.law import assemble_law, route_law
from courtroom.opus_client import CourtClient, resolve_provider_and_model
from courtroom.plan_court import challenge, judge
from courtroom.replay_gate import run_replay_gate
from courtroom.review_diff import review_diff

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "court_verify_evidence",
        "description": "Bailiff deterministic verification for verbatim quotes, AST citations, or command exhibits.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "exhibit": {"type": "object"},
                "repo_root": {"type": "string"},
                "source_lookup": {"type": "object"},
                "require_receipt": {"type": "boolean"},
            },
            "required": ["exhibit"],
        },
    },
    {
        "name": "court_assemble_law",
        "description": "Assemble hierarchical Parts 0-3 Law (Owner Decisions, Case Law, ENABLED Rules, Conventions).",
        "inputSchema": {
            "type": "object",
            "properties": {"law_dir": {"type": "string"}},
            "required": ["law_dir"],
        },
    },
    {
        "name": "court_challenge",
        "description": "Step 1: Challenge a plan (.json/.md/.yaml) with Prosecutor and Public Defender.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan_path": {"type": "string"},
                "law_dir": {"type": "string"},
                "repo_root": {"type": "string"},
                "out_path": {"type": "string"},
                "full_law": {"type": "boolean"},
                "budget_usd": {"type": "number"},
                "provider": {"type": "string"},
                "model": {"type": "string"},
                "ledger_path": {"type": "string"},
                "cache_dir": {"type": "string"},
            },
            "required": ["plan_path", "law_dir"],
        },
    },
    {
        "name": "court_judge",
        "description": "Step 1: Judge a plan against challenges and rebuttals, enforcing Bailiff gates and auto-creating docket.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan_path": {"type": "string"},
                "rebuttal_path": {"type": "string"},
                "challenge_path": {"type": "string"},
                "law_dir": {"type": "string"},
                "repo_root": {"type": "string"},
                "docket_path": {"type": "string"},
                "out_path": {"type": "string"},
                "full_law": {"type": "boolean"},
                "budget_usd": {"type": "number"},
                "provider": {"type": "string"},
                "model": {"type": "string"},
                "ledger_path": {"type": "string"},
                "cache_dir": {"type": "string"},
            },
            "required": ["plan_path", "rebuttal_path", "challenge_path", "law_dir"],
        },
    },
    {
        "name": "court_replay_gate",
        "description": "Step 3a: Zero-cost replay gate and blast-radius boundary verification.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "baseline_path": {"type": "string"},
                "candidate_path": {"type": "string"},
                "expectations": {"type": "array", "items": {"type": "string"}},
                "plan_path": {"type": "string"},
                "changed_files": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["baseline_path", "candidate_path"],
        },
    },
    {
        "name": "court_trial_round",
        "description": "Step 3c: Run evaluation trials across sample artifacts with Bailiff fact-checking.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ours_path": {"type": "string"},
                "manifest_path": {"type": "string"},
                "law_dir": {"type": "string"},
                "out_dir": {"type": "string"},
                "reuse_b_dir": {"type": "string"},
                "previous_round_dir": {"type": "string"},
                "appeals_path": {"type": "string"},
                "mode": {"type": "string"},
                "budget_usd": {"type": "number"},
                "provider": {"type": "string"},
                "model": {"type": "string"},
                "ledger_path": {"type": "string"},
                "cache_dir": {"type": "string"},
            },
            "required": ["ours_path", "manifest_path", "law_dir", "out_dir"],
        },
    },
    {
        "name": "court_closing",
        "description": "Step 4: Run closing hearing over grouped round losses.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "round_dir": {"type": "string"},
                "brief_path": {"type": "string"},
                "law_dir": {"type": "string"},
                "tracker_path": {"type": "string"},
                "budget_usd": {"type": "number"},
                "provider": {"type": "string"},
                "model": {"type": "string"},
                "ledger_path": {"type": "string"},
                "cache_dir": {"type": "string"},
            },
            "required": ["round_dir", "brief_path", "law_dir"],
        },
    },
    {
        "name": "court_route_law",
        "description": "MoE-style sparse law router returning active, scoped Top-K Law and episodic lessons under an O(1) budget.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "law_dir": {"type": "string"},
                "changed_files": {"type": "array", "items": {"type": "string"}},
                "query": {"type": "string"},
                "top_k": {"type": "integer"},
                "active_only": {"type": "boolean"},
                "include_disabled": {"type": "boolean"},
                "max_chars": {"type": "integer"},
            },
            "required": ["law_dir"],
        },
    },
    {
        "name": "court_docket_checkpoint",
        "description": "Anti-drift Task Docket checkpoint (Layer-0 blast radius & circuit breaker, optional System-1 Jury, or completion gate).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "docket_path": {"type": "string"},
                "changed_files": {"type": "array", "items": {"type": "string"}},
                "action_summary": {"type": "string"},
                "law_dir": {"type": "string"},
                "jury_backend": {"type": "string"},
                "diff_text": {"type": "string"},
                "check_completion": {"type": "boolean"},
            },
            "required": ["docket_path"],
        },
    },
    {
        "name": "court_jury_evaluate",
        "description": "Run System-1 Jury drift check (auto-selects zero-key Host, single-key LLM, opt-in Jev, or mock).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "packet": {"type": "object"},
                "backend": {"type": "string"},
                "on_track_threshold": {"type": "number"},
                "scope_creep_threshold": {"type": "number"},
                "budget_usd": {"type": "number"},
            },
            "required": ["packet"],
        },
    },
    {
        "name": "court_review_diff",
        "description": "Zero-setup adversarial review of a unified diff or uncommitted git changes.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "diff_text": {"type": "string"},
                "diff_file": {"type": "string"},
                "repo_root": {"type": "string"},
                "staged": {"type": "boolean"},
                "law_dir": {"type": "string"},
                "plan_path": {"type": "string"},
                "docket_path": {"type": "string"},
                "jury_backend": {"type": "string"},
                "provider": {"type": "string"},
                "model": {"type": "string"},
                "deep": {"type": "boolean"},
                "include_governance": {"type": "boolean"},
                "budget_usd": {"type": "number"},
            },
        },
    },
    {
        "name": "court_blind_test",
        "description": "Software-mode Blind Spec-to-Test runner (prepare isolated interface packet, generate black-box tests, or verify with Bailiff receipt).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["prepare", "generate", "verify"]},
                "spec_path": {"type": "string"},
                "interface_files": {"type": "array", "items": {"type": "string"}},
                "law_dir": {"type": "string"},
                "repo_root": {"type": "string"},
                "acceptance_criteria": {"type": "array", "items": {"type": "string"}},
                "test_command": {"type": "string"},
                "write_test_path": {"type": "string"},
                "provider": {"type": "string"},
                "model": {"type": "string"},
                "budget_usd": {"type": "number"},
            },
            "required": ["action"],
        },
    },
    {
        "name": "court_contract",
        "description": "Tier-1 lightweight brownfield contract governance (create contract.yaml + docket.json or verify git diff).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["create", "check"]},
                "goal": {"type": "string"},
                "allowed_files": {"type": "array", "items": {"type": "string"}},
                "forbidden_files": {"type": "array", "items": {"type": "string"}},
                "criteria": {"type": "array", "items": {"type": "string"}},
                "contract_path": {"type": "string"},
                "docket_path": {"type": "string"},
                "repo_root": {"type": "string"},
                "staged": {"type": "boolean"},
            },
            "required": ["action"],
        },
    },
]


def _make_client(
    args: dict[str, Any],
    sampling_fn: Callable[[str, str, str], Any] | None = None,
) -> CourtClient:
    prov, mod = resolve_provider_and_model(
        requested_provider=str(args.get("provider", "auto")),
        requested_model=str(args["model"]) if args.get("model") else None,
        role_tier="judge",
    )
    return CourtClient(
        ledger_path=args.get("ledger_path", ".courtroom_data/ledger.json"),
        cache_dir=args.get("cache_dir", ".courtroom_data/cache"),
        budget_usd=float(args.get("budget_usd", 5.0)),
        model=mod,
        provider=prov,
        sampling_fn=sampling_fn,
    )


def dispatch_tool(
    name: str,
    args: dict[str, Any],
    sampling_fn: Callable[[str, str, str], Any] | None = None,
) -> Any:
    """Execute a registered MCP courtroom tool by name."""
    if name == "court_verify_evidence":
        repo_root = Path(args["repo_root"]) if args.get("repo_root") else None
        return verify_exhibit(
            args["exhibit"],
            repo_root=repo_root,
            source_lookup=args.get("source_lookup"),
            require_receipt=bool(args.get("require_receipt", False)),
        )
    if name == "court_assemble_law":
        return {"law": assemble_law(args["law_dir"])}
    if name == "court_challenge":
        return challenge(
            plan_path=args["plan_path"],
            law_dir=args["law_dir"],
            client=_make_client(args, sampling_fn=sampling_fn),
            out_path=args.get("out_path"),
            repo_root=args.get("repo_root"),
            full_law=bool(args.get("full_law", False)),
        )
    if name == "court_judge":
        return judge(
            plan_path=args["plan_path"],
            rebuttal_path=args["rebuttal_path"],
            challenge_path=args["challenge_path"],
            law_dir=args["law_dir"],
            client=_make_client(args, sampling_fn=sampling_fn),
            out_path=args.get("out_path"),
            repo_root=args.get("repo_root"),
            docket_path=args.get("docket_path"),
            full_law=bool(args.get("full_law", False)),
        )
    if name == "court_replay_gate":
        return run_replay_gate(
            baseline_path=args["baseline_path"],
            candidate_path=args["candidate_path"],
            expectations=args.get("expectations"),
            plan_path=args.get("plan_path"),
            changed_files=args.get("changed_files"),
        )
    if name == "court_trial_round":
        return run_court_round(
            ours_path=args["ours_path"],
            manifest_path=args["manifest_path"],
            law_dir=args["law_dir"],
            out_dir=args["out_dir"],
            client=_make_client(args, sampling_fn=sampling_fn),
            reuse_b_dir=args.get("reuse_b_dir"),
            previous_round_dir=args.get("previous_round_dir"),
            appeals_path=args.get("appeals_path"),
            mode=args.get("mode", "pipeline"),
        )
    if name == "court_closing":
        return run_closing_hearing(
            round_dir=args["round_dir"],
            brief_path=args["brief_path"],
            law_dir=args["law_dir"],
            client=_make_client(args, sampling_fn=sampling_fn),
            tracker_path=args.get("tracker_path"),
        )
    if name == "court_route_law":
        return route_law(
            law_dir=args["law_dir"],
            changed_files=args.get("changed_files"),
            query=args.get("query"),
            top_k=int(args.get("top_k", 6)),
            active_only=bool(args.get("active_only", True)),
            include_disabled=bool(args.get("include_disabled", False)),
            max_chars=int(args.get("max_chars", 8000)),
        )
    if name == "court_docket_checkpoint":
        if args.get("check_completion"):
            return check_completion_gate(args["docket_path"])
        jury_backend = str(args.get("jury_backend", "none"))
        jury_client = None if jury_backend == "none" else JuryClient(backend=jury_backend)
        return check_checkpoint(
            docket_path=args["docket_path"],
            changed_files=list(args.get("changed_files") or []),
            action_summary=str(args.get("action_summary", "")),
            law_dir=args.get("law_dir"),
            jury=jury_client,
            diff_text=str(args.get("diff_text", "")),
        )
    if name == "court_jury_evaluate":
        jury_client = JuryClient(
            backend=str(args.get("backend", "auto")),
            budget_usd=float(args.get("budget_usd", 2.0)),
        )
        return jury_client.evaluate_drift(
            packet=dict(args["packet"]),
            on_track_threshold=float(args.get("on_track_threshold", 0.70)),
            scope_creep_threshold=float(args.get("scope_creep_threshold", 0.65)),
        )
    if name == "court_review_diff":
        return review_diff(
            diff_text=args.get("diff_text"),
            diff_file=args.get("diff_file"),
            repo_root=args.get("repo_root", "."),
            staged=bool(args.get("staged", False)),
            law_dir=args.get("law_dir"),
            plan_path=args.get("plan_path"),
            docket_path=args.get("docket_path"),
            jury_backend=str(args.get("jury_backend", "auto")),
            provider=str(args.get("provider", "auto")),
            model=args.get("model"),
            deep=bool(args.get("deep", False)),
            include_governance=bool(args.get("include_governance", False)),
            budget_usd=float(args.get("budget_usd", 1.0)),
        )
    if name == "court_blind_test":
        return run_blind_test(
            action=str(args["action"]),
            spec_path=args.get("spec_path"),
            interface_files=args.get("interface_files"),
            law_dir=args.get("law_dir"),
            repo_root=args.get("repo_root", "."),
            acceptance_criteria=args.get("acceptance_criteria"),
            test_command=args.get("test_command"),
            write_test_path=args.get("write_test_path"),
            provider=str(args.get("provider", "auto")),
            model=args.get("model"),
            budget_usd=float(args.get("budget_usd", 2.0)),
        )
    if name == "court_contract":
        act = str(args["action"])
        if act == "create":
            return create_contract(
                goal=str(args.get("goal", "")),
                allowed_files=list(args.get("allowed_files") or []),
                forbidden_files=list(args.get("forbidden_files") or []),
                criteria=list(args.get("criteria") or []),
                contract_path=args.get("contract_path", ".courtroom_data/contract.yaml"),
                docket_path=args.get("docket_path", ".courtroom_data/docket.json"),
            )
        if act == "check":
            return check_contract(
                contract_path=args.get("contract_path", ".courtroom_data/contract.yaml"),
                repo_root=args.get("repo_root", "."),
                docket_path=args.get("docket_path", ".courtroom_data/docket.json"),
                staged=bool(args.get("staged", False)),
            )
        raise ValueError(f"Unsupported court_contract action '{act}'. Expected 'create' or 'check'.")
    raise KeyError(f"Unknown MCP tool: '{name}'")


def handle_request(
    request: dict[str, Any],
    sampling_fn: Callable[[str, str, str], Any] | None = None,
) -> dict[str, Any] | None:
    """Process a single JSON-RPC 2.0 MCP message and return response dict (or None for notifications)."""
    req_id = request.get("id")
    method = request.get("method", "")
    params = request.get("params") or {}

    if method == "notifications/initialized":
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "agent-courtroom", "version": "0.3.0"},
            },
        }

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"tools": MCP_TOOLS},
        }

    if method == "tools/call":
        tool_name = params.get("name", "")
        tool_args = params.get("arguments") or {}
        try:
            output = dispatch_tool(tool_name, tool_args, sampling_fn=sampling_fn)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(output, indent=2)}],
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"Error: {exc}"}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_stdio() -> int:
    """Run line-delimited JSON-RPC MCP server on stdin/stdout with optional sampling support."""
    client_supports_sampling = False
    sampling_seq = 0

    def _stdio_sampling(role: str, system_prompt: str, user_prompt: str) -> str:
        nonlocal sampling_seq
        sampling_seq += 1
        rpc_id = f"courtroom-sample-{sampling_seq}"
        req_msg = {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "method": "sampling/createMessage",
            "params": {
                "systemPrompt": system_prompt,
                "messages": [{"role": "user", "content": {"type": "text", "text": user_prompt}}],
                "maxTokens": 2048,
                "temperature": 0.0,
            },
        }
        sys.stdout.write(json.dumps(req_msg) + "\n")
        sys.stdout.flush()
        for resp_line in sys.stdin:
            stripped = resp_line.strip()
            if not stripped:
                continue
            msg = json.loads(stripped)
            if msg.get("id") == rpc_id:
                if "error" in msg:
                    raise RuntimeError(f"MCP sampling error: {msg['error']}")
                content = (msg.get("result") or {}).get("content")
                if isinstance(content, dict):
                    return str(content.get("text", "{}"))
                if isinstance(content, list):
                    return "".join(str(c.get("text", "")) for c in content if isinstance(c, dict))
                return str(content or "{}")
        raise RuntimeError("EOF while waiting for MCP sampling response.")

    for line in sys.stdin:
        stripped = line.strip()
        if not stripped:
            continue
        req = json.loads(stripped)
        if req.get("method") == "initialize":
            caps = (req.get("params") or {}).get("capabilities") or {}
            client_supports_sampling = (
                "sampling" in caps
                and caps.get("sampling") is not None
                and caps.get("sampling") is not False
            )
        resp = handle_request(
            req,
            sampling_fn=(_stdio_sampling if client_supports_sampling else None),
        )
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0


def main(argv: list[str] | None = None) -> int:
    return serve_stdio()


if __name__ == "__main__":
    raise SystemExit(main())
