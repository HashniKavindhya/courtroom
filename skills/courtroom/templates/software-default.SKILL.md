---
name: courtroom
description: >
  Risk-adaptive adversarial governance and deterministic verification for {{PROJECT}}.
  Enforces Tier-0 fast-track checks, Tier-1 lightweight brownfield contracts, Tier-2
  plan hearings (Prosecutor vs. Public Defender), Bailiff AST/quote/receipt verification,
  anti-drift hooks, and blind spec-to-test validation in software mode.
---

# {{PROJECT}} Software Courtroom Process (`{{PATH}}/SKILL.md`)

## Purpose
This skill governs changes to **{{SYSTEM_UNDER_TEST}}** with risk-proportional guardrails, deterministic Bailiff fact-checking (`evidence.py`), and independent blind black-box testing (`blind_test.py`) without unnecessary ceremony on trivial edits.

## Audience
AI coding agents, software reviewers, and human owners working on **{{PROJECT}}**.

## Authority
- **Owner (Product Owner)** is the supreme authority. `law/owner_decisions.md` overrides all lower layers.
- **Court Precedents (`law/CASE_LAW.json`)** decided under owner delegation (`OD-x`) are binding across sessions.
- **System-0 Tooling (`{{COURT_CODE_DIR}}`)** enforces path blast radius, AST/quote verification, SHA-256 command receipts, and diff smell checks deterministically at `$0.00`.

## Non-negotiables
1. **Use the lightest tier matching task risk:**
   - **Tier 0 (Fast-Track):** Isolated single-file edits (`<= 25` diff lines on non-sensitive paths) use `courtroom review-diff` only (`$0.00`, zero plan files).
   - **Tier 1 (Lightweight Contract):** Standard brownfield features use `courtroom contract create` (`.courtroom_data/contract.yaml` + `docket.json`, zero JSON ceremony).
   - **Tier 2 (Full Court Hearing):** Sensitive paths (`auth`, `billing`, `payment`, `migrations`, `security`, `.github/workflows`), multi-module refactors, or `owner_decisions.md` changes require a Plan Hearing (`courtroom plan challenge` + `judge`).
2. **Proof, not opinion.** Every evidence citation `E#` must pass Bailiff verification (`courtroom bailiff verify` / `courtroom bailiff run`). Unverified citations trigger automatic deterministic rejection.
3. **Host-Subagent isolation (`--provider host` / `auto` without API key).** Never self-approve a `host_challenge_request.json` or `host_judge_request.json` in the coding thread: spawn a fresh isolated subagent with zero coding history and submit via `record-challenge` / `record-verdict`.
4. **Model & budget discipline.** Production agent stays **{{PROD_MODEL}}**; court API/local models default to **{{COURT_MODEL}}** under `--budget-usd` caps and `ledger.json`.
5. **Law precedence order (Parts 0–3):** `owner_decisions.md` (append-only) -> `CASE_LAW.json` -> `ENABLED` `rulebook.json` rules -> `conventions.md`.
6. **Never weaken tests or add suppressions** (`@ts-ignore`, `as any`, `.skip`, `# type: ignore`) to pass a check.

## Locations

| Artifact | Location |
|---|---|
| Skill document | `{{PATH}}/SKILL.md` |
| Court CLI & wrappers | `courtroom` CLI (`{{COURT_CODE_DIR}}/`) |
| Law & memory | `law/owner_decisions.md`, `law/CASE_LAW.json`, `law/rulebook.json`, `law/conventions.md`, `law/MEMORY_INDEX.json` |
| Tier-1 contract & docket | `.courtroom_data/contract.yaml`, `.courtroom_data/docket.json` |
| Tier-2 plans & hearings | `plans/PLAN-NNN.md` (or `.json`), `.challenge.json`, `.rebuttal.json`, `.verdict.json` |
| Sealed exhibits & logs | `.courtroom_data/exhibits/`, `.courtroom_data/ledger.json`, `tracker.md` |

## Step 1: Scope & plan (risk-adaptive)
- **Tier 1 (Standard brownfield edit):**
  ```bash
  courtroom contract create --goal "..." --allowed src/feature.ts tests/feature.test.ts --forbidden src/billing/**
  ```
- **Tier 2 (High-risk / sensitive paths):**
  1. Gather Bailiff-verified evidence (`courtroom bailiff verify --ref file:Symbol` or `courtroom bailiff run --cmd "..."`).
  2. Author `plans/PLAN-NNN.md` (or `.json`) with `blast_radius.allowed_files` and `forbidden_files`.
  3. Run `courtroom plan challenge --plan plans/PLAN-NNN.md --law-dir law`. If `awaiting_host_review`, evaluate prompts in isolated subagents and run `courtroom plan record-challenge`.
  4. Author `PLAN-NNN.rebuttal.md` and run `courtroom plan judge --plan plans/PLAN-NNN.md --rebuttal plans/PLAN-NNN.rebuttal.md --law-dir law --docket .courtroom_data/docket.json`.

## Step 2: Implement inside the blast radius
- Keep edits strictly inside `allowed_files`. Lifecycle hooks (`courtroom install-hooks`) enforce `pre-edit` and `stop` gates automatically using `.agents/hooks.json`, `.claude/settings.json`, or `.cursor/hooks.json`.
- Update `docket.json` progress (`courtroom docket progress --item ITEM-1 --status verified`) as each acceptance criterion passes.

## Step 3: Verify & blind spec-to-test check
1. **Run `review-diff` (`$0.00` System-0 smells, syntax, blast radius, and Jury):**
   ```bash
   courtroom review-diff --docket .courtroom_data/docket.json --law-dir law
   ```
2. **Run Blind Spec-to-Test Verification (Party B sees only spec + extracted public interfaces):**
   ```bash
   courtroom blind-test prepare --spec .courtroom_data/contract.yaml --interfaces src/feature.ts --law-dir law
   courtroom blind-test verify --cmd "npm test"
   ```
   Verify optional blank inputs, bounds clamping, draft/state preservation, and immutability guards.

## Step 4: Complete & remember
- Check completion gate (`courtroom docket complete-check`) and contract status (`courtroom contract check`).
- Keep `.courtroom_data/` gitignored. Commit only when the Owner asks, and run `courtroom doctor` if hooks or paths misbehave.

## Related
- Unified CLI: `courtroom --help` · Diagnostics: `courtroom doctor`
- MCP Server: `courtroom mcp`
- Doc integrity check: `courtroom doc-check --skill {{PATH}}/SKILL.md --law-dir law --require-rendered`
