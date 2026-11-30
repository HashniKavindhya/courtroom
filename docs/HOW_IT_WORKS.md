# How Courtroom Works — Deep Dive

> **Looking for the quick version?** Head back to the [main README](../README.md) or the [project website](https://krishnanvignesh.github.io/courtroom/).
> This document is for people who want to understand *exactly* what happens under the hood: every role, every gate, every file.

---

## Contents

1. [The core idea](#1-the-core-idea)
2. [Architecture](#2-architecture)
3. [The cast: who does what](#3-the-cast-who-does-what)
4. [The 4-step lifecycle](#4-the-4-step-lifecycle)
5. [Living Law (Parts 0–3)](#5-living-law-parts-03)
6. [The Bailiff: deterministic evidence verification](#6-the-bailiff-deterministic-evidence-verification)
7. [Judge provenance blinding](#7-judge-provenance-blinding)
8. [Cost control: cache, ledger, budget caps, reuse](#8-cost-control-cache-ledger-budget-caps-reuse)
9. [Jurisdiction modes](#9-jurisdiction-modes)
10. [End-to-end walkthrough (real output)](#10-end-to-end-walkthrough-real-output)
11. [Plan file format](#11-plan-file-format)
12. [CLI reference](#12-cli-reference)
13. [MCP server reference](#13-mcp-server-reference)
14. [Editor / agent integration details](#14-editor--agent-integration-details)
15. [Repository layout](#15-repository-layout)
16. [FAQ](#16-faq)

---

## 1. The core idea

AI coding agents tend to write a plan, write the code, write the test, and announce *"Everything verified!"* in one optimistic loop. The same model that produced the work is grading the work.

Courtroom replaces that self-certification with an **adversarial process** in which advocacy, fact-checking, and judgment are separate:

| Concern | Who handles it | Trusts LLM prose? |
|---|---|---|
| Finding risks | **Prosecutor** (LLM / Host Subagent) | — |
| Fighting over-engineering | **Public Defender** (LLM / Host Subagent) | — |
| Checking facts & receipts | **The Bailiff** (`evidence.py`, pure Python) | **Never** |
| Diff smells, blast radius & retry loops | **System-0 Guards** (`replay_gate.py`, `docket.py`, `jury.py`, pure Python) | **Never** |
| Mid-task drift & trial triage | **The Jury** (`jury.py`: System-0 + Host / Fast LLM / Ollama / Jev) | Only verified evidence |
| Blind software spec tests | **Party B Blind Tester** (`blind_test.py`: isolated public interfaces only) | Only Bailiff receipts |
| Deciding | **Blinded Judge** (LLM / Host Subagent, A/B slot-randomized) | Only verified evidence |
| Memory across sessions | **Living Law** (`law.py` append-only + `O(1)` sparse router) | — |
| Spend | **CourtClient** (`opus_client.py`) cache + ledger + hard cap | — |

**Tone is not governance.** A persona prompt ("act like a senior engineer") still hallucinates citations under pressure. Courtroom puts the critical checks in deterministic code and refuses `overall: approved` whenever any cited evidence is `UNVERIFIED`.

---

## 2. Architecture

```mermaid
flowchart LR
    subgraph Agent["Your AI agent"]
        A1["Claude Code / Antigravity / Cursor / Codex"]
    end

    subgraph Interface["Interface layer"]
        SK["SKILL.md (preset-tailored template)"]
        CLI["courtroom CLI + review-diff + doctor"]
        MCP["courtroom mcp (13 tools, JSON-RPC 2.0 + Sampling)"]
        HK["hooks.py (.claude / .cursor / .agents/hooks.json)"]
    end

    subgraph Engine["Court engine (src/courtroom)"]
        PC["plan_court.py (Step 1 + Bailiff gate)"]
        CT_TIER["contract.py (Tier-1 lightweight contract)"]
        DK["docket.py (Task Docket + Circuit Breaker)"]
        JR["jury.py (System-0 smells + System-1 Jury)"]
        RG["replay_gate.py (Step 3a, $0)"]
        CT["court.py (Step 3c trials + A/B randomization)"]
        BT["blind_test.py (Software blind spec-to-test)"]
        CL["closing.py (Step 4 + MEMORY_INDEX lessons)"]
        RD["review_diff.py (Zero-setup git + untracked diff)"]
        AG["agents.py (role prompts & schemas)"]
    end

    subgraph Det["Deterministic layer (no LLM)"]
        BA["evidence.py (Bailiff: Python + TS/JS arrows + receipts)"]
        LW["law.py (Parts 0-3 + O(1) MoE Router)"]
        PT["paths.py (Dotfile & abs-path normalization)"]
        DC["doc_check.py + doctor.py"]
        SC["schemas.py (Pydantic)"]
    end

    subgraph Client["CourtClient (opus_client.py)"]
        BL["blind_prompt_context() + blind_payload()"]
        CA["SHA-256 disk cache"]
        LE["ledger.json (real vs simulated cost) + budget cap"]
    end

    subgraph LLM["Model providers"]
        P1["host (2-phase subagent / MCP sampling) · mock ($0 CI)"]
        P2["openai_compat (Ollama) · Anthropic · OpenAI · Bedrock · Jev"]
    end

    A1 --> SK
    A1 --> CLI
    A1 --> MCP
    A1 --> HK
    CLI --> Engine
    MCP --> Engine
    HK --> DK
    DK --> RG
    DK --> JR
    RD --> DK
    RD --> JR
    PC --> DK
    PC --> BA
    CT --> BA
    BT --> BA
    CT --> JR
    PC --> LW
    CT --> LW
    CL --> LW
    DK --> LW
    Engine --> PT
    Engine --> AG
    Engine --> SC
    PC --> Client
    CT --> Client
    BT --> Client
    CL --> Client
    JR --> Client
    BL --> CA --> LE --> LLM
```

**Key design choices**

- **The LLM never has the last word on facts.** Every quote, AST symbol, line range, and command exhibit receipt is checked in Python before a judge sees it. In `plan_court.py`, `UNVERIFIED` evidence forces deterministic rejection across all providers (including `mock` and `host`).
- **Cheap checks run first.** Tier-0 fast-track edits (`<=1` file, `<=25` lines, non-sensitive, no high/critical smells) short-circuit at `$0.00` inside `review_diff.py`.
- **Risk-adaptive governance.** Use Tier-0 (`review-diff`) for trivial edits, Tier-1 (`contract.yaml`) for standard brownfield features, and Tier-2 (`plan` + `blind-test` / `trial`) for sensitive paths, RFCs, and rule pipelines.
- **Provider-agnostic.** `--provider auto` resolves API keys, local Ollama/`OPENAI_BASE_URL`, or two-phase `host` packets cleanly; `--provider mock` runs deterministic offline CI tests (`cost_usd: 0.0`, `"simulated": true`).

---

## 3. The cast: who does what

| Role | Implemented in | Job |
|---|---|---|
| **Prosecutor** | `agents.py` → `plan_court.py` | Attacks failure modes, races, security hazards, migration risks, unpredicted blast radius. |
| **Public Defender** (YAGNI & Simplicity Counsel) | `agents.py` → `plan_court.py` | Attacks speculative abstractions, premature optimization, redundant dependencies, scope creep. |
| **Plan Judge** | `agents.py` → `plan_court.py judge` | Rules per plan item (`approve` / `approve_with_conditions` / `reject`); Bailiff hard-gate forces `reject` on any `UNVERIFIED` citation. |
| **Party B (Generator / Blind Tester)** | `court.py` / `blind_test.py` | Produces an independent extraction (pipeline), RFC critique (architecture), or black-box spec tests from extracted public interfaces only (software). |
| **Advocates A & B** | `court.py` | Opening, rebuttal, optional concessions on each contested item. |
| **The Bailiff** | `evidence.py` | Deterministically verifies quotes, Python AST & TS/JS symbols/arrows, and `.courtroom_data/exhibits/` SHA-256 command receipts (`$0.00`). |
| **The Jury** (System 0 + System 1) | `jury.py` | Runs System-0 diff smell scans (`.skip`, `@ts-ignore`, `as any`, deleted assertions, secrets) and domain-drift checks, plus Host / LLM / Ollama / Jev triage. |
| **Task Docket & Contract** | `docket.py` / `contract.py` | Tracks approved items, `allowed_files`/`forbidden_files`, `O(1)` context packets, Tier-1 `contract.yaml`, and retry circuit breakers (`max_retries`). |
| **Trial Judge** (blinded) | `court.py` | Provenance-neutralized & A/B slot-randomized; must cite a verified `decisive_quote`; void rulings are retried once. |
| **Closing Judge** | `closing.py` | Reviews grouped losses; distills `require_fix` into `MEMORY_INDEX.json`; returns `continue` or `consensus`. |
| **Owner** (you) | `law/owner_decisions.md` | Supreme authority. Append-only decisions override everything. |

---

## 4. The 4-step lifecycle

```mermaid
flowchart LR
    S1["Step 1: Plan Hearing<br/>Prosecutor vs Public Defender<br/>Plan Judge"] -->|approved| S2["Step 2: Implement<br/>exactly the approved plan"]
    S1 -->|rejected| S1
    S2 --> S3a["Step 3a: Replay Gate<br/>$0 diff + blast radius"]
    S3a -->|unpredicted diff| S1
    S3a -->|pass| S3c["Step 3c: Blind Trial<br/>Party A vs Party B<br/>Bailiff + Judge"]
    S3c --> S4["Step 4: Closing Hearing<br/>group every loss"]
    S4 -->|continue| S1
    S4 -->|consensus| DONE["Report to Owner"]
```

| Step | Command | Output | Gate |
|---|---|---|---|
| 1. Plan hearing | `plan_court.py challenge` → `plan_court.py judge` | `PLAN-NNN.challenge.json`, `PLAN-NNN.verdict.json` | No code until `overall: approved` |
| 2. Implement | (your agent) | Code / rule changes + rulebook version bump | Only what the plan says |
| 3a. Replay gate | `replay_gate.py` | pass/fail, diffs, blast-radius violations | Any unpredicted diff fails. `$0.00` |
| 3b. Pipeline run | `run_pipeline.py` | `ours-rN.json` | — |
| 3c. Trial round | `court.py` | `round-N/` trials, report | Standing success baseline |
| 4. Closing | `closing.py` | closing verdict, tracker update | Every loss in exactly one group |

**Standing success baseline** (each round must satisfy):
`party_a_fully_correct >= previous_round`, `accepted_but_wrong == 0`, `rule_tuning_score >= previous_round`.

---

## 5. Living Law (Parts 0–3)

`law.assemble_law()` builds the active law in strict precedence order:

| Part | File | Rules |
|---|---|---|
| **0 — Owner decisions** | `owner_decisions.md` | Dated `## YYYY-MM-DD \| OD-N` blocks. **Append-only** — editing or deleting an earlier entry fails `doc_check.py` and `validate_owner_decisions_append_only`. New decisions supersede old ones without rewriting them. |
| **1 — Case law** | `CASE_LAW.json` | Binding precedents decided by the court under owner delegation (`"decided by the court under OD-1"`). Holdings stay narrow. |
| **2 — Rulebook** | `rulebook.json` | Only `enabled: true` rules are law. Disabled rules are listed separately under *DISABLED PROPOSALS — NOT LAW*. Version and changelog must stay in sync. |
| **3 — Conventions** | `conventions.md` | Engineering and formatting conventions (e.g., *"Format only the files you change"*). |

This is what stops "rule drift": old decisions can't be silently rewritten, and draft rules can't leak into production behavior.

### `O(1)` MoE-Style Sparse Law Routing & Memory Compaction

As a repository grows to dozens of owner decisions and hundreds of precedents/rules, injecting the full law text into every prompt gets expensive. `law.py` keeps context size bounded:

- **Active-only prompt compaction (`assemble_law(..., active_only=True)`):** Omits `[SUPERSEDED]` decisions from prompts while leaving `owner_decisions.md` strictly append-only on disk.
- **Top-K sparse activation (`route_law`):** Places `global: true` / `scope: "*"` invariants first as a cache-friendly prefix, then scores scoped precedents, enabled rules, and episodic lessons (`MEMORY_INDEX.json`) by file-glob match + keyword overlap, activating only the top `top_k` entries under a hard `max_chars` cap.
- **Episodic deduplication (`record_lesson` / `compact_domain_lessons`):** Stores 1-line distilled lessons per scope, deduplicates normalized repeats, and trims oldest entries beyond `max_per_scope`.

---

## 6. The Bailiff: deterministic evidence verification

Source: [`src/courtroom/evidence.py`](../src/courtroom/evidence.py) and [`src/courtroom/paths.py`](../src/courtroom/paths.py)

| Function | What it verifies |
|---|---|
| `verify_quote` | Strips HTML tags, unescapes entities, collapses whitespace, enforces a 4-char minimum, and checks the exact substring exists — returning the match offset. |
| `verify_ast_citation` | Resolves paths safely inside `repo_root` (`relative_to` blocks `../` traversal; `normalize_rel_path` preserves `.gitignore`/`.github/workflows`). Validates `L10-L25` ranges, parses Python ASTs, and verifies TS/JS symbols including multiline implicit-return arrow functions across `.js`, `.jsx`, `.ts`, `.tsx`, `.mjs`, `.cjs`. |
| `run_command_exhibit` / `verify_exhibit` | Runs a bounded command (`courtroom bailiff run`), writes SHA-256 receipts to `.courtroom_data/exhibits/<sha256>.json`, and verifies receipt integrity without trusting unbacked self-reports (`require_receipt=True`). |

If a Trial Judge rules with an `UNVERIFIED` or missing `decisive_quote` (and no advocate conceded), `court.py` marks it a **void ruling** and retries once with explicit Bailiff feedback. In `plan_court.py`, any `UNVERIFIED` item citation triggers deterministic rejection regardless of provider.

---

## 7. Judge provenance blinding & A/B slot randomization

Source: `blind_payload()` and `blind_prompt_context()` in [`src/courtroom/opus_client.py`](../src/courtroom/opus_client.py)

Before any prompt reaches `plan_judge`, `trial_judge`, or `closing_judge`:

| Original | Becomes |
|---|---|
| `Party A (production)` | `Submission A` |
| `Party B (independent)` | `Submission B` |
| `ours (production)` / `production output` | `Submission A` |
| `ours_a` / `ours` | `submission_a` |

`blind_prompt_context()` preserves verbatim `source_text` and `diff_excerpt` fields untouched while blinding metadata/submissions. On live and host trial rounds, `court.py` also deterministically hashes `round_id:doc_id` to randomize `Submission A`/`B` slot ordering (and maps verdicts back) to prevent position bias.

---

## 8. Cost control: cache, ledger, budget caps, reuse

- **Disk cache** — every call is keyed by SHA-256 of `(model, role, schema_name, system_prompt, user_prompt)`. Cache hits cost `$0.00`.
- **Honest ledger** — paid providers record real `cost_usd` in `ledger.json`; `--provider mock`, `host`, and local `localhost` `openai_compat` record `cost_usd: 0.0` (with `simulated_cost_usd` & `simulated: true` tracked separately for offline mock budget-cap tests).
- **Hard cap** — before every uncached call, `CourtClient` checks `current_spend() + estimate_cost(...) > budget_usd` and raises `BudgetExceededError` *before* spending.
- **Cross-round reuse & `route_law()`** — `plan_court.py`, `court.py`, and `closing.py` all default to `route_law(..., active_only=True, include_disabled=False)`, omitting `[SUPERSEDED]` decisions and keeping prompt size `O(1)`.
- **3-Tier risk-adaptive escalation** — Layer 0 (`$0.00` Bailiff + smells + blast-radius + fast-track `<=25` lines) catches errors before any model call; Tier 1 (`contract.yaml`) skips 4-file JSON ceremony on standard brownfield tasks; Tier 2 (`host` two-phase subagent handshake / MCP sampling / Ollama / API keys / optional Jev) guards high-risk plans and contested trials.

---

## 9. Jurisdiction modes

| Mode | Party A submits | Party B produces | Key gate | Preset |
|---|---|---|---|---|
| `software` | Application code, APIs, tests | Blind spec-to-test assertions written only from `PLAN-NNN` + law | `allowed_files` / `forbidden_files` blast-radius gate | `software-default` |
| `architecture` | RFCs, service boundaries, data models | Independent architecture critique | Prosecutor vs Public Defender + `CASE_LAW.json` | `arch-default` |
| `pipeline` | Corpus outputs (`ours-rN.json`) | Independent oracle extraction | `$0` replay diff + loss clustering | `boe-pipeline` |

Web development uses `software` mode — the blast-radius gate is particularly useful for keeping a UI change from touching auth, payments, or migrations.

---

## 10. End-to-end walkthrough (real output)

Everything below comes from running the lifecycle locally on [`examples/sample_workspace/`](../examples/sample_workspace/).

**Scenario**

- [`DOC-001.html`](../examples/sample_workspace/docs/DOC-001.html): *"Notice 2026-10: Permit #A-100 is **GRANTED** for Offshore Block 4."*
- [`DOC-002.html`](../examples/sample_workspace/docs/DOC-002.html): *"Notice 2026-11: Application #B-202 is **REVOKED** due to expired bond."*
- Owner decision [`OD-1`](../examples/sample_workspace/law/owner_decisions.md): *"Production output must never publish a status contradicted by the verbatim source notice."*
- Precedent [`PREC-001`](../examples/sample_workspace/law/CASE_LAW.json): *"Explicit GRANTED dispositions override generic notice defaults."*
- [`rulebook.json`](../examples/sample_workspace/law/rulebook.json) `v0.2.0`: `R-NOTICE-DEFAULT` (enabled), `R-GRANT` (enabled), `R-REVOKE-PROPOSAL` (**disabled** — a proposal, not law).

### Step 1 — Plan hearing

[`PLAN-001.json`](../examples/sample_workspace/plans/PLAN-001.json) declares `allowed_files: ["law/rulebook.json"]`, `forbidden_files: ["law/owner_decisions.md"]`, `expected_deltas: {"DOC-001.status": "GRANTED"}` and cites exhibit `E1`. Prosecutor (`OBJ-1`) and Public Defender (`OBJ-2`) both object; [`PLAN-001.rebuttal.json`](../examples/sample_workspace/plans/PLAN-001.rebuttal.json) answers them; the Bailiff verifies `E1`; verdict `overall=approved`.

<p align="center"><img src="../assets/step1-plan-hearing.png" width="900" alt="Step 1 plan hearing output"></p>

### Step 2 — Scoped implementation

Only the approved change is applied: `R-GRANT` enabled in `law/rulebook.json`, version bumped to `0.2.0` with a changelog entry.

### Step 3 — Replay gate and blind trial

`replay_gate.py` (`$0.00`): `DOC-001.status PENDING → GRANTED` as predicted; `unpredicted_diffs=[]`; `blast_radius_violations=[]`.

`court.py` (offline `--provider mock` cost **`$0.0000`** real / **`~$0.0620`** simulated):
- `DOC-001`: Party A and B agree on `GRANTED` — no judge call needed.
- `DOC-002`: Party A says `PENDING` (because `R-REVOKE-PROPOSAL` is disabled); Party B says `REVOKED`. The Bailiff verifies offsets `0` and `38`; the blinded judge awards Party B citing *"REVOKED due to expired bond."*

<p align="center"><img src="../assets/step3-bailiff-and-trial.png" width="900" alt="Step 3 replay gate and trial output"></p>

### Step 4 — Closing hearing

Remaining losses are grouped in [`BRIEF.json`](../examples/sample_workspace/BRIEF.json). `report.py`: 1 agreement, 1 contested, `ACCEPTED-but-wrong: 0`, rule-tuning score `50.0%`, baseline `PASS`. `closing.py` returns `decision: continue` → *"Submit PLAN-002 to enable R-REVOKE-PROPOSAL in derive stage."* `doc_check.py --require-rendered` → `passed=True`.

<p align="center"><img src="../assets/step4-closing-and-law.png" width="900" alt="Step 4 closing and doc check output"></p>

### Reproduce it yourself

```bash
# Step 1: plan hearing (offline --provider mock)
uv run python tools/courtroom/plan_court.py challenge --plan examples/sample_workspace/plans/PLAN-001.json --law-dir examples/sample_workspace/law --provider mock
uv run python tools/courtroom/plan_court.py judge --plan examples/sample_workspace/plans/PLAN-001.json --rebuttal examples/sample_workspace/plans/PLAN-001.rebuttal.json --law-dir examples/sample_workspace/law --provider mock

# Step 3a/3b: pipeline run + $0 replay gate
uv run python tools/courtroom/run_pipeline.py --manifest examples/sample_workspace/manifest.json --law-dir examples/sample_workspace/law --out .courtroom_data/ours-r1.json
uv run python tools/courtroom/replay_gate.py --baseline examples/sample_workspace/baseline.json --candidate .courtroom_data/ours-r1.json --expect DOC-001.status=GRANTED --plan examples/sample_workspace/plans/PLAN-001.json --changed-files law/rulebook.json

# Step 3c: trial round + inspection
uv run python tools/courtroom/court.py --ours .courtroom_data/ours-r1.json --manifest examples/sample_workspace/manifest.json --law-dir examples/sample_workspace/law --out .courtroom_data/round-1 --budget-usd 5.0 --provider mock
uv run python tools/courtroom/report.py --round .courtroom_data/round-1
uv run python tools/courtroom/list_losses.py --round .courtroom_data/round-1
uv run python tools/courtroom/show_trial.py --round .courtroom_data/round-1 --id DOC-002

# Step 4: closing hearing + doc integrity
uv run python tools/courtroom/closing.py --round .courtroom_data/round-1 --brief examples/sample_workspace/BRIEF.json --law-dir examples/sample_workspace/law --tracker examples/sample_workspace/tracker.md --budget-usd 2.0 --provider mock
uv run python tools/courtroom/doc_check.py --skill examples/sample_workspace/SKILL.md --law-dir examples/sample_workspace/law --require-rendered
```

---

## 11. Plan file format

Plans can be `.json`, `.md`, or `.yaml` (`markdown_compiler.py` compiles Markdown/YAML into validated JSON).

```json
{
  "plan_id": "PLAN-001",
  "mode": "software",
  "goal": "One-sentence goal.",
  "blast_radius": {
    "allowed_files": ["src/api/rate_limit.py", "tests/test_rate_limit.py"],
    "forbidden_files": ["src/billing/**", "migrations/**"],
    "expected_deltas": {}
  },
  "items": [
    {
      "id": "ITEM-1",
      "title": "Short title",
      "change": "What will change",
      "rationale": "Why — cite law / precedent",
      "evidence_ids": ["E1"],
      "risks": ["Known risk"],
      "verification": "How we will prove it worked"
    }
  ],
  "evidence": [
    { "id": "E1", "source": "src/api/routes.py", "finding": "…", "ast_ref": "Router.handle" }
  ]
}
```

A rebuttal answers every objection with `stance: "concede"` (plus `amendment`) or `stance: "defend"` (plus existing `evidence_ids`).

---

## 12. CLI reference

| Command | What it does |
|---|---|
| `courtroom init --dir PATH --preset NAME` | Scaffold `law/`, `plans/`, `tracker.md`, and preset-specific `SKILL.md`. |
| `courtroom render-skill --preset NAME --out PATH` | Render `SKILL.md` (override with `--project`, `--system`, `--prod-model`, `--court-model`, `--skill-path`, `--court-code-dir`). |
| `courtroom contract create \| check \| show …` | Manage lightweight Tier-1 brownfield `.courtroom_data/contract.yaml` + `docket.json`. |
| `courtroom plan challenge \| judge \| record-challenge \| record-verdict …` | Step 1 plan hearing (`host` two-phase handshake, `--provider auto/mock/...`, `--docket`). |
| `courtroom bailiff run \| verify …` | Run command exhibits sealed in `.courtroom_data/exhibits/` or verify AST/quote citations. |
| `courtroom blind-test prepare \| generate \| verify …` | Software-mode blind spec-to-test trial runner using extracted public interfaces only. |
| `courtroom docket create \| progress \| checkpoint \| complete-check \| show …` | Manage the anti-drift Task Docket and retry circuit breaker. |
| `courtroom jury detect \| drift \| fast-track …` | Inspect resolved Jury backend (`host`/`llm`/`jev`/`mock`), run drift/smell check, or check fast-track triage. |
| `courtroom review-diff [--staged \| --diff-file PATH] [--deep] …` | Zero-setup adversarial review of git + untracked diffs (System-0 smells + fast-track + Jury). |
| `courtroom install-hooks --dir PATH --agent {claude-code,cursor,antigravity,all}` | Install idempotent `PreToolUse`/`Stop` lifecycle hooks (`.agents/hooks.json` for Antigravity). |
| `courtroom hook-check --event {pre-edit,post-edit,stop} [--stdin] [--format …]` | Non-blocking hook entrypoint supporting Antigravity JSON decisions and absolute paths. |
| `courtroom doctor [--dir PATH]` | Verify Python, hooks, skills, provider auto-detection, and dotfile/absolute-path self-test. |
| `courtroom replay-gate …` | Step 3a `$0` diff + blast-radius gate. |
| `courtroom run-pipeline …` | Step 3b sample pipeline run. |
| `courtroom trial [--jury-provider ...] …` | Step 3c adversarial trial round (A/B slot-randomized, sparse Law routed). |
| `courtroom closing …` | Step 4 closing hearing (auto-distills `require_fix` into `MEMORY_INDEX.json`). |
| `courtroom report \| losses \| show-title \| show-trial …` | Round inspection. |
| `courtroom law [--route --changed-files ... --active-only] …` | Print assembled Parts 0–3 law or run the `O(1)` sparse MoE router. |
| `courtroom build-sample …` | Build a sample manifest. |
| `courtroom doc-check …` | Validate `SKILL.md`, placeholders, append-only decisions, rulebook sync. |
| `courtroom mcp` | Start the stdio MCP server (13 tools + optional `sampling/createMessage`). |

Common flags on model commands: `--provider {auto,mock,host,bedrock,anthropic,openai,openai_compat}`, `--model`, `--budget-usd`, `--ledger`, `--cache-dir`, `--repo-root`.

The same scripts are available as standalone wrappers in [`tools/courtroom/`](../tools/courtroom/).

---

## 13. MCP server reference

`courtroom mcp` is a zero-dependency stdio JSON-RPC 2.0 server exposing 13 tools (and optional `sampling/createMessage`):

| Tool | Maps to |
|---|---|
| `court_verify_evidence` | The Bailiff (`evidence.py`) |
| `court_assemble_law` | `law.assemble_law` |
| `court_route_law` | `law.route_law` (`O(1)` MoE sparse router) |
| `court_challenge` | `plan_court.py challenge` |
| `court_judge` | `plan_court.py judge` (with `repo_root`, `docket_path`, Bailiff gate) |
| `court_contract` | `contract.py` (`create` / `check`) |
| `court_blind_test` | `blind_test.py` (`prepare` / `generate` / `verify`) |
| `court_docket_checkpoint` | `docket.check_checkpoint` / `check_completion_gate` |
| `court_jury_evaluate` | `JuryClient.evaluate_drift` |
| `court_review_diff` | `review_diff.review_diff` |
| `court_replay_gate` | `replay_gate.py` |
| `court_trial_round` | `court.py` |
| `court_closing` | `closing.py` |

---

## 14. Editor / agent integration details

All integrations use the same MCP block:

```json
{
  "mcpServers": {
    "courtroom": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/courtroom", "courtroom", "mcp"]
    }
  }
}
```

| Agent | Skill location | Hooks & MCP registration |
|---|---|---|
| **Antigravity** | `.agents/skills/courtroom/SKILL.md` (or `~/.gemini/config/skills/courtroom/SKILL.md`) | `install-hooks --agent antigravity` (`.agents/hooks.json`); add MCP block to `mcp_config.json` |
| **Claude Code** | `.claude/skills/courtroom/SKILL.md` | `install-hooks --agent claude-code` (`.claude/settings.json`); `claude mcp add courtroom -- uv run --directory /path/to/courtroom courtroom mcp` |
| **Cursor** | `.cursor/rules/courtroom.mdc` | `install-hooks --agent cursor` (`.cursor/hooks.json`); add MCP block to `.cursor/mcp.json` |
| **Codex / Windsurf / Cline / custom** | Your agent's instructions file | Add block to the client's MCP config |

Render the skill with:

```bash
uv run courtroom render-skill --preset software-default --out <skill-location>
```

---

## 15. Repository layout

| Path | Purpose |
|---|---|
| [`src/courtroom/`](../src/courtroom/) | Core library: Bailiff, path normalizer, law assembly/router, `CourtClient`, hearings, blind spec tester, lightweight contracts, replay gate, hooks, doctor, MCP server, CLI |
| [`tools/courtroom/`](../tools/courtroom/) | Standalone script wrappers matching the `SKILL.md` spec |
| [`skills/courtroom/`](../skills/courtroom/) | Parameterized `SKILL.md` template, preset templates (`software-default`, `arch-default`), & presets |
| [`examples/sample_workspace/`](../examples/sample_workspace/) | End-to-end sample used above |
| [`site/`](../site/) | Source of the GitHub Pages website |
| [`assets/`](../assets/) | Images used in docs |
| [`tests/`](../tests/) | Offline pytest suite (including `test_claims_contract.py`) |

---

## 16. FAQ

**Do I need extra API keys to use Courtroom?**
No. System-0 checks (Bailiff AST/quote/receipt verification, diff smells, blast-radius hooks, replay gate, and contracts) run locally at `$0.00`. Adversarial roles run via two-phase Host-Subagent packets (`awaiting_host_review`), MCP sampling, or local Ollama (`OLLAMA_HOST`). Use `--provider mock` for deterministic offline CI runs (`cost_usd: 0.0`, `simulated: true`).

**Can I write plans in Markdown, or skip plans on small changes?**
Yes — `.md` and `.yaml` plans and rebuttals compile to validated JSON. Tiny isolated 1-file edits (`<=25` lines) fast-track automatically at Layer 0 in `review-diff`, and brownfield features can use lightweight `courtroom contract create` instead of 4-file JSON hearings.

**Isn't this a lot of process for a greenfield prototype?**
Skip full hearings for greenfield UI prototyping where normal runtime/Playwright checks matter most. Courtroom pays off on brownfield multi-module edits, sensitive paths (`auth`, `billing`, `migrations`), architecture RFCs, and rule pipelines.

**How is this different from a persona skill ("be a senior dev")?**
Persona prompts shape *style*. Courtroom enforces *governance*: opposing advocates, Python-verified evidence, a `$0` blast-radius gate, and append-only case law across sessions. You can put style preferences in Part 3 `conventions.md` and keep both.
