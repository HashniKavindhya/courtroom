# Changelog

All notable changes to `agent-courtroom` are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.3.0] - 2026-11-30

### Added

- **Shared Path Normalization (`src/courtroom/paths.py`)**: Replaces `.lstrip("./")` across `replay_gate.py`, `jury.py`, and `law.py` so dotfiles (`.gitignore`, `.env`, `.github/workflows/ci.yml`) stay intact and absolute IDE hook paths relativize cleanly against `repo_root`.
- **Software-Mode Blind Spec-to-Test Runner (`src/courtroom/blind_test.py`)**: Extracts public interfaces only with comment/string-aware balanced delimiter scanning (`()`, `[]`, `{}`, `<>`) and safe `export const` extraction (never implementation bodies or existing tests) for isolated Party B black-box testing (`prepare`, `generate`, `verify`) sealed with Bailiff SHA-256 receipts (`courtroom blind-test`, MCP `court_blind_test`).
- **Tier-1 Lightweight Brownfield Contracts (`src/courtroom/contract.py`)**: One-command `.courtroom_data/contract.yaml` + active `docket.json` for brownfield features without 4-file JSON ceremony, plus sensitive-path Tier-2 escalation advisories (`courtroom contract`, MCP `court_contract`), filtering harness governance configs via `is_governance_file()`.
- **System-0 Diff Smell & Domain-Drift Checks (`src/courtroom/jury.py`, `src/courtroom/review_diff.py`)**: Detects added test skips (`.skip`, `@pytest.mark.skip`), type suppressions (`@ts-ignore`, `as any`, `# type: ignore`), deleted assertions, secrets, Python syntax errors, untracked files, and off-plan sensitive domain drift at `$0.00` using language- and syntax-scoped checks (zero false positives on docs, HTML, or Python regex/string literals).
- **Two-Phase Host Handshake, MCP Sampling & Local Ollama (`src/courtroom/opus_client.py`, `src/courtroom/plan_court.py`, `src/courtroom/mcp_server.py`, `src/courtroom/court.py`, `src/courtroom/closing.py`)**: Adds `HostDelegationRequired`, graceful `awaiting_host_review` packets across `plan`/`trial`/`closing` under `--provider auto` without keys, `plan record-challenge` / `record-verdict`, MCP `sampling/createMessage` support for spec-compliant `capabilities: {"sampling": {}}`, and stdlib `openai_compat` provider (`OLLAMA_HOST` / `OPENAI_BASE_URL`).
- **Bailiff CLI & Command Receipts (`src/courtroom/evidence.py`)**: Adds `courtroom bailiff run | verify`, `.courtroom_data/exhibits/<sha256>.json` receipt verification, and multiline TS/JS implicit-return arrow span tracking.
- **Workspace Diagnostics (`src/courtroom/doctor.py`)**: `courtroom doctor` checks Python version, hook schemas, skill docs, provider detection, and runs an automated dotfile + Antigravity absolute-path self-test.
- **Preset-Tailored Skill Templates & Wheel Bundling (`skills/courtroom/templates/`, `pyproject.toml`)**: Dedicated `software-default` and `arch-default` `SKILL.md` templates bundled inside the Python wheel via `force-include`.
- **Marketing Claims Contract CI Gate (`tests/test_claims_contract.py`)**: Automated tests verifying CLI commands, MCP tool names, Antigravity paths, mock `$0.00` billing, and offline lifecycle execution stay aligned with documentation.

### Fixed

- **Hook Stdin Hang, `cwd` Precedence & Antigravity Spec (`src/courtroom/hooks.py`, `src/courtroom/doctor.py`)**: `hook-check` no longer blocks on `sys.stdin.read()` unless `--stdin` is passed; relative `--docket` and `--law-dir` paths prefer `payload["cwd"]` over ambient CWD so `doctor` and IDE hooks work cleanly inside repos with an active docket; `install-hooks --agent antigravity` writes valid `.agents/hooks.json` (`PreToolUse`/`Stop`, camelCase `toolCall.args`, stdout `{"decision": "allow"|"deny"|"continue"}`, `continuationActive` loop guard).
- **Plan Judge Bailiff Gate & Command Receipts (`src/courtroom/plan_court.py`, `src/courtroom/agents.py`, `src/courtroom/mcp_server.py`)**: Plans or rebuttals citing `UNVERIFIED` evidence are deterministically rejected across all providers (including `mock` and `host`), never create `docket.json`, and `plan_court` enforces `require_receipt=True` so forged command exhibits without `.courtroom_data/exhibits/<sha256>.json` receipts cannot pass `plan judge`.
- **CLI Subcommand `--cmd` Collisions & Site Wrapping (`src/courtroom/blind_test.py`, `src/courtroom/evidence.py`, `site/index.html`, `site/styles.css`)**: Fixed `argparse` `dest="cmd"` collisions so `courtroom blind-test verify --cmd ...` and `courtroom bailiff run --cmd ...` execute cleanly, and updated the landing-page CLI panel wrapping.
- **Honest Mock Accounting & Model Defaults (`src/courtroom/opus_client.py`)**: `provider="mock"` now logs `cost_usd: 0.0` (`simulated: true`); `DEFAULT_COURT_MODEL` updated from `"us.anthropic.claude-opus-5-5"` to `"claude-sonnet-4-6"`; CLI/MCP commands default to `--provider auto`.
- **Hearings Wired to `route_law()` & A/B Randomization (`src/courtroom/plan_court.py`, `src/courtroom/court.py`, `src/courtroom/closing.py`)**: All hearings now omit `[SUPERSEDED]` decisions via `route_law()`; `court.py` randomizes `Submission A`/`B` slot order on non-mock runs; `closing.py` distills `require_fix` lessons into `MEMORY_INDEX.json`.

## [0.2.0] - 2026-11-29

### Added

- **Anti-Drift Task Docket & Circuit Breaker (`src/courtroom/docket.py`)**: Tracks approved plan items, `allowed_files`/`forbidden_files`, rolling `O(1)` context packets, 1-line folded completed summaries, and retry circuit breakers (`max_retries`). Auto-created on `plan judge --docket`.
- **3-Level Pluggable System-1 Jury (`src/courtroom/jury.py`)**: Supports zero-API-key `host` delegation, single-key `llm` auto-tiering (`auto_detect_provider_and_models`), optional `jev` (`typesafe-sdk`: `Noul`, `Choice`, `Score` via `agent-courtroom[jev]`), and offline `mock` mode. Integrated into `court.py` for optional high-confidence Trial Fast-Path Triage.
- **Constant-Cost `O(1)` MoE-Style Sparse Law Router & Episodic Memory (`src/courtroom/law.py`)**: Adds `route_law`, `active_only` superseding compaction, file-glob/keyword Top-K scoring, and bounded `MEMORY_INDEX.json` lesson compaction (`record_lesson`, `compact_domain_lessons`).
- **TypeScript / JavaScript Bailiff Verification (`src/courtroom/evidence.py`)**: Extends `verify_ast_citation` to verify JS/JSX/TS/TSX/MJS/CJS functions, classes, methods (`ClassName.method`), interfaces, types, enums, and exported bindings.
- **Zero-Setup Diff Review (`src/courtroom/review_diff.py`) & Lifecycle Hooks (`src/courtroom/hooks.py`)**: Adds `courtroom review-diff` for instant `git diff` governance and `courtroom install-hooks` / `hook-check` for Claude Code, Cursor, and Antigravity.
- **CLI & MCP Server (`0.2.0`)**: Adds CLI commands (`docket`, `jury`, `review-diff`, `install-hooks`, `hook-check`), standalone `tools/courtroom/` wrappers, and 4 new MCP tools (`court_route_law`, `court_docket_checkpoint`, `court_jury_evaluate`, `court_review_diff`).
- **Website (`site/`)**: Redesigned GitHub Pages site (deployed via `.github/workflows/pages.yml`) into a decluttered 5-section layout with an interactive *Without vs. With* checkout walkthrough, Simple / Engineer view switch, System 0/1/2 architecture, worked Case Files, and 2-minute setup.

### Changed

- **Docs (`README.md`, `docs/HOW_IT_WORKS.md`)**: Overhauled `README.md` into a concise, human-authored engineering overview (`review-diff`, zero-key Host Jury, `O(1)` cost escalation, `install-hooks`) and synced `docs/HOW_IT_WORKS.md` with all `0.2.0` modules, CLI commands, and 11 MCP tools.

## [0.1.0] - 2026-11-17

### Added

- **Core Package (`src/courtroom/`)**:
  - `schemas.py`: Structured Pydantic schemas and validation helpers for plans, challenges, rebuttals, verdicts, trials, closing briefs, and rulebooks.
  - `evidence.py` (**The Bailiff**): Deterministic verification for verbatim text/HTML quotes (`verify_quote`), Python AST symbols and line ranges (`verify_ast_citation`), and recorded command exhibits (`run_command_exhibit`, `verify_exhibit`).
  - `opus_client.py`: Provider-agnostic `CourtClient` with SHA-256 disk caching, `ledger.json` spend tracking, hard USD budget enforcement (`BudgetExceededError`), JSON retry-on-parse-failure, and provenance blinding (`blind_payload`).
  - `law.py`: Hierarchical Parts 0–3 Law assembler (`assemble_law`), append-only `owner_decisions.md` validator and recorder, `CASE_LAW.json` precedent management, and `rulebook.json` version bumping.
  - `markdown_compiler.py`: Compiles Markdown/YAML plans and rebuttals into structured JSON artifacts.
  - `agents.py`: Role prompts and schemas for Prosecutor, Public Defender, Plan Judge, Trial Advocates, Trial Judge, and Closing Judge across `architecture`, `software`, and `pipeline` jurisdictions.
  - `plan_court.py`: Step 1 Dual-Advocate Plan Hearing (`challenge` and `judge` commands).
  - `replay_gate.py`: Step 3a zero-cost deterministic replay diff gate and `blast_radius` file contract verifier (`allowed_files` / `forbidden_files`).
  - `run_pipeline.py`: Step 3b rule-driven sample pipeline runner.
  - `court.py`: Step 3c adversarial trial round runner with Bailiff fact-checking, void-ruling retry, appeals, and Party B reuse (`--reuse-b`).
  - `closing.py`: Step 4 closing hearing over grouped round losses with amendment/correction brief support.
  - `report.py`, `list_losses.py`, `show_title.py`, `show_trial.py`: Round inspection and loss-reporting utilities.
  - `build_sample.py`: Sample corpus manifest and workspace generator.
  - `doc_check.py`: Validates `SKILL.md` required sections, unresolved placeholder detection (`--require-rendered`), `owner_decisions.md` append-only format, and `rulebook.json` version/changelog sync.
  - `mcp_server.py`: Zero-dependency stdio JSON-RPC 2.0 MCP server exposing `court_verify_evidence`, `court_assemble_law`, `court_challenge`, `court_judge`, `court_replay_gate`, `court_trial_round`, and `court_closing`.
  - `cli.py`: Unified `courtroom` CLI with `init`, `render-skill`, and subcommand dispatch.
- **Standalone Tool Wrappers (`tools/courtroom/`)**: Direct script entrypoints matching the `SKILL.md` specification.
- **Skill Template & Presets (`skills/courtroom/`)**: Parameterized `SKILL.md` and presets (`software-default.json`, `arch-default.json`, `boe-pipeline.json`).
- **Sample Workspace & Offline Tests**: End-to-end sample workspace (`examples/sample_workspace/`) and offline pytest test suite (`tests/`).
- **Release & CI Infrastructure**: GitHub Actions CI matrix across Linux/Windows and Python 3.11–3.13, `CONTRIBUTING.md`, `CHANGELOG.md`, and `SECURITY.md`.
