# Contributing to Agent Courtroom

Thank you for collaborating on `agent-courtroom`! We welcome bug reports, new language Bailiff parsers, IDE hook adapters, domain presets, benchmark tasks, documentation improvements, and pull requests.

## Ways to Collaborate Right Now

Check the [**Public Roadmap**](ROADMAP.md) and [**open issues**](https://github.com/krishnanvignesh/courtroom/issues) for scoped tasks:

| Track | Examples | Difficulty | Where to Start |
|---|---|---|---|
| **Domain Presets** | `security-audit`, `sql-migrations`, `react-frontend`, `fastapi-backend` | Good First Issue | [`skills/courtroom/presets/`](skills/courtroom/presets/) |
| **IDE Hook Adapters** | Windsurf, Cline, Aider, Codex CLI formats | Good First Issue | [`src/courtroom/hooks.py`](src/courtroom/hooks.py) |
| **GitHub Action PR Reviewer** | Composite workflow posting diff smells & blast-radius table | Good First Issue | [`.github/workflows/`](.github/workflows/) |
| **Multi-Language Bailiff** | Go, Rust, Java, C# symbol & interface verification | Medium | [`src/courtroom/evidence.py`](src/courtroom/evidence.py) |
| **Agent-Drift Benchmarks** | Reproducible coding tasks comparing with vs. without harness | Core / Research | [`examples/`](examples/) |

## Quick PR Workflow

1. **Comment or open an issue first** (especially for larger features) using our issue forms so we can align on scope early.
2. **Fork & branch** from `main` with a focused change (keep unrelated files untouched).
3. **Run the offline test & integrity checks** below (`$0.00` — no API keys needed).
4. **Open a Pull Request** following [`.github/PULL_REQUEST_TEMPLATE.md`](.github/PULL_REQUEST_TEMPLATE.md).

## Prerequisites

- Python `3.11+`
- [`uv`](https://docs.astral.sh/uv/) for environment and dependency management

## Development Setup

```bash
git clone https://github.com/krishnanvignesh/courtroom.git
cd courtroom
uv sync --dev
```

## Running Tests & Integrity Checks

Run the full offline pytest suite and documentation integrity checks before opening a pull request:

```bash
uv run pytest -v
uv run courtroom doc-check --skill skills/courtroom/SKILL.md
uv run python tools/courtroom/doc_check.py --skill examples/sample_workspace/SKILL.md --law-dir examples/sample_workspace/law --require-rendered
```

All tests in `tests/` run offline using the `mock` provider by default so CI and local checks never incur model API costs.

## Courtroom Governance Conventions

When developing changes in a Courtroom-governed workspace (including dogfooding `agent-courtroom` itself):

1. **Plan Hearing First**: Author a plan (`.json`, `.md`, or `.yaml`) with verifiable evidence items (`E#`) and run `plan_court.py challenge` and `plan_court.py judge` before implementing changes.
2. **Respect Law Precedence (Parts 0–3)**:
   - `owner_decisions.md` is strictly **append-only** (`## YYYY-MM-DD | OD-N`). Never edit or delete prior decisions; supersede them with a new dated entry.
   - Only `ENABLED` rules in `rulebook.json` are binding law (`DISABLED` rules are proposals only). Whenever adding or modifying enabled rules, bump `rulebook.json`'s `version` and add a matching `changelog` entry.
3. **Cite Rules in Tests**: Every test covering governed behavior should cite its governing rule ID, owner decision (`OD-N`), or court precedent.
4. **Scoped Changes**: Format only the files you change, keep local `.courtroom_data/` caches and `ledger.json` uncommitted, and honor any `blast_radius` (`allowed_files` / `forbidden_files`) declared in the approved plan.
