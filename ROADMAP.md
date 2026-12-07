# Courtroom Public Roadmap

Courtroom is an **open-source AI harness for coding agents** (MIT License). This roadmap tracks what is already shipped and where collaborators can jump in right now.

---

## Shipped (`v0.1.0` – `v0.3.0`)

- **System-0 Bailiff (`evidence.py`)**: Pure-Python `$0.00` verification of verbatim quotes, Python AST symbols, TypeScript/JavaScript symbols & multiline arrow spans, line ranges, and SHA-256 command receipts (`.courtroom_data/exhibits/`).
- **Anti-Drift Guardrails (`docket.py`, `replay_gate.py`, `jury.py`)**: `allowed_files` / `forbidden_files` blast-radius enforcement, retry circuit breakers, diff smell & anti-cheating scans (`.skip`, `@ts-ignore`, `as any`, deleted assertions, secret literals), and Python syntax validation.
- **Adversarial Court & Blind Testing (`plan_court.py`, `blind_test.py`, `court.py`)**: Prosecutor vs. Public Defender plan hearings, isolated Party B black-box spec testing, and A/B-randomized Blinded Judges.
- **Zero-Key Agent Integration (`hooks.py`, `mcp_server.py`, `review_diff.py`)**: 13 stdio MCP tools, `PreToolUse` / `Stop` hooks for Claude Code, Cursor, and Antigravity, Host-Subagent delegation / MCP Sampling, local Ollama (`openai_compat`), Tier-1 lightweight brownfield contracts (`contract.py`), and `O(1)` MoE-style sparse Living Law routing (`law.py`).

---

## `v0.4.0` — Multi-Language & Ecosystem Expansion (Help Wanted)

| Area | Scope | Difficulty | Starter Entry Point |
|---|---|---|---|
| **Multi-Language Bailiff Parsers** | Extend `verify_ast_citation()` and `extract_public_interfaces()` beyond Python & TS/JS to **Go, Rust, Java, and C#** (zero-dependency or optional tree-sitter). | Medium | [`src/courtroom/evidence.py`](src/courtroom/evidence.py), [`src/courtroom/blind_test.py`](src/courtroom/blind_test.py) |
| **IDE & Agent Hook Adapters** | Add native `install-hooks` / `hook-check` payload formats for **Windsurf, Cline, Aider, and Codex CLI**. | Good First Issue | [`src/courtroom/hooks.py`](src/courtroom/hooks.py) |
| **Reusable GitHub Action PR Reviewer** | Composite action running `courtroom review-diff --json` on PRs and posting a clean check table (blast radius, diff smells, Bailiff receipts, cost). | Good First Issue | [`.github/workflows/`](.github/workflows/) |
| **Community Domain Presets** | Jurisdiction presets + tailored `SKILL.md` templates for `security-audit`, `sql-migrations`, `react-frontend`, and `fastapi-backend`. | Good First Issue | [`skills/courtroom/presets/`](skills/courtroom/presets/) |
| **Open Agent-Drift Benchmark Suite** | Reproducible benchmark tasks measuring blast-radius leaks, test-cheating, and catch rates **with vs. without** an AI harness across models. | Core / Research | [`examples/sample_workspace/`](examples/sample_workspace/) |

---

## `v0.5.0` — Team Law Sharing & Visual Trial Explorer (Exploring)

- **Portable Law Packs**: Share vetted `CASE_LAW.json` precedents and `rulebook.json` rule packs across repositories (e.g., org-wide TypeScript or database migration invariants).
- **Local Trial & Docket Viewer**: Lightweight static report viewer inspecting `.courtroom_data/round-N/` verdicts, Bailiff exhibits, and docket history.

---

## How to claim a roadmap item

1. Pick an item above or browse [**open issues**](https://github.com/krishnanvignesh/courtroom/issues) (`good first issue` / `help wanted`).
2. Leave a quick comment on the issue (or open a **Collaborate / Propose** issue) describing what you'd like to tackle so we avoid duplicate work.
3. Follow the 4-step workflow in [**CONTRIBUTING.md**](CONTRIBUTING.md) and open a focused PR — all tests run offline at `$0.00` using `--provider mock`!
