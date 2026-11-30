---
name: courtroom
description: >
  Architecture RFC & Stare Decisis governance for {{PROJECT}}.
  Pits Prosecutor (concurrency, security, migration risk) against Public Defender (YAGNI,
  simplicity) with Bailiff command/AST verification and append-only CASE_LAW.json precedents.
---

# {{PROJECT}} Architecture Courtroom Process (`{{PATH}}/SKILL.md`)

## Purpose
This skill governs **{{SYSTEM_UNDER_TEST}}** so design decisions are backed by deterministic evidence, minimal complexity, and persistent repository precedents (`CASE_LAW.json`) across sessions.

## Audience
Architects, AI coding agents, and human technical owners working on **{{PROJECT}}**.

## Authority
- **Owner (Product/Tech Owner)** decisions in `law/owner_decisions.md` override all RFCs and precedents.
- **Court Precedents (`law/CASE_LAW.json`)** decided under owner delegation (`OD-x`) are binding (`Stare Decisis`) across future RFCs matching their `scope`.
- **The Bailiff (`{{COURT_CODE_DIR}}/evidence.py`)** verifies every cited symbol, line span, quote, and command benchmark receipt.

## Non-negotiables
1. **Evidence before architecture.** Every throughput claim, bottleneck, or codebase constraint cited in an RFC must be backed by a Bailiff-verified `ast_ref`, `quote`, or `courtroom bailiff run` SHA-256 command exhibit.
2. **Dual advocacy.** Every non-trivial RFC faces both **The Prosecutor** (failure modes, races, security, migration rollback) and **The Public Defender** (YAGNI, dependency minimalism, operational simplicity).
3. **Model & budget discipline.** Author model: **{{PROD_MODEL}}**; court review model: **{{COURT_MODEL}}** (with SHA-256 disk caching and `--budget-usd` cap).
4. **Host-Subagent isolation (`--provider host` / `auto` without API key).** Never self-grade `host_challenge_request.json` or `host_judge_request.json` in the proposing thread; delegate to isolated subagents and persist via `record-challenge` / `record-verdict`.
5. **Law precedence order:** `owner_decisions.md` (append-only) -> `CASE_LAW.json` -> `ENABLED` rules -> `conventions.md`.

## Locations

| Artifact | Location |
|---|---|
| Skill document | `{{PATH}}/SKILL.md` |
| Court CLI & wrappers | `courtroom` CLI (`{{COURT_CODE_DIR}}/`) |
| Living Law | `law/owner_decisions.md`, `law/CASE_LAW.json`, `law/rulebook.json`, `law/conventions.md`, `law/MEMORY_INDEX.json` |
| RFC Plans & Hearings | `plans/PLAN-NNN.md`, `.challenge.json`, `.rebuttal.json`, `.verdict.json` |
| Sealed exhibits & logs | `.courtroom_data/exhibits/`, `.courtroom_data/ledger.json`, `tracker.md` |

## Step 1: RFC Plan hearing (before implementation)
1. Capture baseline benchmarks or code references with `courtroom bailiff run --cmd "..."` and `courtroom bailiff verify`.
2. Author `plans/PLAN-NNN.md` with `mode: architecture`, explicit `blast_radius`, `items[]`, and verified `evidence[]`.
3. Run `courtroom plan challenge --plan plans/PLAN-NNN.md --law-dir law` (or submit isolated subagent challenges via `record-challenge`).
4. Answer every `OBJ-#` in `PLAN-NNN.rebuttal.md` and run `courtroom plan judge --plan plans/PLAN-NNN.md --rebuttal plans/PLAN-NNN.rebuttal.md --law-dir law --docket .courtroom_data/docket.json`.

## Step 2: Implement within approved boundaries
- Execute only approved items inside `blast_radius.allowed_files`.
- Any delegated trade-off recorded in `new_precedents` is appended to `law/CASE_LAW.json` automatically upon verdict approval.

## Step 3: Verify diff & architecture invariants
- Run `courtroom review-diff --plan plans/PLAN-NNN.md --law-dir law --deep` to verify blast radius, sparse Law compliance, and absence of unapproved dependencies or smells.

## Step 4: Closing & precedent review
- Check `courtroom docket complete-check` and `courtroom law --law-dir law --route --changed-files ...`.
- Run `courtroom doc-check --skill {{PATH}}/SKILL.md --law-dir law --require-rendered` after updating docs.

## Related
- Unified CLI: `courtroom --help` · Diagnostics: `courtroom doctor`
- MCP Server: `courtroom mcp`
- Doc integrity check: `courtroom doc-check --skill {{PATH}}/SKILL.md --law-dir law --require-rendered`
