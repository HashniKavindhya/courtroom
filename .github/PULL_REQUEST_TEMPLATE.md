## Summary

<!-- Describe what changed and why. Link any related issue. -->

## Type of change

- [ ] Bug fix
- [ ] New feature
- [ ] Security / governance guardrail
- [ ] Documentation / website

## Verification

- [ ] `uv run pytest -v` passes locally
- [ ] `uv run python tools/courtroom/doc_check.py --skill skills/courtroom/SKILL.md` passes
- [ ] `uv run python tools/courtroom/doc_check.py --skill examples/sample_workspace/SKILL.md --law-dir examples/sample_workspace/law --require-rendered` passes

## Security & Blast-Radius Checklist

- [ ] No API keys, tokens, `.env`, or `.courtroom_data/` / local state files included
- [ ] Changes are scoped to the minimal set of files needed
- [ ] Repository root path confinement, provenance blinding, and USD budget guardrails remain intact
