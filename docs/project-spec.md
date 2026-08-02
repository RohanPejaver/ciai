# ⚠️ Superseded — split into docs/

This single-file specification has been split into a set of single-responsibility documents to support independent retrieval by humans and AI agents. Nothing here has been deleted — every section was relocated, not removed. See the mapping below.

Start at [project_overview.md](project_overview.md), or go directly to the document you need:

| Document | Covers |
|---|---|
| [project_overview.md](project_overview.md) | What/why/status |
| [architecture.md](architecture.md) | Pipeline flow, module call order, notebook↔phase mapping |
| [repository_structure.md](repository_structure.md) | Directory tree, where new code goes |
| [module_specifications.md](module_specifications.md) | Exact function signatures for every `src/` module |
| [data_pipeline.md](data_pipeline.md) | Phase 1–2 narrative, parquet schemas, risk register |
| [machine_learning.md](machine_learning.md) | Phase 3 narrative, MODEL_CARD.md template |
| [validation.md](validation.md) | Phase 4 narrative (PMI, significance, stopping rule) |
| [engineering_principles.md](engineering_principles.md) | Notebook and data-handling discipline |
| [coding_standards.md](coding_standards.md) | Python style, magic-number policy, Git conventions |
| [architecture_decisions.md](architecture_decisions.md) | ADR-01 through ADR-13 — all design rationale |
| [configuration.md](configuration.md) | ROIs, data contracts, `model_params.yaml` keys, credentials |
| [testing_strategy.md](testing_strategy.md) | Testing philosophy |
| [workflow.md](workflow.md) | Standard 5-step task sequence |
| [implementation_roadmap.md](implementation_roadmap.md) | Phase 0–5 Definition of Done |
| [glossary.md](glossary.md) | Term → source lookup |

`docs/CLAUDE.md`'s general behavioral guidelines are unaffected by this split.
