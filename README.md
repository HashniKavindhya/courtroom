<div align="center">

# ⚖️ Courtroom

**The open-source AI harness for coding agents.**
*Stop letting your coding agent grade its own homework.*

[![CI](https://github.com/krishnanvignesh/courtroom/actions/workflows/ci.yml/badge.svg)](https://github.com/krishnanvignesh/courtroom/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/agent-courtroom?color=blue)](https://pypi.org/project/agent-courtroom/)
[![GitHub Stars](https://img.shields.io/github/stars/krishnanvignesh/courtroom?style=flat&logo=github)](https://github.com/krishnanvignesh/courtroom/stargazers)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)
![MCP: 13 Tools](https://img.shields.io/badge/MCP-13%20tools-8a2be2.svg)

[Live Interactive Demo](https://krishnanvignesh.github.io/courtroom/) · [How It Works](docs/HOW_IT_WORKS.md) · [Public Roadmap](ROADMAP.md) · [Contribute](CONTRIBUTING.md)

</div>

![Courtroom AI Harness — Without vs With](assets/before-after.png)

---

## Why an AI harness?

AI coding agents are fast on greenfield scripts—and quietly destructive on real repos. Without a harness around them, they wander into unrelated files, slip in `.skip` or `@ts-ignore` to make tests pass, write assertions against their own buggy code, and forget last week's architectural decisions.

**Courtroom** wraps **Claude Code**, **Cursor**, **Antigravity**, **Codex**, or any **MCP client** in deterministic Python guardrails, adversarial debate, blind spec testing, and `O(1)` repository law—at **`$0` extra API keys**.

---

## Try it in 10 seconds

Requires Python `3.11+` and [`uv`](https://docs.astral.sh/uv/getting-started/installation/). Zero config, `$0.00` local checks:

```bash
# Instant zero-clone diff & anti-cheat check on any git repo:
uvx --from agent-courtroom courtroom review-diff --repo-root /path/to/your-repo
```

<details>
<summary>Or clone locally (plus environment doctor check)</summary>

```bash
git clone https://github.com/krishnanvignesh/courtroom.git
cd courtroom
uv sync

uv run courtroom review-diff --repo-root /path/to/your-repo
uv run courtroom doctor --dir /path/to/your-repo
```
</details>

What a caught shortcut looks like (deterministic `$0.00` System-0 check):

```text
verdict=block layer=system_0_smells files=2 violations=0 smells=2 cost=$0.0000
  SMELL [critical]: Skipped test marker added in 'tests/auth.test.ts'.
  SMELL [high]: Type/lint suppression added in 'src/checkout.ts'.
```

---

## How the harness works

Courtroom runs in strict layers so cheap deterministic Python catches ~70% of failures before an LLM ever wakes up:

| Layer | Role | What it enforces | Cost |
|---|---|---|---|
| **System 0** | **The Bailiff & Hooks** | Verifies Python AST + TS/JS symbols, quotes, SHA-256 receipts, diff smells, file boundaries, and retry limits. | **`$0.00`** (`<10ms`) |
| **System 1** | **Pluggable Jury** | Catches mid-task domain drift and fast-tracks tiny 1-file tweaks (`<=25` lines). | **`$0`** (Host / Ollama) or fast LLM |
| **System 2** | **Adversarial Court** | **Prosecutor** finds risks · **Public Defender** cuts bloat · **Party B** writes blind black-box spec tests · **Blinded Judge** rules A/B randomly. | Cached + hard `--budget-usd` cap |
| **Memory** | **Living Law** | Append-only owner rulings, precedents, and lessons routed sparsely by touched files. | **`O(1)` context** across sessions |

**Right-sized governance:**
- **Tier 0 (`<=25` lines, non-sensitive):** Auto fast-tracks locally via `review-diff` (`$0.00`).
- **Tier 1 (Brownfield features):** One-command `courtroom contract create` locks allowed files + docket without multi-file JSON ceremony.
- **Tier 2 (`auth`, `billing`, `migrations`, RFCs, pipelines):** Full Plan Hearing + `PreToolUse`/`Stop` hooks + Blind Spec-to-Test (`blind-test` / `trial`).

---

## Connect to your coding agent (`$0` extra API keys)

All System-0 deterministic checks run locally at **`$0.00`**. For adversarial LLM roles, Courtroom defaults to **Host-Subagent delegation / MCP Sampling** (`awaiting_host_review` prompt packets evaluated in fresh isolated subagents—never self-approved) or local **Ollama** (`OLLAMA_HOST`), and auto-tiers if you provide `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, or AWS Bedrock (`--provider mock` runs offline at `$0.00` for CI).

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
uv run courtroom render-skill --preset software-default --out /path/to/project/.agents/skills/courtroom/SKILL.md
uv run courtroom install-hooks --dir /path/to/project --agent antigravity
```
Add the `mcpServers` block below to `mcp_config.json`.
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
</details>

<details>
<summary><strong>Start a Tier-1 brownfield contract or full governed workspace</strong></summary>

```bash
# Tier-1 lightweight contract (creates .courtroom_data/contract.yaml + docket.json)
uv run courtroom contract create --goal "Add optional discount" --allowed src/invoice.ts tests/invoice.test.ts --forbidden src/theme.ts

# Or full workspace scaffold (presets: software-default, arch-default, boe-pipeline)
uv run courtroom init --dir /path/to/project --preset software-default
```
</details>

<details>
<summary><strong>Reproduce the 4-step offline sample trial ($0.00 <code>--provider mock</code>)</strong></summary>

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
</details>

---

## Collaborate & contribute

Courtroom is open-source (MIT) and built with the community. If you use AI coding agents every day and want stronger guardrails, we'd love your help on:

- **Go, Rust, Java & C# Bailiff parsers** (`evidence.py`) — extend `$0.00` AST & symbol verification beyond Python and TS/JS.
- **Windsurf, Cline, Aider & Codex hook adapters** (`hooks.py`) — native pre-edit and completion-gate adapters.
- **Community domain presets** (`skills/courtroom/presets/`) — `security-audit`, `sql-migrations`, `react-frontend`, `fastapi-backend`.
- **Reusable GitHub Action** — post PR summary comments with diff smells, blast-radius status, and Bailiff verification counts.
- **Open Agent-Drift Benchmark Suite** — reproducible tasks comparing coding agents with vs. without an AI harness.

Check the [**Public Roadmap**](ROADMAP.md), browse [**open issues**](https://github.com/krishnanvignesh/courtroom/issues), or read [**CONTRIBUTING.md**](CONTRIBUTING.md) to jump in.

> ⭐ **If Courtroom saves you from one sneaky agent regression, please [give the repo a star](https://github.com/krishnanvignesh/courtroom)** — it helps other developers find the project and attracts new contributors!

---

[Live Interactive Demo](https://krishnanvignesh.github.io/courtroom/) · [Architecture Deep Dive](docs/HOW_IT_WORKS.md) · [Public Roadmap](ROADMAP.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md) · [MIT License](LICENSE)
