"""The Bailiff: deterministic forensic verification for quotes, AST symbols, and exhibits."""

from __future__ import annotations

import ast
from datetime import datetime, timezone
import hashlib
import html
import json
import re
import subprocess
from pathlib import Path
from typing import Any

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_LINE_RANGE_RE = re.compile(r"^L(\d+)(?:-L?(\d+))?$")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_JS_TS_SUFFIXES = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}


def normalize_whitespace(text: str, strip_html: bool = True) -> str:
    """Optionally strip HTML tags, unescape entities, and collapse whitespace."""
    cleaned = text
    if strip_html:
        cleaned = _TAG_RE.sub(" ", cleaned)
        cleaned = html.unescape(cleaned)
    return _WS_RE.sub(" ", cleaned).strip()


def verify_quote(quote: str, source_text: str, strip_html: bool = True) -> dict[str, Any]:
    """Verify whether quote appears verbatim in source_text after normalization."""
    norm_quote = normalize_whitespace(quote, strip_html=strip_html)
    if len(norm_quote) < 4:
        return {
            "status": "UNVERIFIED",
            "quote": quote,
            "match_offset": None,
            "reason": "Quote is shorter than the 4-character minimum after normalization.",
        }

    norm_source = normalize_whitespace(source_text, strip_html=strip_html)
    idx = norm_source.find(norm_quote)
    if idx == -1:
        return {
            "status": "UNVERIFIED",
            "quote": quote,
            "match_offset": None,
            "reason": "Normalized quote not found verbatim in source text.",
        }

    return {
        "status": "VERIFIED",
        "quote": quote,
        "match_offset": idx,
        "reason": f"Exact match at normalized offset {idx}.",
    }


def _find_ast_symbol(tree: ast.AST, symbol_path: str) -> ast.AST | None:
    """Locate a dotted symbol path (e.g. 'ClassName.method_name' or 'func_name') in an AST."""
    parts = [p for p in symbol_path.split(".") if p]
    if not parts:
        return None

    current_body: list[ast.stmt] = list(getattr(tree, "body", []))
    matched_node: ast.AST | None = None

    for idx, part in enumerate(parts):
        found: ast.AST | None = None
        for stmt in current_body:
            if isinstance(stmt, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                if stmt.name == part:
                    found = stmt
                    break
            elif idx == len(parts) - 1:
                if isinstance(stmt, ast.Assign):
                    if any(
                        isinstance(t, ast.Name) and t.id == part
                        for t in stmt.targets
                    ):
                        found = stmt
                        break
                elif isinstance(stmt, ast.AnnAssign):
                    if isinstance(stmt.target, ast.Name) and stmt.target.id == part:
                        found = stmt
                        break
        if found is None:
            return None
        matched_node = found
        current_body = list(getattr(found, "body", []))

    return matched_node


_TOP_DECL_HINT_RE = re.compile(
    r"^\s*(?:export\b|import\b|(?:async\s+)?function\b|class\b|interface\b|type\b|enum\b|const\b|let\b|var\b)"
)


def _scan_js_ts_line(line: str) -> tuple[str, bool, int, int, int, int, int, int]:
    """Scan a JS/TS line ignoring comments/string literals and return token metrics."""
    code_chars: list[str] = []
    saw_arrow = False
    opens_brace = 0
    closes_brace = 0
    opens_paren = 0
    closes_paren = 0
    opens_bracket = 0
    closes_bracket = 0

    i = 0
    n = len(line)
    in_quote: str | None = None
    while i < n:
        ch = line[i]
        if in_quote is not None:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
            i += 1
            continue

        if ch == "/" and i + 1 < n and line[i + 1] == "/":
            break
        if ch in ("'", '"', "`"):
            in_quote = ch
            i += 1
            continue
        if ch == "=" and i + 1 < n and line[i + 1] == ">":
            saw_arrow = True
            code_chars.append("=>")
            i += 2
            continue

        code_chars.append(ch)
        if ch == "{":
            opens_brace += 1
        elif ch == "}":
            closes_brace += 1
        elif ch == "(":
            opens_paren += 1
        elif ch == ")":
            closes_paren += 1
        elif ch == "[":
            opens_bracket += 1
        elif ch == "]":
            closes_bracket += 1
        i += 1

    return (
        "".join(code_chars).strip(),
        saw_arrow,
        opens_brace,
        closes_brace,
        opens_paren,
        closes_paren,
        opens_bracket,
        closes_bracket,
    )


def _estimate_brace_block_end(lines: list[str], start_idx: int) -> int:
    """Return 1-based end line for a TS/JS block or multiline arrow starting at start_idx."""
    brace_depth = 0
    paren_depth = 0
    bracket_depth = 0
    body_brace_opened = False
    saw_arrow = False
    opened_delims = False

    for idx in range(start_idx, len(lines)):
        code, line_arrow, ob, cb, op, cp, obr, cbr = _scan_js_ts_line(lines[idx])
        if line_arrow:
            saw_arrow = True

        # Treat braces as body braces only outside parameter/type lists or after '=>'
        if ob > 0 and (paren_depth == 0 or saw_arrow):
            body_brace_opened = True

        brace_depth += ob - cb
        paren_depth += op - cp
        bracket_depth += obr - cbr

        if ob > 0 or op > 0 or obr > 0:
            opened_delims = True

        if body_brace_opened and brace_depth <= 0 and paren_depth <= 0 and bracket_depth <= 0:
            return idx + 1

        at_top = brace_depth <= 0 and paren_depth <= 0 and bracket_depth <= 0
        if not body_brace_opened and at_top:
            if ";" in code:
                return idx + 1
            if idx > start_idx and (saw_arrow or opened_delims) and code:
                next_line = lines[idx + 1].strip() if idx + 1 < len(lines) else ""
                ends_continuation = code.endswith(("=>", "+", "-", "*", "/", "?", ":", ",", "(", "[", ".", "&&", "||", "="))
                if not ends_continuation and (
                    not next_line or _TOP_DECL_HINT_RE.match(next_line) or next_line.startswith("}")
                ):
                    return idx + 1
    return start_idx + 1


def _find_js_ts_symbol(source: str, symbol_path: str) -> tuple[int, int] | None:
    """Locate a top-level TS/JS symbol or ClassName.methodName and return (start_line, end_line)."""
    parts = [p for p in symbol_path.split(".") if p]
    if not parts or len(parts) > 2:
        return None

    lines = source.splitlines()
    target = re.escape(parts[0])
    top_patterns = [
        re.compile(rf"^\s*(?:export\s+(?:default\s+)?)?(?:declare\s+)?(?:abstract\s+)?class\s+{target}\b"),
        re.compile(rf"^\s*(?:export\s+(?:default\s+)?)?(?:declare\s+)?(?:async\s+)?function\*?\s+{target}\b"),
        re.compile(rf"^\s*(?:export\s+)?(?:declare\s+)?(?:interface|type|enum)\s+{target}\b"),
        re.compile(rf"^\s*(?:export\s+)?(?:const|let|var)\s+{target}\s*(?::[^=]+)?="),
    ]

    match_idx: int | None = None
    is_class = False
    for idx, line in enumerate(lines):
        if top_patterns[0].match(line):
            match_idx = idx
            is_class = True
            break
        if any(pat.match(line) for pat in top_patterns[1:]):
            match_idx = idx
            break

    if match_idx is None:
        return None

    block_end = _estimate_brace_block_end(lines, match_idx)
    if len(parts) == 1:
        return match_idx + 1, block_end

    if not is_class:
        return None

    method_name = re.escape(parts[1])
    method_patterns = [
        re.compile(
            rf"^\s*(?:public|private|protected|static|readonly|override|async|\s)*"
            rf"(?:get\s+|set\s+)?{method_name}\s*(?:<[^>]+>)?\s*\("
        ),
        re.compile(
            rf"^\s*(?:public|private|protected|static|readonly|\s)*{method_name}\s*(?::[^=]+)?=\s*(?:async\s+)?\("
        ),
    ]
    for idx in range(match_idx + 1, min(block_end, len(lines))):
        line = lines[idx]
        if any(pat.match(line) for pat in method_patterns):
            m_end = _estimate_brace_block_end(lines, idx)
            return idx + 1, min(m_end, block_end)
    return None


def verify_ast_citation(
    file_path: str | Path,
    symbol_or_lines: str,
    repo_root: str | Path,
) -> dict[str, Any]:
    """Verify a code citation by line range ('L10-L25') or Python AST symbol."""
    root = Path(repo_root).resolve()
    rel = Path(file_path)
    candidate = rel.resolve() if rel.is_absolute() else (root / rel).resolve()
    target = f"{file_path}:{symbol_or_lines}"

    try:
        candidate.relative_to(root)
    except ValueError:
        return {
            "status": "UNVERIFIED",
            "target": target,
            "reason": f"Path '{file_path}' escapes repository root.",
        }

    if not candidate.is_file():
        return {
            "status": "UNVERIFIED",
            "target": target,
            "reason": f"File not found: '{file_path}'.",
        }

    source = candidate.read_text(encoding="utf-8", errors="replace")
    lines = source.splitlines()

    line_match = _LINE_RANGE_RE.match(symbol_or_lines.strip())
    if line_match:
        start = int(line_match.group(1))
        end = int(line_match.group(2) or start)
        if start < 1 or end < start or end > len(lines):
            return {
                "status": "UNVERIFIED",
                "target": target,
                "reason": f"Line range L{start}-L{end} out of bounds (file has {len(lines)} lines).",
            }
        snippet = "\n".join(lines[start - 1 : end])
        return {
            "status": "VERIFIED",
            "target": target,
            "reason": f"Verified lines L{start}-L{end} ({len(snippet)} chars).",
        }

    if candidate.suffix.lower() in _JS_TS_SUFFIXES:
        span = _find_js_ts_symbol(source, symbol_or_lines.strip())
        if span is None:
            return {
                "status": "UNVERIFIED",
                "target": target,
                "reason": f"TS/JS symbol '{symbol_or_lines}' not found in '{file_path}'.",
            }
        return {
            "status": "VERIFIED",
            "target": target,
            "reason": f"TS/JS symbol '{symbol_or_lines}' verified at L{span[0]}-L{span[1]}.",
        }

    if candidate.suffix.lower() != ".py":
        return {
            "status": "UNVERIFIED",
            "target": target,
            "reason": f"AST symbol lookup is only supported for Python/JS/TS files, got '{candidate.suffix}'.",
        }

    try:
        tree = ast.parse(source, filename=str(candidate))
    except SyntaxError as exc:
        return {
            "status": "UNVERIFIED",
            "target": target,
            "reason": f"SyntaxError parsing '{file_path}': {exc}",
        }

    node = _find_ast_symbol(tree, symbol_or_lines.strip())
    if node is None:
        return {
            "status": "UNVERIFIED",
            "target": target,
            "reason": f"Symbol '{symbol_or_lines}' not found in '{file_path}'.",
        }

    lineno = getattr(node, "lineno", None)
    end_lineno = getattr(node, "end_lineno", lineno)
    return {
        "status": "VERIFIED",
        "target": target,
        "reason": f"AST symbol '{symbol_or_lines}' verified at L{lineno}-L{end_lineno}.",
    }


def run_command_exhibit(
    command: str,
    cwd: str | Path,
    timeout: int = 30,
    receipt_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Execute a deterministic command exhibit and capture exit code + output digest."""
    proc = subprocess.run(
        command,
        cwd=str(cwd),
        shell=True,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    combined = (proc.stdout or "") + (proc.stderr or "")
    digest = hashlib.sha256(combined.encode("utf-8")).hexdigest()
    result: dict[str, Any] = {
        "command": command,
        "exit_code": proc.returncode,
        "output_sha256": digest,
        "output_preview": combined[:500].strip(),
        "status": "VERIFIED" if proc.returncode == 0 else "UNVERIFIED",
    }
    if receipt_dir is not None:
        r_dir = Path(receipt_dir)
        r_dir.mkdir(parents=True, exist_ok=True)
        receipt_path = r_dir / f"{digest}.json"
        receipt_payload = {
            **result,
            "cwd": str(Path(cwd).resolve()),
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }
        receipt_path.write_text(json.dumps(receipt_payload, indent=2) + "\n", encoding="utf-8")
        result["receipt_path"] = str(receipt_path)
    return result


def _split_ast_ref(ast_ref: str) -> tuple[str, str] | None:
    """Split 'path/to/file.py:Symbol' into (file_path, symbol_or_lines)."""
    if ":" not in ast_ref:
        return None
    # Handle Windows drive prefixes only if there is a trailing :symbol
    idx = ast_ref.rfind(":")
    if idx <= 1:
        return None
    return ast_ref[:idx], ast_ref[idx + 1 :]


def verify_exhibit(
    exhibit: dict[str, Any],
    repo_root: Path | None = None,
    source_lookup: dict[str, str] | None = None,
    require_receipt: bool = False,
) -> dict[str, Any]:
    """Verify a plan evidence item or citation via quote, AST ref, or command exhibit."""
    quote = exhibit.get("quote")
    source_key = str(exhibit.get("source", ""))
    ast_ref = exhibit.get("ast_ref")
    command = exhibit.get("command")
    exit_code = exhibit.get("exit_code")
    output_sha256 = exhibit.get("output_sha256")

    if ast_ref:
        parsed = _split_ast_ref(str(ast_ref))
        if parsed is None:
            return {
                "status": "UNVERIFIED",
                "id": exhibit.get("id"),
                "reason": f"Malformed ast_ref '{ast_ref}'. Expected 'file:SymbolOrLines'.",
            }
        file_part, symbol_part = parsed
        root = repo_root or Path.cwd()
        res = verify_ast_citation(file_part, symbol_part, root)
        res["id"] = exhibit.get("id")
        return res

    if quote:
        source_text = None
        if source_lookup and source_key in source_lookup:
            source_text = source_lookup[source_key]
        elif repo_root is not None and source_key:
            candidate = (repo_root / source_key).resolve()
            try:
                candidate.relative_to(repo_root.resolve())
                if candidate.is_file():
                    source_text = candidate.read_text(encoding="utf-8", errors="replace")
            except ValueError:
                source_text = None

        if source_text is None:
            return {
                "status": "UNVERIFIED",
                "id": exhibit.get("id"),
                "quote": quote,
                "reason": f"Source '{source_key}' could not be loaded for quote verification.",
            }
        res = verify_quote(str(quote), source_text)
        res["id"] = exhibit.get("id")
        return res

    if command is not None:
        if exit_code is None:
            return {
                "status": "UNVERIFIED",
                "id": exhibit.get("id"),
                "reason": "Command exhibit missing recorded exit_code.",
            }
        if output_sha256 is not None and not _SHA256_RE.match(str(output_sha256)):
            return {
                "status": "UNVERIFIED",
                "id": exhibit.get("id"),
                "reason": "Command exhibit has invalid output_sha256 format.",
            }

        receipt_verified = False
        if repo_root is not None and output_sha256:
            digest_norm = str(output_sha256).lower()
            receipt_file = Path(repo_root) / ".courtroom_data" / "exhibits" / f"{digest_norm}.json"
            if receipt_file.is_file():
                try:
                    receipt = json.loads(receipt_file.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    return {
                        "status": "UNVERIFIED",
                        "id": exhibit.get("id"),
                        "command": command,
                        "exit_code": int(exit_code),
                        "receipt_verified": False,
                        "reason": f"Corrupt command exhibit receipt '{receipt_file.name}'.",
                    }
                if (
                    str(receipt.get("command", "")) != str(command)
                    or int(receipt.get("exit_code", -999)) != int(exit_code)
                    or str(receipt.get("output_sha256", "")).lower() != digest_norm
                ):
                    return {
                        "status": "UNVERIFIED",
                        "id": exhibit.get("id"),
                        "command": command,
                        "exit_code": int(exit_code),
                        "receipt_verified": False,
                        "reason": "Command exhibit receipt mismatch or tampering detected.",
                    }
                receipt_verified = True
            elif require_receipt:
                return {
                    "status": "UNVERIFIED",
                    "id": exhibit.get("id"),
                    "command": command,
                    "exit_code": int(exit_code),
                    "receipt_verified": False,
                    "reason": "Command exhibit missing verified Bailiff receipt on disk.",
                }
        elif require_receipt:
            return {
                "status": "UNVERIFIED",
                "id": exhibit.get("id"),
                "command": command,
                "exit_code": int(exit_code),
                "receipt_verified": False,
                "reason": "Command exhibit missing output_sha256 or repo_root for receipt verification.",
            }

        status = "VERIFIED" if int(exit_code) == 0 else "UNVERIFIED"
        return {
            "status": status,
            "id": exhibit.get("id"),
            "command": command,
            "exit_code": int(exit_code),
            "receipt_verified": receipt_verified,
            "reason": (
                f"Recorded command exhibit exited with {exit_code}."
                if status == "VERIFIED"
                else f"Command exhibit failed with exit_code={exit_code}."
            ),
        }

    # Check if source itself is an AST ref like path/file.py:Symbol
    if ":" in source_key and not source_key.startswith("http"):
        parsed = _split_ast_ref(source_key)
        if parsed and repo_root is not None:
            res = verify_ast_citation(parsed[0], parsed[1], repo_root)
            res["id"] = exhibit.get("id")
            return res

    return {
        "status": "UNVERIFIED",
        "id": exhibit.get("id"),
        "reason": "Exhibit contains no verifiable quote, ast_ref, or command.",
    }


def main(argv: list[str] | None = None) -> int:
    """Bailiff CLI for executing sealed command exhibits or verifying citations."""
    import argparse

    parser = argparse.ArgumentParser(prog="courtroom bailiff", description="The Bailiff deterministic verification CLI.")
    sub = parser.add_subparsers(dest="subcmd", required=True)

    p_run = sub.add_parser("run", help="Run a command and save a SHA-256 Bailiff exhibit receipt.")
    p_run.add_argument("--cmd", dest="shell_cmd", required=True, help="Shell command to run.")
    p_run.add_argument("--cwd", default=".", help="Working directory (repo root).")
    p_run.add_argument("--receipt-dir", default=".courtroom_data/exhibits", help="Directory for command receipts.")
    p_run.add_argument("--timeout", type=int, default=30, help="Command timeout in seconds.")

    p_ver = sub.add_parser("verify", help="Verify an AST/line citation or verbatim source quote.")
    p_ver.add_argument("--ref", default=None, help="AST or line citation in 'path/to/file:SymbolOrLines' format.")
    p_ver.add_argument("--quote", default=None, help="Verbatim quote to check.")
    p_ver.add_argument("--source", default="", help="Source file path relative to --repo-root.")
    p_ver.add_argument("--repo-root", default=".", help="Repository root.")

    args = parser.parse_args(argv)
    if args.subcmd == "run":
        r_dir = Path(args.receipt_dir)
        if not r_dir.is_absolute():
            r_dir = Path(args.cwd) / r_dir
        res = run_command_exhibit(args.shell_cmd, cwd=args.cwd, timeout=args.timeout, receipt_dir=r_dir)
        print(json.dumps(res, indent=2))
        return 0 if res["status"] == "VERIFIED" else 1

    exhibit: dict[str, Any] = {"id": "E1", "source": args.source, "finding": "CLI verification"}
    if args.ref:
        exhibit["ast_ref"] = args.ref
    if args.quote:
        exhibit["quote"] = args.quote
    res = verify_exhibit(exhibit, repo_root=Path(args.repo_root))
    print(json.dumps(res, indent=2))
    return 0 if res["status"] == "VERIFIED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
