# courtroom

Adversarial review, deterministic fact-checking, and anti-drift guardrails for AI coding agents.

[![CI](https://github.com/krishnanvignesh/courtroom/actions/workflows/ci.yml/badge.svg)](https://github.com/krishnanvignesh/courtroom/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)

[Website](https://krishnanvignesh.github.io/courtroom/) · [How it works](docs/HOW_IT_WORKS.md) · [Changelog](CHANGELOG.md)

---

## Why this exists

AI coding agents work well on isolated scripts. On brownfield codebases, sensitive modules, architecture RFCs, and rule pipelines, they fail in predictable ways: they approve their own plans, edit files outside the task, weaken tests or add `@ts-ignore` / `.skip` to pass checks, drop earlier architectural decisions, and cite symbols that do not exist.

Courtroom separates the roles that propose, verify, and decide:

- **The Bailiff (`evidence.py`)** runs in pure Python (`$0.00`, zero LLM). It checks verbatim HTML/text quotes, Python AST and TypeScript/JavaScript symbols (including multiline arrow spans), line ranges, and SHA-256 command receipts in `.courtroom_data/exhibits/`. Unverified citations cause deterministic rejection before any verdict can pass.
- **System-0 Guardrails (`replay_gate.py`, `docket.py`, `jury.py`)** run locally at `$0.00`: `allowed_files` / `forbidden_files` blast-radius enforcement, diff smell & anti-cheating scans (`.skip`, `@ts-ignore`, `as any`, deleted test assertions, secret literals), Python syntax checks, Task Docket tracking, and retry circuit breakers.
- **Prosecutor & Public Defender (`agents.py`, `plan_court.py`)** challenge failure modes, concurrency/security risks, and unnecessary abstractions.
- **Party B (`court.py`, `blind_test.py`)** runs independent extractions in `pipeline` mode or blind black-box spec tests in `software` mode (receiving only the spec, Law, and extracted public interfaces — never Party A's implementation or tests).
- **The Jury (`jury.py`)** performs mid-task alignment, domain-drift, and diff-smell triage using deterministic System-0 checks + Host rubric delegation, a fast LLM, local Ollama/`openai_compat`, or optional TypeSafe Jev.
- **Blinded Judge (`opus_client.py`)** reviews `Submission A` vs. `Submission B` with provenance labels stripped and A/B slot ordering randomized, grounded strictly in Bailiff-verified evidence and active Law.
- **Living Law (`law.py`)** stores append-only owner decisions, case-law precedents, enabled rules, and distilled episodic lessons (`MEMORY_INDEX.json`) in your repository, routed via `O(1)` `route_law()`.

![Without Courtroom vs With Courtroom](assets/before-after.png)

---

## When to use Courtroom (and when to skip it)

| Scenario | Recommended Tier | Why |
|---|---|---|
| **Tiny 1-file fix (`<= 25` diff lines, non-sensitive path)** | **Tier 0 — Fast-Track (`$0.00`)** | `courtroom review-diff` checks syntax, smells, and blast radius locally and exits immediately without plan files. |
| **Greenfield UI / early prototype** | **Skip full hearings** | Heavy multi-file plan ceremony slows down greenfield iteration without catching visual layout issues; rely on normal tests + browser/Playwright checks. |
| **Brownfield feature / API refactor** | **Tier 1 — Lightweight Contract (`courtroom contract`)** | Writes a 15-line `.courtroom_data/contract.yaml` + active `docket.json` in one command to protect untouched modules without 4-file JSON ceremony. |
| **Sensitive paths (`auth`, `billing`, `migrations`, `.github/workflows`), RFCs, or Rule Pipelines** | **Tier 2 — Full Adversarial Court** | Runs Plan Hearing + Bailiff hard-gates + lifecycle hooks + Blind Spec Testing (`blind-test`) or Blinded Trials (`trial`). |

---

## Try it in 30 seconds

Requires Python 3.11+ and [`uv`](https://docs.astral.sh/uv/getting-started/installation/).

```bash
git clone https://github.com/krishnanvignesh/courtroom.git
cd courtroom
uv sync

# Review uncommitted/untracked changes in any repository ($0.00 System-0 + auto Jury)
uv run courtroom review-diff --repo-root /path/to/your-repo

# Verify hooks, skill paths, dotfile/absolute-path normalization, and provider detection
uv run courtroom doctor --dir /path/to/your-repo
```

---

## Connect to your coding agent

All **System-0 deterministic checks** (Bailiff AST/quote/receipt verification, blast-radius hooks, diff smell scans, docket circuit breaker, sparse Law router, replay gate, and Tier-1 contracts) run locally at **`$0.00` with zero API keys**.

For **adversarial LLM roles** (Prosecutor, Public Defender, Party B, Blinded Judge), choose the backend that fits your setup:

- **Host-Subagent / MCP Sampling (`$0` extra API keys — default when no API key is set):**
  `plan challenge`/`judge`, `review-diff --deep`, and `blind-test prepare` run all Bailiff/System-0 checks first and output blinded `awaiting_host_review` prompt packets (or use `sampling/createMessage` if your MCP client supports it). Your coding agent evaluates those prompts inside **fresh isolated subagents** (never self-approving in the coding thread) and records results via `courtroom plan record-challenge` / `record-verdict`.
- **Local OpenAI-Compatible Models (`$0.00` autonomous):**
  Set `OLLAMA_HOST=http://localhost:11434` (or `OPENAI_BASE_URL`) and `OLLAMA_MODEL=qwen2.5-coder:14b` to run adversarial roles locally with zero API fees.
- **Single-Key Auto-Tiering (`--provider auto`):**
  Set `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, or AWS Bedrock credentials; Courtroom automatically routes Jury checks to a fast model (`claude-haiku-4-5` / `gpt-4o-mini`) and Judge calls to a frontier model (`claude-sonnet-4-6` / `gpt-5`).
- **Opt-in Jev Jury or Offline Mock CI:**
  Install `agent-courtroom[jev]` + `TYPESAFE_API_KEY` for ~100ms calibrated `Noul` / `Choice` / `Score` checks, or pass `--provider mock` for deterministic `$0.00` offline CI/demo runs (`cost_usd: 0.0`, `"simulated": true`, still enforcing Bailiff hard-gates).

1. Pick your agent setup:

<details open>
<summary><strong>Claude Code</strong></summary>

```bash
uv run courtroom render-skill --preset software-default --out /path/to/project/.claude/skills/courtroom/SKILL.md
uv run courtroom install-hooks --dir /path/to/project --agent claude-code
claude mcp add courtroom -- uv run --directory /path/to/courtroom courtroom mcp
```
</details>

<details>
<summary><strong>Antigravity</strong></summary>

```bash
# Workspace skill (or ~/.gemini/config/skills/courtroom/SKILL.md globally)
uv run courtroom render-skill --preset software-default --out /path/to/project/.agents/skills/courtroom/SKILL.md
uv run courtroom install-hooks --dir /path/to/project --agent antigravity
```
This writes `.agents/hooks.json` (`PreToolUse` / `Stop` camelCase stdin/stdout schema) and handles absolute Windows/POSIX paths automatically. Add the `mcpServers` block below to `mcp_config.json`.
</details>

<details>
<summary><strong>Cursor</strong></summary>

```bash
uv run courtroom render-skill --preset software-default --out /path/to/project/.cursor/rules/courtroom.mdc
uv run courtroom install-hooks --dir /path/to/project --agent cursor
```
Add the `mcpServers` block below to `.cursor/mcp.json`.
</details>

<details>
<summary><strong>Codex, Windsurf, Cline, or any MCP client</strong></summary>

Add the `mcpServers` block below to your client's MCP configuration.
</details>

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

2. Initialize governance files (`law/`, `plans/`, `tracker.md`, preset-specific `SKILL.md`) or start a lightweight Tier-1 brownfield contract:

```bash
# Full workspace scaffold (presets: software-default, arch-default, boe-pipeline)
uv run courtroom init --dir /path/to/project --preset software-default

# Or Tier-1 lightweight brownfield contract (creates .courtroom_data/contract.yaml + docket.json)
uv run courtroom contract create --goal "Add optional discount" --allowed src/invoice.ts tests/invoice.test.ts --forbidden src/theme.ts
```

---

## How it keeps cost flat (`O(1)`)

```
  Every edit / tool call ──► Layer 0: Bailiff + Diff Smells + Blast-Radius + Circuit Breaker ($0.00, <10ms)
                                │ (fast-track <=25 lines short-circuits here; else passes to Layer 1)
                                ▼
  Milestone / diff check ──► Layer 1: System-1 Jury (Deterministic domain check + Host / Fast LLM / Ollama / Jev)
                                │ (on_track >= 0.70 and aligned -> pass; drift or low-confidence -> escalate)
                                ▼
  High-stakes gates      ──► Layer 2: Prosecutor + Public Defender + Blinded Judge (A/B randomized, cached, capped)
```

- **Task Docket + Circuit Breaker (`docket.py`):** Approved plans and Tier-1 contracts generate `docket.json` tracking `allowed_files`, `forbidden_files`, open items, and `consecutive_failures`. `Stop` hooks refuse early completion while items remain open, and repeated failures trip a circuit breaker (`status="halted"`).
- **MoE-style Sparse Law Routing (`route_law` in `law.py`):** Used in `plan_court`, `court`, `closing`, `docket`, and `review_diff`. Superseded owner decisions (`[SUPERSEDED]`) are omitted from prompts while `owner_decisions.md` stays strictly append-only on disk; global invariants load first as a cache-friendly prefix, followed only by Top-K rules, precedents, and distilled `MEMORY_INDEX.json` lessons matching changed files.
- **Hard budget cap and disk cache (`opus_client.py`):** Every call is SHA-256 cached on disk (`$0.00` on cache hits) and checked against `--budget-usd` before execution (`BudgetExceededError`). Offline `--provider mock` always logs `cost_usd: 0.0` alongside `simulated_cost_usd`.

---

## Reproduce the local sample run (offline `--provider mock`)

Run the 4-step pipeline lifecycle locally against [`examples/sample_workspace/`](examples/sample_workspace/) in offline CI/demo mode (`$0.00` real spend):

```bash
# 1. Plan hearing (Bailiff verifies E1; auto-creates docket.json on approval)
uv run courtroom plan challenge --plan examples/sample_workspace/plans/PLAN-001.json --law-dir examples/sample_workspace/law --provider mock
uv run courtroom plan judge --plan examples/sample_workspace/plans/PLAN-001.json --rebuttal examples/sample_workspace/plans/PLAN-001.rebuttal.json --law-dir examples/sample_workspace/law --docket .courtroom_data/docket.json --provider mock

# 2. Pipeline run + $0.00 replay & blast-radius gate
uv run courtroom run-pipeline --manifest examples/sample_workspace/manifest.json --law-dir examples/sample_workspace/law --out .courtroom_data/ours-r1.json
uv run courtroom replay-gate --baseline examples/sample_workspace/baseline.json --candidate .courtroom_data/ours-r1.json --expect DOC-001.status=GRANTED --plan examples/sample_workspace/plans/PLAN-001.json --changed-files law/rulebook.json

# 3. Evaluation trial + inspection
uv run courtroom trial --ours .courtroom_data/ours-r1.json --manifest examples/sample_workspace/manifest.json --law-dir examples/sample_workspace/law --out .courtroom_data/round-1 --budget-usd 5.0 --provider mock
uv run courtroom report --round .courtroom_data/round-1
uv run courtroom show-trial --round .courtroom_data/round-1 --id DOC-002

# 4. Closing hearing + doc integrity check
uv run courtroom closing --round .courtroom_data/round-1 --brief examples/sample_workspace/BRIEF.json --law-dir examples/sample_workspace/law --tracker examples/sample_workspace/tracker.md --budget-usd 2.0 --provider mock
uv run courtroom doc-check --skill examples/sample_workspace/SKILL.md --law-dir examples/sample_workspace/law --require-rendered
```

---

## Documentation

- [Website](https://krishnanvignesh.github.io/courtroom/) — interactive walkthrough, architecture tiers, CLI & 13 MCP tools
- [How It Works](docs/HOW_IT_WORKS.md) — full architecture, Bailiff receipts & TS/JS spans, Host-Subagent handshake, `O(1)` law routing, CLI & MCP reference
- [Contributing](CONTRIBUTING.md) — development setup and offline test instructions
- [Security](SECURITY.md) — path confinement, provenance blinding, and budget guardrails
- [Changelog](CHANGELOG.md) — release history (`v0.3.0`)
- [License](LICENSE) — MIT
