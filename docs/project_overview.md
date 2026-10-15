# Project Overview

> **Purpose:** What CIAI is, why it exists, current status, and how to frame it narratively.
> **Audience:** New contributors, AI agents starting cold, anyone orienting to the project.
> **Read when:** First read for any task; when writing anything narrative or portfolio-facing.
> **Depends on:** —
> **Depended on by:** All other documents (sets shared context).

## Table of Contents
- [What This Project Is](#what-this-project-is)
- [Why This Project Exists](#why-this-project-exists-the-causal-chain)
- [Framing This Project](#framing-this-project)

---

## What This Project Is

**Name:** China Industrial Activity Index (CIAI)
**One-line:** A daily alternative economic indicator derived from Sentinel-5P satellite NO₂ emissions over 4 Chinese industrial clusters, validated against China PMI releases.
**Purpose:** Quantitative research portfolio piece demonstrating alternative data sourcing, geospatial signal processing, and economic nowcasting.
**Runtime:** Google Colab (primary). **Python 3.12** — the tested and locked environment ([architecture_decisions.md](architecture_decisions.md) ADR-22); `requires-python` declares a `>=3.11` floor, but 3.12 is what CI runs and what Colab ships. Earlier development ran on 3.9 and no longer does. All data from free public APIs.
**Status:** Every pipeline module for Phases 1–5 is written and unit-tested (`src/model.py`, `validation.py`, `viz.py` landed with ADR-29…ADR-34). **No phase gate past Phase 0 is met**, because the gates are measurements and the full acquisition has not been run — only staged pilot data is on disk. Phases 3 and 4 in particular are *code-complete and measurement-blocked*: on pilot data the temporal split is empty by construction, which is the correct result and not a defect. Per-item status with evidence: [HANDOFF.md](HANDOFF.md); gate definitions: [implementation_roadmap.md](implementation_roadmap.md).

## Local Setup

Dependencies are pinned in `requirements.lock`, compiled from `pyproject.toml` by `uv`. Install from the lock, not from `pyproject.toml` directly — installing from `pyproject.toml` re-resolves and defeats the pin.

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.lock
.venv/bin/pip install -e . --no-deps
.venv/bin/pytest -q
```

Adding or changing a dependency means editing `pyproject.toml` and regenerating the lock, with the uv the lock installed into `.venv` — CI fails if the two drift apart. The lock is resolved as of the `exclude-newer` date in `pyproject.toml`; move that date only to upgrade dependencies ([ADR-43](architecture_decisions.md#adr-43-the-lockfile-gate-resolves-as-of-a-recorded-date-with-a-pinned-uv)):

```bash
rm requirements.lock && .venv/bin/python -m uv pip compile pyproject.toml --extra dev \
  --python-version 3.12 --universal --no-header --output-file requirements.lock
```

Credentials go in `.env` (copy `.env.example`); see [configuration.md](configuration.md).

## Why This Project Exists (the causal chain)

Quant/macro hiring committees want proof of access to non-standard data. The most defensible version of that for a self-funded project is free government satellite data — the barrier is technical skill, not money. Satellite data leads financial data by construction (daily overpasses vs. monthly statistics bureau releases). China is the optimal target: official statistics are questioned by economists (creating demand for an alternative measure), industrial NO₂ signatures are large (strong signal-to-noise), and COVID-19 Hubei lockdowns (Feb–Mar 2020) provide a clean out-of-sample validation event visible from space. Among instruments, Sentinel-5P/TROPOMI is the only free, daily, combustion-specific option. Among gases, NO₂ has the cleanest retrieval and strongest peer-reviewed economic proxy literature.

## Framing This Project

This section is pointers only — the substance lives in the referenced documents; nothing here is restated.

- **The core narrative is the causal chain above.** It's the answer to "why does this project exist" in an interview setting.
- **Every externally-standardized number is a credibility asset, not a limitation** — see [architecture_decisions.md](architecture_decisions.md) ADR-08 (the TROPOMI QA threshold is ESA's number, not ours, and the doc says so explicitly).
- **The directional-accuracy bar and its statistical framing are deliberately narrative-aware, not just statistically sufficient** — see [architecture_decisions.md](architecture_decisions.md) ADR-12 ("58% with p<0.01 against a coin-flip and a persistence baseline" vs. a bare "55%").
- **The project prefers a documented honest null result over a cherry-picked significant one** — see [architecture_decisions.md](architecture_decisions.md) ADR-13's stopping rule. This is itself part of the story: rigor over a flattering number.
- **Intended use is explicitly scoped** — see [machine_learning.md](machine_learning.md)'s MODEL_CARD template, "Intended use" field: portfolio demonstration, not live trading.
