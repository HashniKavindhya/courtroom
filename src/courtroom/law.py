"""Living Case Law & Hierarchical Law Assembly (Parts 0-3)."""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from courtroom.paths import normalize_glob_pattern, normalize_rel_path

_OD_HEADER_RE = re.compile(r"^##\s+(\d{4}-\d{2}-\d{2})\s*\|\s*(OD-\d+)\s*$")
_SUPERSEDES_RE = re.compile(r"^Supersedes:\s*(OD-\d+)\s*$", re.IGNORECASE)


@dataclass
class OwnerDecision:
    id: str
    date: str
    body: str
    supersedes: str | None = None
    raw_block: str = ""


def parse_owner_decisions(source: str | Path) -> list[OwnerDecision]:
    """Parse dated owner decisions from markdown text or file path."""
    text = (
        Path(source).read_text(encoding="utf-8")
        if isinstance(source, Path) or (isinstance(source, str) and "\n" not in source and Path(source).is_file())
        else str(source)
    )
    decisions: list[OwnerDecision] = []
    current_date: str | None = None
    current_id: str | None = None
    current_lines: list[str] = []

    def _flush() -> None:
        if current_date is None or current_id is None:
            return
        body_lines = list(current_lines)
        supersedes = None
        for line in body_lines:
            sup_match = _SUPERSEDES_RE.match(line.strip())
            if sup_match:
                supersedes = sup_match.group(1)
                break
        header = f"## {current_date} | {current_id}"
        raw = "\n".join([header, *body_lines]).strip()
        decisions.append(
            OwnerDecision(
                id=current_id,
                date=current_date,
                body="\n".join(body_lines).strip(),
                supersedes=supersedes,
                raw_block=raw,
            )
        )

    for line in text.splitlines():
        match = _OD_HEADER_RE.match(line.strip())
        if match:
            _flush()
            current_date = match.group(1)
            current_id = match.group(2)
            current_lines = []
        elif current_id is not None:
            current_lines.append(line)
    _flush()
    return decisions


def validate_owner_decisions_append_only(
    md_text: str,
    previous_md_text: str | None = None,
) -> list[str]:
    """Validate owner_decisions.md format, date ordering, and append-only invariant."""
    errors: list[str] = []
    decisions = parse_owner_decisions(md_text)
    if "## " in md_text and not decisions:
        errors.append("Found markdown headings but no valid '## YYYY-MM-DD | OD-N' owner decisions.")
        return errors

    seen_ids: set[str] = set()
    prev_date: date | None = None
    for dec in decisions:
        if dec.id in seen_ids:
            errors.append(f"Duplicate owner decision ID: {dec.id}")
        seen_ids.add(dec.id)
        try:
            parsed_date = date.fromisoformat(dec.date)
        except ValueError:
            errors.append(f"Invalid ISO date '{dec.date}' in {dec.id}")
            continue
        if prev_date is not None and parsed_date < prev_date:
            errors.append(
                f"Owner decision {dec.id} date {dec.date} is earlier than previous entry {prev_date.isoformat()}."
            )
        prev_date = parsed_date
        if not dec.body.strip():
            errors.append(f"Owner decision {dec.id} has empty body.")
        if dec.supersedes and dec.supersedes not in seen_ids:
            errors.append(f"Owner decision {dec.id} supersedes unknown/later ID {dec.supersedes}.")

    if previous_md_text is not None:
        prev_stripped = previous_md_text.rstrip()
        curr_stripped = md_text.rstrip()
        if prev_stripped and not curr_stripped.startswith(prev_stripped):
            errors.append(
                "owner_decisions.md violated append-only rule: existing entries were modified or removed."
            )

    return errors


def record_owner_decision(
    law_dir: str | Path,
    decision_id: str,
    date_str: str,
    verbatim_quote: str,
    supersedes: str | None = None,
) -> Path:
    """Append a dated verbatim owner decision without editing prior entries."""
    path = Path(law_dir) / "owner_decisions.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text(encoding="utf-8") if path.is_file() else "# Owner Decisions (Part 0 Law)\n"

    block_lines = [f"## {date_str} | {decision_id}"]
    if supersedes:
        block_lines.append(f"Supersedes: {supersedes}")
    block_lines.append(f"> {verbatim_quote.strip()}")
    new_block = "\n".join(block_lines) + "\n"

    updated = existing.rstrip() + "\n\n" + new_block
    errors = validate_owner_decisions_append_only(updated, previous_md_text=existing)
    if errors:
        raise ValueError("Cannot record owner decision: " + "; ".join(errors))
    path.write_text(updated, encoding="utf-8")
    return path


def load_case_law(law_dir: str | Path) -> list[dict[str, Any]]:
    """Load court precedents from CASE_LAW.json."""
    path = Path(law_dir) / "CASE_LAW.json"
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return list(data.get("precedents", []))
    if isinstance(data, list):
        return data
    raise ValueError(f"Invalid CASE_LAW.json structure in {path}")


def record_court_precedent(
    law_dir: str | Path,
    precedent_id: str,
    delegation_ref: str,
    holding: str,
    scope: str,
) -> Path:
    """Persist a court precedent decided under owner delegation (OD-x)."""
    path = Path(law_dir) / "CASE_LAW.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    precedents = load_case_law(law_dir)
    if any(p.get("id") == precedent_id for p in precedents):
        return path
    precedents.append(
        {
            "id": precedent_id,
            "delegation_ref": delegation_ref,
            "citation": f"decided by the court under {delegation_ref}",
            "holding": holding,
            "scope": scope,
        }
    )
    path.write_text(json.dumps({"precedents": precedents}, indent=2) + "\n", encoding="utf-8")
    return path


def load_rulebook(law_dir: str | Path) -> dict[str, Any]:
    """Load rulebook.json or return default skeleton."""
    path = Path(law_dir) / "rulebook.json"
    if not path.is_file():
        return {"version": "0.1.0", "changelog": [], "rules": []}
    return json.loads(path.read_text(encoding="utf-8"))


def bump_rulebook_version(
    law_dir: str | Path,
    new_version: str,
    changelog_entry: str,
    rule_updates: list[dict[str, Any]] | None = None,
) -> Path:
    """Bump rulebook.json version, record changelog line, and merge rule updates."""
    path = Path(law_dir) / "rulebook.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    book = load_rulebook(law_dir)
    book["version"] = new_version
    changelog = list(book.get("changelog", []))
    changelog.append(f"{new_version}: {changelog_entry}")
    book["changelog"] = changelog

    if rule_updates:
        existing_rules: list[dict[str, Any]] = list(book.get("rules", []))
        by_id = {r["id"]: idx for idx, r in enumerate(existing_rules) if "id" in r}
        for rule in rule_updates:
            rid = rule["id"]
            if rid in by_id:
                existing_rules[by_id[rid]] = rule
            else:
                existing_rules.append(rule)
        book["rules"] = existing_rules

    path.write_text(json.dumps(book, indent=2) + "\n", encoding="utf-8")
    return path


def load_memory_index(law_dir: str | Path) -> list[dict[str, Any]]:
    """Load distilled episodic lessons from MEMORY_INDEX.json."""
    path = Path(law_dir) / "MEMORY_INDEX.json"
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return list(data.get("lessons", []))
    if isinstance(data, list):
        return list(data)
    raise ValueError(f"Invalid MEMORY_INDEX.json structure in {path}")


def _save_memory_index(law_dir: str | Path, lessons: list[dict[str, Any]]) -> Path:
    path = Path(law_dir) / "MEMORY_INDEX.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"lessons": lessons}, indent=2) + "\n", encoding="utf-8")
    return path


def _normalize_summary_key(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", text.lower())).strip()


def _compact_lessons_list(
    lessons: list[dict[str, Any]], max_per_scope: int = 10
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Deduplicate normalized summaries within each scope and keep newest max_per_scope."""
    before = len(lessons)
    seen_per_scope: dict[str, set[str]] = {}
    grouped: dict[str, list[dict[str, Any]]] = {}

    for entry in lessons:
        scope = str(entry.get("scope") or "general").strip() or "general"
        norm = _normalize_summary_key(str(entry.get("summary", "")))
        seen = seen_per_scope.setdefault(scope, set())
        if norm and norm in seen:
            continue
        if norm:
            seen.add(norm)
        grouped.setdefault(scope, []).append(entry)

    compacted: list[dict[str, Any]] = []
    for scope, items in grouped.items():
        if max_per_scope > 0 and len(items) > max_per_scope:
            items = items[-max_per_scope:]
        compacted.extend(items)

    stats = {
        "before_count": before,
        "after_count": len(compacted),
        "removed_count": before - len(compacted),
    }
    return compacted, stats


def record_lesson(
    law_dir: str | Path,
    lesson_id: str,
    scope: str,
    summary: str,
    source_round: str = "",
    tags: list[str] | None = None,
    max_per_scope: int = 10,
) -> Path:
    """Append a distilled 1-line lesson and auto-compact duplicates/excess per scope."""
    lessons = load_memory_index(law_dir)
    one_line = re.sub(r"\s+", " ", summary).strip()[:220]
    new_entry = {
        "id": lesson_id,
        "scope": scope.strip() or "general",
        "summary": one_line,
        "source_round": source_round,
        "tags": list(tags or []),
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }
    lessons = [item for item in lessons if item.get("id") != lesson_id]
    lessons.append(new_entry)
    compacted, _ = _compact_lessons_list(lessons, max_per_scope=max_per_scope)
    return _save_memory_index(law_dir, compacted)


def compact_domain_lessons(law_dir: str | Path, max_per_scope: int = 10) -> dict[str, int]:
    """Deduplicate and cap episodic lessons per scope in MEMORY_INDEX.json."""
    lessons = load_memory_index(law_dir)
    compacted, stats = _compact_lessons_list(lessons, max_per_scope=max_per_scope)
    _save_memory_index(law_dir, compacted)
    return stats


def _tokenize_query(text: str | None) -> set[str]:
    if not text:
        return set()
    tokens = re.findall(r"[a-z0-9_]+", text.lower())
    return {t for t in tokens if len(t) >= 3}


def _score_law_entry(
    entry: dict[str, Any],
    changed_files: list[str] | None,
    query_tokens: set[str],
) -> tuple[bool, float]:
    """Score a precedent/rule/lesson for MoE-style sparse activation."""
    scope_str = str(entry.get("scope", "") or "")
    is_global = bool(entry.get("global")) or scope_str.strip().lower() in ("global", "*")
    score = 0.0

    norm_files = [normalize_rel_path(str(f)) for f in (changed_files or []) if f]
    file_patterns: list[str] = []
    if scope_str and scope_str.lower() not in ("global", "general", "*"):
        file_patterns.extend(
            normalize_glob_pattern(p) for p in scope_str.split(",") if p.strip()
        )
    for fp in entry.get("files", []) or []:
        file_patterns.append(normalize_glob_pattern(str(fp)))

    for norm_file in norm_files:
        file_lower = norm_file.lower()
        for pat in file_patterns:
            pat_clean = normalize_glob_pattern(pat)
            pat_lower = pat_clean.lower()
            if fnmatch.fnmatch(file_lower, pat_lower):
                score += 10.0
            elif pat_lower and (pat_lower in file_lower or Path(file_lower).stem in pat_lower):
                score += 6.0

    haystack_parts = [
        str(entry.get("id", "")),
        scope_str,
        " ".join(str(t) for t in (entry.get("tags") or [])),
        str(entry.get("holding", "")),
        str(entry.get("description", "")),
        str(entry.get("summary", "")),
        str(entry.get("owner", "")),
        str(entry.get("stage", "")),
    ]
    entry_tokens = _tokenize_query(" ".join(haystack_parts))
    overlap = len(query_tokens & entry_tokens)
    score += float(overlap)
    # Ensure unscoped general rules/precedents remain eligible when top_k has capacity
    if not file_patterns and not is_global:
        score += 0.5
    return is_global, score


def _select_sparse_entries(
    entries: list[dict[str, Any]],
    changed_files: list[str] | None,
    query: str | None,
    top_k: int | None,
) -> tuple[list[dict[str, Any]], int]:
    """Select global invariants first, then top-K relevant scoped entries."""
    if changed_files is None and query is None and top_k is None:
        return list(entries), 0

    query_tokens = _tokenize_query(query)
    for cf in changed_files or []:
        query_tokens.update(_tokenize_query(str(cf).replace("/", " ").replace("\\", " ")))

    globals_list: list[dict[str, Any]] = []
    scored: list[tuple[float, int, dict[str, Any]]] = []
    for idx, entry in enumerate(entries):
        is_global, score = _score_law_entry(entry, changed_files, query_tokens)
        if is_global:
            globals_list.append(entry)
        else:
            scored.append((score, idx, entry))

    scored.sort(key=lambda item: (-item[0], item[1]))
    limit = len(scored) if top_k is None else max(0, top_k)
    chosen_scoped = [item[2] for item in scored[:limit] if item[0] > 0 or top_k is None]
    if not chosen_scoped and limit > 0 and scored:
        chosen_scoped = [item[2] for item in scored[: min(2, limit)]]

    selected = globals_list + chosen_scoped
    omitted = max(0, len(entries) - len(selected))
    return selected, omitted


def _assemble_law_internal(
    law_dir: str | Path,
    *,
    active_only: bool = False,
    include_disabled: bool = True,
    changed_files: list[str] | None = None,
    query: str | None = None,
    top_k: int | None = None,
    include_lessons: bool = False,
) -> tuple[str, dict[str, Any]]:
    root = Path(law_dir)
    sections: list[str] = []
    omitted_superseded: list[str] = []

    # Part 0: Owner Decisions
    od_path = root / "owner_decisions.md"
    sections.append("# PART 0: OWNER DECISIONS (HIGHEST AUTHORITY)")
    if od_path.is_file():
        od_text = od_path.read_text(encoding="utf-8")
        decisions = parse_owner_decisions(od_text)
        superseded_ids = {d.supersedes for d in decisions if d.supersedes}
        if not decisions:
            sections.append(od_text.strip() or "(None recorded)")
        else:
            active_blocks: list[str] = []
            for dec in decisions:
                if dec.id in superseded_ids:
                    if active_only:
                        omitted_superseded.append(dec.id)
                        continue
                    status_tag = " [SUPERSEDED]"
                else:
                    status_tag = " [ACTIVE]"
                active_blocks.append(f"## {dec.date} | {dec.id}{status_tag}\n{dec.body}")
            sections.extend(active_blocks or ["(No active owner decisions)"])
    else:
        sections.append("(No owner decisions file found)")

    # Part 1: Researcher Decisions & Court Case Law Precedents
    sections.append("\n# PART 1: DOMAIN-EXPERT DECISIONS & COURT PRECEDENTS")
    res_path = root / "researcher_decisions.md"
    if res_path.is_file() and res_path.read_text(encoding="utf-8").strip():
        sections.append("## Researcher Decisions\n" + res_path.read_text(encoding="utf-8").strip())
    all_precedents = load_case_law(root)
    precedents, omitted_prec_count = _select_sparse_entries(
        all_precedents, changed_files=changed_files, query=query, top_k=top_k
    )
    if precedents:
        prec_lines = ["## Court Precedents (Stare Decisis)"]
        for prec in precedents:
            cit = prec.get("citation") or f"decided by the court under {prec.get('delegation_ref', 'owner delegation')}"
            prec_lines.append(
                f"- **{prec['id']}** ({cit}, scope={prec.get('scope', 'general')}): {prec['holding']}"
            )
        sections.append("\n".join(prec_lines))
    elif not res_path.is_file():
        sections.append("(No researcher decisions or court precedents recorded)")

    # Part 2: ENABLED Rulebook Rules
    sections.append("\n# PART 2: ENABLED RULEBOOK RULES (STATUTORY LAW)")
    book = load_rulebook(root)
    rules = list(book.get("rules", []))
    all_enabled_rules = [r for r in rules if r.get("enabled") is True]
    disabled_rules = [r for r in rules if r.get("enabled") is not True]
    enabled_rules, omitted_rule_count = _select_sparse_entries(
        all_enabled_rules, changed_files=changed_files, query=query, top_k=top_k
    )

    sections.append(f"Rulebook Version: {book.get('version', '0.0.0')}")
    if enabled_rules:
        for rule in enabled_rules:
            params = json.dumps(rule.get("params", {}), sort_keys=True)
            sections.append(
                f"- [{rule['id']}] (owner={rule.get('owner', 'unknown')}, status={rule.get('status', 'active')}): "
                f"{rule.get('description', '')} | params={params}"
            )
    else:
        sections.append("(No ENABLED rules)")

    # Part 3: Prompt & Engineering Conventions
    sections.append("\n# PART 3: PROMPT & ENGINEERING CONVENTIONS")
    conv_path = root / "conventions.md"
    if conv_path.is_file() and conv_path.read_text(encoding="utf-8").strip():
        sections.append(conv_path.read_text(encoding="utf-8").strip())
    else:
        sections.append("(No conventions file found)")

    selected_lessons: list[dict[str, Any]] = []
    if include_lessons:
        all_lessons = load_memory_index(root)
        if all_lessons:
            selected_lessons, _ = _select_sparse_entries(
                all_lessons, changed_files=changed_files, query=query, top_k=top_k
            )
            if selected_lessons:
                sections.append("\n# EPISODIC LESSONS (ROUTED MEMORY)")
                for les in selected_lessons:
                    sections.append(
                        f"- [{les.get('id', '?')}] (scope={les.get('scope', 'general')}): {les.get('summary', '')}"
                    )

    # Non-binding appendix for DISABLED rules
    if include_disabled and disabled_rules:
        sections.append("\n# NON-BINDING APPENDIX: DISABLED RULES (PROPOSAL ONLY - NOT LAW)")
        for rule in disabled_rules:
            sections.append(
                f"- [DISABLED PROPOSAL: {rule.get('id', '?')}] "
                f"(status={rule.get('status', 'proposed')}): {rule.get('description', '')}"
            )

    text = "\n".join(sections).strip() + "\n"
    meta = {
        "selected_precedent_ids": [str(p.get("id", "")) for p in precedents],
        "selected_rule_ids": [str(r.get("id", "")) for r in enabled_rules],
        "selected_lesson_ids": [str(l.get("id", "")) for l in selected_lessons],
        "omitted_superseded_ods": omitted_superseded,
        "omitted_precedent_count": omitted_prec_count,
        "omitted_rule_count": omitted_rule_count,
    }
    return text, meta


def assemble_law(
    law_dir: str | Path,
    *,
    active_only: bool = False,
    include_disabled: bool = True,
    changed_files: list[str] | None = None,
    query: str | None = None,
    top_k: int | None = None,
) -> str:
    """Assemble Parts 0-3 Law in strict precedence order."""
    text, _ = _assemble_law_internal(
        law_dir,
        active_only=active_only,
        include_disabled=include_disabled,
        changed_files=changed_files,
        query=query,
        top_k=top_k,
        include_lessons=False,
    )
    return text


def route_law(
    law_dir: str | Path,
    changed_files: list[str] | None = None,
    query: str | None = None,
    top_k: int = 6,
    active_only: bool = True,
    include_disabled: bool = False,
    max_chars: int = 8000,
) -> dict[str, Any]:
    """MoE-style sparse law router returning bounded constant-cost law context and stats."""
    text, meta = _assemble_law_internal(
        law_dir,
        active_only=active_only,
        include_disabled=include_disabled,
        changed_files=changed_files or [],
        query=query or "",
        top_k=top_k,
        include_lessons=True,
    )
    if max_chars > 0 and len(text) > max_chars:
        suffix = "\n...[TRUNCATED TO O(1) BUDGET CAP]\n"
        keep = max(0, max_chars - len(suffix))
        text = text[:keep].rstrip() + suffix

    estimated_tokens = max(1, (len(text) + 3) // 4) if text else 0
    return {
        "law_text": text,
        **meta,
        "estimated_tokens": estimated_tokens,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Assemble and inspect Courtroom Parts 0-3 Law.")
    parser.add_argument("--law-dir", required=True, help="Directory containing law files.")
    parser.add_argument("--verify-od", action="store_true", help="Validate owner_decisions.md format.")
    parser.add_argument("--route", action="store_true", help="Run MoE sparse law router and print JSON.")
    parser.add_argument("--active-only", action="store_true", help="Omit superseded owner decisions.")
    parser.add_argument("--no-disabled", action="store_true", help="Omit disabled proposal appendix.")
    parser.add_argument("--changed-files", nargs="*", default=None, help="Changed file paths for routing.")
    parser.add_argument("--query", default=None, help="Task or diff summary query for routing.")
    parser.add_argument("--top-k", type=int, default=6, help="Max scoped entries per section when routing.")
    args = parser.parse_args(argv)

    law_dir = Path(args.law_dir)
    if args.verify_od:
        od_path = law_dir / "owner_decisions.md"
        text = od_path.read_text(encoding="utf-8") if od_path.is_file() else ""
        errors = validate_owner_decisions_append_only(text)
        if errors:
            for err in errors:
                print(f"ERROR: {err}")
            return 1
        print("OK: owner_decisions.md valid.")
        return 0

    if args.route:
        routed = route_law(
            law_dir,
            changed_files=args.changed_files,
            query=args.query,
            top_k=args.top_k,
            active_only=args.active_only or True,
            include_disabled=not args.no_disabled and False,
        )
        print(json.dumps(routed, indent=2))
        return 0

    print(
        assemble_law(
            law_dir,
            active_only=args.active_only,
            include_disabled=not args.no_disabled,
            changed_files=args.changed_files,
            query=args.query,
            top_k=args.top_k if (args.changed_files or args.query) else None,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
