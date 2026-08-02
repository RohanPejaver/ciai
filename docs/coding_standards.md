# Coding Standards

> **Purpose:** Line-level code style rules, the magic-number/config policy and its two exemptions, and Git commit conventions.
> **Audience:** Anyone writing or reviewing code or commits.
> **Read when:** Before writing code; during the REVIEW step of [workflow.md](workflow.md); before committing.
> **Depends on:** [architecture_decisions.md](architecture_decisions.md) (ADR-08, ADR-12 for the two magic-number exemptions)
> **Depended on by:** [workflow.md](workflow.md), [module_specifications.md](module_specifications.md)

## Table of Contents
- [Python Style Rules](#python-style-rules)
- [Magic-Number Policy](#magic-number-policy)
- [Git Conventions](#git-conventions)

---

## Python Style Rules

- Type hints on every function signature
- Google-style docstrings on every public function
- `pathlib.Path` for all file paths — no raw strings
- 88-char line limit, Black-formatted
- No mutable default arguments

## Magic-Number Policy

No magic numbers — all thresholds and constants live in `config/` YAML (full inventory in [configuration.md](configuration.md)), with one exemption: a value may be a named module-level constant with a citation comment instead of a config entry only if it is either

(a) an externally published standard the project doesn't control (e.g. `TROPOMI_OFFL_QA_THRESHOLD = 0.75`, ESA's number — [architecture_decisions.md](architecture_decisions.md) ADR-08), or

(b) mathematically derived rather than chosen (e.g. `RANDOM_BASELINE_ACCURACY = 0.5` — [architecture_decisions.md](architecture_decisions.md) ADR-12).

Every other threshold — anything reflecting a project judgment call — must be in `config/model_params.yaml` with its rationale documented in the relevant ADR ([architecture_decisions.md](architecture_decisions.md)).

## Git Conventions

- Commit format: `type(scope): description` — e.g. `feat(signal): add wind correction`
- Types: `feat`, `fix`, `data`, `docs`, `test`, `refactor`, `chore`
- Never commit: `.env`, `data/`, `outputs/models/`, `.nc` files, API keys
- Versions: `v0.1.0` = acquisition working | `v0.2.0` = signal built | `v1.0.0` = dashboard ships
