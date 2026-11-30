"""Automatic lifecycle hook installers and runners for Claude Code, Cursor, and Antigravity."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from courtroom.docket import check_checkpoint, check_completion_gate
from courtroom.jury import JuryClient


def _load_json_dict(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def _write_json_dict(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _install_claude_hooks(root: Path, docket_path: str, cmd: str) -> Path:
    settings_path = root / ".claude" / "settings.json"
    data = _load_json_dict(settings_path)
    hooks = data.setdefault("hooks", {})

    pre_cmd = f"{cmd} hook-check --event pre-edit --format claude-code --stdin --docket {docket_path}"
    stop_cmd = f"{cmd} hook-check --event stop --format claude-code --stdin --docket {docket_path}"

    pre_list = list(hooks.get("PreToolUse", []))
    if not any("courtroom" in json.dumps(entry) and "pre-edit" in json.dumps(entry) for entry in pre_list):
        pre_list.append(
            {
                "matcher": "Edit|Write|MultiEdit",
                "hooks": [{"type": "command", "command": pre_cmd}],
            }
        )
    hooks["PreToolUse"] = pre_list

    stop_list = list(hooks.get("Stop", []))
    if not any("courtroom" in json.dumps(entry) and "stop" in json.dumps(entry) for entry in stop_list):
        stop_list.append({"hooks": [{"type": "command", "command": stop_cmd}]})
    hooks["Stop"] = stop_list

    _write_json_dict(settings_path, data)
    return settings_path


def _install_cursor_hooks(root: Path, docket_path: str, cmd: str) -> Path:
    hooks_path = root / ".cursor" / "hooks.json"
    data = _load_json_dict(hooks_path)
    data.setdefault("version", 1)
    hooks = data.setdefault("hooks", {})

    pre_cmd = f"{cmd} hook-check --event pre-edit --format cursor --stdin --docket {docket_path}"
    stop_cmd = f"{cmd} hook-check --event stop --format cursor --stdin --docket {docket_path}"

    before_list = list(hooks.get("beforeFileEdit", []))
    if not any("courtroom" in json.dumps(entry) for entry in before_list):
        before_list.append({"command": pre_cmd})
    hooks["beforeFileEdit"] = before_list

    stop_list = list(hooks.get("onStop", []))
    if not any("courtroom" in json.dumps(entry) for entry in stop_list):
        stop_list.append({"command": stop_cmd})
    hooks["onStop"] = stop_list

    _write_json_dict(hooks_path, data)
    return hooks_path


def _install_antigravity_hooks(root: Path, docket_path: str, cmd: str) -> Path:
    hooks_path = root / ".agents" / "hooks.json"
    data = _load_json_dict(hooks_path)
    pre_cmd = f"{cmd} hook-check --event pre-edit --format antigravity --stdin --docket {docket_path}"
    stop_cmd = f"{cmd} hook-check --event stop --format antigravity --stdin --docket {docket_path}"
    data["courtroom-guard"] = {
        "PreToolUse": [
            {
                "matcher": "edit_file|write_file|replace_file_content|multi_replace_file_content|write_to_file",
                "hooks": [{"type": "command", "command": pre_cmd, "timeout": 10}],
            }
        ],
        "Stop": [
            {
                "type": "command",
                "command": stop_cmd,
                "timeout": 10,
            }
        ],
    }
    _write_json_dict(hooks_path, data)
    return hooks_path


def install_hooks(
    target_dir: str | Path,
    agent: str = "all",
    docket_path: str = ".courtroom_data/docket.json",
    courtroom_cmd: str = "courtroom",
) -> dict[str, Any]:
    """Install idempotent Courtroom anti-drift hooks for Claude Code, Cursor, and/or Antigravity."""
    valid = ("claude-code", "cursor", "antigravity", "all")
    if agent not in valid:
        raise ValueError(f"Unsupported agent '{agent}'. Expected one of {valid}.")

    root = Path(target_dir)
    agents = ["claude-code", "cursor", "antigravity"] if agent == "all" else [agent]
    files: list[str] = []

    for name in agents:
        if name == "claude-code":
            files.append(str(_install_claude_hooks(root, docket_path, courtroom_cmd)))
        elif name == "cursor":
            files.append(str(_install_cursor_hooks(root, docket_path, courtroom_cmd)))
        elif name == "antigravity":
            files.append(str(_install_antigravity_hooks(root, docket_path, courtroom_cmd)))

    return {"installed_agents": agents, "files": files}


def _extract_payload_context(stdin_payload: str | None) -> dict[str, Any]:
    empty: dict[str, Any] = {
        "files": [],
        "cwd": None,
        "continuation_active": False,
        "termination_reason": "",
    }
    if not stdin_payload or not stdin_payload.strip():
        return empty
    try:
        data = json.loads(stdin_payload)
    except json.JSONDecodeError:
        return empty
    if not isinstance(data, dict):
        return empty

    extracted: list[str] = []
    file_keys = ("file_path", "path", "target_file", "Path", "TargetFile", "AbsolutePath", "TargetFilePath")

    tool_input = data.get("tool_input")
    if isinstance(tool_input, dict):
        for key in file_keys:
            if tool_input.get(key):
                extracted.append(str(tool_input[key]))

    tool_call = data.get("toolCall")
    if isinstance(tool_call, dict):
        args = tool_call.get("args")
        if isinstance(args, dict):
            for key in file_keys:
                if args.get(key):
                    extracted.append(str(args[key]))

    for key in file_keys:
        if data.get(key):
            extracted.append(str(data[key]))
    if isinstance(data.get("files"), list):
        extracted.extend(str(f) for f in data["files"] if f)

    cwd: str | None = None
    if data.get("cwd"):
        cwd = str(data["cwd"])
    elif isinstance(data.get("workspacePaths"), list) and data["workspacePaths"]:
        cwd = str(data["workspacePaths"][0])
    elif isinstance(data.get("workspace_roots"), list) and data["workspace_roots"]:
        cwd = str(data["workspace_roots"][0])

    return {
        "files": list(dict.fromkeys(extracted)),
        "cwd": cwd,
        "continuation_active": bool(data.get("continuationActive", False)),
        "termination_reason": str(data.get("terminationReason", "") or ""),
    }


def _extract_files_from_payload(stdin_payload: str | None) -> list[str]:
    return list(_extract_payload_context(stdin_payload)["files"])


def _format_hook_output(
    event: str,
    code: int,
    payload: dict[str, Any],
    output_format: str,
) -> tuple[int, dict[str, Any]]:
    if output_format != "antigravity":
        return code, payload

    if event == "pre-edit":
        if code != 0:
            reasons = payload.get("violations") or [
                (payload.get("jury") or {}).get("reason") or "Blocked by Courtroom pre-edit guard."
            ]
            return 0, {"decision": "deny", "reason": str(reasons[0])}
        return 0, {"decision": "allow"}

    if event == "post-edit":
        return 0, {}

    if event == "stop":
        if code != 0:
            return 0, {
                "decision": "continue",
                "reason": str(payload.get("reason") or "Incomplete approved docket items remain."),
            }
        return 0, {}

    return 0, {}


def run_hook_check(
    event: str,
    docket_path: str | Path,
    file_path: str | None = None,
    action_summary: str = "",
    stdin_payload: str | None = None,
    law_dir: str | Path | None = None,
    jury_backend: str = "none",
    output_format: str = "raw",
    repo_root: str | Path | None = None,
) -> tuple[int, dict[str, Any]]:
    """Execute a hook check for pre-edit, post-edit, or stop events. Returns (exit_code, payload)."""
    ctx = _extract_payload_context(stdin_payload)
    payload_cwd = ctx.get("cwd")

    d_path = Path(docket_path)
    if not d_path.is_absolute() and payload_cwd:
        cwd_path = Path(payload_cwd)
        if cwd_path.is_dir():
            d_path = cwd_path / d_path

    l_path: str | Path | None = law_dir
    if law_dir is not None:
        lp = Path(law_dir)
        if not lp.is_absolute() and payload_cwd:
            cand_l = Path(payload_cwd) / lp
            if cand_l.is_dir():
                l_path = cand_l

    if not d_path.is_file():
        return _format_hook_output(
            event,
            0,
            {"status": "no_active_docket", "action": "pass", "event": event},
            output_format,
        )

    if repo_root is not None:
        eff_root: Path | None = Path(repo_root)
    elif payload_cwd:
        eff_root = Path(payload_cwd)
    elif d_path.parent.name == ".courtroom_data":
        eff_root = d_path.parent.parent
    else:
        eff_root = d_path.parent

    if event == "stop":
        term_reason = str(ctx.get("termination_reason", ""))
        if ctx.get("continuation_active") or term_reason in (
            "USER_CANCELED",
            "ERROR",
            "MAX_INVOCATIONS",
            "MAX_FORCED_INVOCATIONS",
        ):
            return _format_hook_output(
                event,
                0,
                {
                    "event": event,
                    "passed": True,
                    "bypassed": True,
                    "reason": "Allowing stop on continuation/terminal hook condition.",
                },
                output_format,
            )
        res = check_completion_gate(d_path)
        raw_code = 0 if res["passed"] else 2
        return _format_hook_output(event, raw_code, {"event": event, **res}, output_format)

    files = [file_path] if file_path else ctx["files"]
    if event == "pre-edit":
        res = check_checkpoint(
            d_path,
            changed_files=files,
            action_summary=action_summary or "pre-edit hook",
            law_dir=l_path,
            jury=None,
            repo_root=eff_root,
        )
        raw_code = 2 if res["action"] in ("block", "escalate_judge") else 0
        return _format_hook_output(event, raw_code, {"event": event, **res}, output_format)

    if event == "post-edit":
        jury = None if jury_backend == "none" else JuryClient(backend=jury_backend)
        res = check_checkpoint(
            d_path,
            changed_files=files,
            action_summary=action_summary or "post-edit hook",
            law_dir=l_path,
            jury=jury,
            repo_root=eff_root,
        )
        raw_code = 2 if res["action"] in ("block", "escalate_judge") else 0
        return _format_hook_output(event, raw_code, {"event": event, **res}, output_format)

    raise ValueError(f"Unsupported hook event '{event}'. Expected pre-edit, post-edit, or stop.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Install Courtroom anti-drift hooks for AI coding agents.")
    parser.add_argument("--dir", default=".", help="Target repository directory.")
    parser.add_argument(
        "--agent",
        default="all",
        choices=["claude-code", "cursor", "antigravity", "all"],
        help="Agent platform to configure.",
    )
    parser.add_argument("--docket", default=".courtroom_data/docket.json", help="Path to active docket.")
    parser.add_argument("--cmd", default="courtroom", help="Courtroom CLI executable name.")
    args = parser.parse_args(argv)

    res = install_hooks(
        target_dir=args.dir,
        agent=args.agent,
        docket_path=args.docket,
        courtroom_cmd=args.cmd,
    )
    print(json.dumps(res, indent=2))
    return 0


def hook_check_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Courtroom lifecycle hook check.")
    parser.add_argument("--event", required=True, choices=["pre-edit", "post-edit", "stop"])
    parser.add_argument("--docket", default=".courtroom_data/docket.json")
    parser.add_argument("--file", default=None, help="Target file path being edited.")
    parser.add_argument("--action", default="", help="Optional action summary.")
    parser.add_argument("--law-dir", default=None)
    parser.add_argument("--repo-root", default=None)
    parser.add_argument("--jury-provider", default="none", choices=["none", "auto", "mock", "host", "llm", "jev"])
    parser.add_argument(
        "--format",
        dest="output_format",
        default="raw",
        choices=["raw", "antigravity", "claude-code", "cursor"],
        help="Hook stdout/exit protocol format.",
    )
    parser.add_argument(
        "--stdin",
        dest="read_stdin",
        action="store_true",
        help="Read JSON hook payload from stdin (enabled in installed hooks).",
    )
    args = parser.parse_args(argv)

    stdin_text = sys.stdin.read() if args.read_stdin else None
    code, payload = run_hook_check(
        event=args.event,
        docket_path=args.docket,
        file_path=args.file,
        action_summary=args.action,
        stdin_payload=stdin_text,
        law_dir=args.law_dir,
        jury_backend=args.jury_provider,
        output_format=args.output_format,
        repo_root=args.repo_root,
    )
    print(json.dumps(payload, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
