# courtroom

Adversarial review, deterministic fact-checking, and anti-drift guardrails for AI coding agents.

[![CI](https://github.com/krishnanvignesh/courtroom/actions/workflows/ci.yml/badge.svg)](https://github.com/krishnanvignesh/courtroom/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)

[Website](https://krishnanvignesh.github.io/courtroom/) · [How it works](docs/HOW_IT_WORKS.md) · [Changelog](CHANGELOG.md)

---

## Why this exists

AI coding agents work well on isolated scripts. On multi-module codebases, web apps, and data pipelines, they fail in predictable ways: they approve their own plans, edit files outside the task, write tests that mirror their own bugs, drop architectural decisions from earlier sessions, and cite files or symbols that do not exist.

Courtroom separates the roles that propose, verify, and decide:

- **Prosecutor** challenges failure modes, concurrency issues, security risks, and side effects.
- **Public Defender** challenges unnecessary abstractions, extra dependencies, and scope creep.
- **The Bailiff** (`evidence.py`) runs in plain Python without an LLM. It checks verbatim HTML/text quotes, Python AST and TypeScript/JavaScript symbols, line ranges, and SHA-256 command outputs. Unverified citations are discarded before any judge sees them.
- **The Jury** (`jury.py`) runs fast mid-task drift checks and high-confidence trial triage using your existing agent subscription, a fast model on your API key, or optional TypeSafe Jev (`Noul` / `Choice` / `Score`).
- **Blinded Judge** (`opus_client.py`) reviews `Submission A` vs. `Submission B` with provenance labels stripped, grounded strictly in verified evidence and active law.
- **Living Law** (`law.py`) stores append-only owner decisions, case-law precedents, enabled rules, and engineering conventions as versioned files in your repository.

![Without Courtroom vs With Courtroom](assets/before-after.png)

---

## Try it in 30 seconds

Requires Python 3.11+ and [`uv`](https://docs.astral.sh/uv/getting-started/installation/). No external API key is needed; offline `--provider mock` runs at `$0.00`.

```bash
git clone https://github.com/krishnanvignesh/courtroom.git
cd courtroom
uv sync

# Review uncommitted changes in any repository (or pass --staged / --diff-file)
uv run courtroom review-diff --repo-root /path/to/your-repo
```

---

## Connect to your coding agent (zero extra API keys required)

Courtroom works out of the box with subscription-based agents (Claude Code, Antigravity, Cursor, Codex). In its default `host` mode, Courtroom runs all deterministic Python checks locally (`$0.00`) and hands compact structured rubrics back to your host agent.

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
uv run courtroom render-skill --preset software-default --out ~/.gemini/antigravity/skills/courtroom/SKILL.md
uv run courtroom install-hooks --dir /path/to/project --agent antigravity
```
Add the `mcpServers` block below to your `mcp_config.json`.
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

2. Initialize governance files (`law/`, `plans/`, `tracker.md`, `SKILL.md`) in your project:

```bash
uv run courtroom init --dir /path/to/project --preset software-default
```

Presets: `software-default` (backends, APIs, web apps, migrations), `arch-default` (RFCs and service boundaries), `boe-pipeline` (extraction and classification pipelines).

### 3-level Jury and provider configuration

- **Level 0 — Host mode (default when no API keys are set):** Runs deterministic checks locally and returns structured rubrics to your coding agent. Zero extra accounts or keys.
- **Level 1 — Single-key auto-tiering:** If `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, or AWS Bedrock credentials are present, Courtroom automatically routes fast Jury checks to a smaller model (`claude-haiku-4-5` / `gpt-4o-mini`) and reserves frontier models for contested Judges.
- **Level 2 — Opt-in Jev Jury:** Install `pip install "agent-courtroom[jev]"` and set `TYPESAFE_API_KEY` to run ~100ms calibrated `Noul` / `Choice` / `Score` checks via TypeSafe Jev. Use `--provider mock` for deterministic `$0.00` CI runs.

---

## How it keeps cost flat (`O(1)`)

Running multiple review roles should not multiply token spend or grow with conversation length:

```
  Every edit / tool call ──► Layer 0: Bailiff + Blast-Radius + Circuit Breaker ($0.00, <10ms)
                                │ (passes)
                                ▼
  Milestone checkpoints  ──► Layer 1: System-1 Jury (Host / Fast Model / Jev)
                                │ (on_track >= 0.90 -> continue; hung or low-confidence -> escalate)
                                ▼
  High-stakes gates      ──► Layer 2: Prosecutor + Public Defender + Blinded Judge (cached, capped)
```

- **Task Docket + Circuit Breaker (`docket.py`):** Approved plans generate a `docket.json` tracking `allowed_files`, `forbidden_files`, open items, and `consecutive_failures`. Agents cannot declare completion while approved items remain open, and repeated failures trip a circuit breaker (`status="halted"`) instead of looping.
- **MoE-style Sparse Law Routing (`route_law` in `law.py`):** Superseded decisions (`[SUPERSEDED]`) are omitted from prompts while `owner_decisions.md` stays strictly append-only on disk. Global invariants load first as a cache-friendly prefix, followed only by Top-K rules, precedents, and bounded `MEMORY_INDEX.json` lessons matching the files being touched.
- **Hard budget cap and disk cache (`opus_client.py`):** Every model call is keyed by SHA-256 on disk (`$0.00` on cache hits) and checked against `--budget-usd` before execution (`BudgetExceededError`).

---

## Where it helps

| Task | Without Courtroom | With Courtroom |
|---|---|---|
| **Web checkout refactor** | Agent drops `savedCardId` and writes unit tests against its own new payload | Blinded Party B writes assertions from the spec alone; TypeScript Bailiff verifies symbols |
| **Backend API feature** | Rate-limit PR also modifies `src/billing/webhooks.py` | `pre-edit` hook and `$0.00` blast-radius gate block edits outside `allowed_files` |
| **Architecture RFC** | Proposes Kafka + 3 services for ~1,200 events/day | Public Defender cites recorded throughput exhibit; Postgres outbox wins and persists in `CASE_LAW.json` |
| **Data pipeline rule** | Draft proposal leaks into output; 1 in 10 records misclassified | Disabled rules stay out of active law; contested docs go to a blinded trial with verified source quotes |

Interactive walkthrough on the [project website](https://krishnanvignesh.github.io/courtroom/#compare).

---

## Reproduce the local sample run

Run the 4-step lifecycle locally against [`examples/sample_workspace/`](examples/sample_workspace/) completely offline (`$0.00`):

```bash
# 1. Plan hearing (auto-creates docket.json on approval)
uv run courtroom plan challenge --plan examples/sample_workspace/plans/PLAN-001.json --law-dir examples/sample_workspace/law
uv run courtroom plan judge --plan examples/sample_workspace/plans/PLAN-001.json --rebuttal examples/sample_workspace/plans/PLAN-001.rebuttal.json --law-dir examples/sample_workspace/law --docket .courtroom_data/docket.json

# 2. Pipeline run + $0.00 replay & blast-radius gate
uv run courtroom run-pipeline --manifest examples/sample_workspace/manifest.json --law-dir examples/sample_workspace/law --out ours-r1.json
uv run courtroom replay-gate --baseline examples/sample_workspace/baseline.json --candidate ours-r1.json --expect DOC-001.status=GRANTED --plan examples/sample_workspace/plans/PLAN-001.json --changed-files law/rulebook.json

# 3. Evaluation trial + inspection
uv run courtroom trial --ours ours-r1.json --manifest examples/sample_workspace/manifest.json --law-dir examples/sample_workspace/law --out round-1 --budget-usd 5.0
uv run courtroom report --round round-1
uv run courtroom show-trial --round round-1 --id DOC-002

# 4. Closing hearing + doc integrity check
uv run courtroom closing --round round-1 --brief examples/sample_workspace/BRIEF.json --law-dir examples/sample_workspace/law --tracker examples/sample_workspace/tracker.md --budget-usd 2.0
uv run courtroom doc-check --skill examples/sample_workspace/SKILL.md --law-dir examples/sample_workspace/law --require-rendered
```

---

## Documentation

- [Website](https://krishnanvignesh.github.io/courtroom/) — visual overview, interactive *Without vs. With* walkthrough, and case files
- [How It Works](docs/HOW_IT_WORKS.md) — full architecture, Bailiff rules, `O(1)` law routing, CLI reference, and all 11 MCP tools
- [Contributing](CONTRIBUTING.md) — development setup and offline test instructions
- [Security](SECURITY.md) — path confinement, provenance blinding, and budget guardrails
- [Changelog](CHANGELOG.md) — release history (`v0.2.0`)
- [License](LICENSE) — MIT
