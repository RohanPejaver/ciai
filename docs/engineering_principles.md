# Engineering Principles

> **Purpose:** Process-level discipline for notebooks and data handling — how work should be done, as opposed to line-level code style ([coding_standards.md](coding_standards.md)) or testing philosophy ([testing_strategy.md](testing_strategy.md)).
> **Audience:** Anyone writing a notebook or touching raw/intermediate data.
> **Read when:** Before writing any notebook cell; before touching `data/`.
> **Depends on:** [architecture_decisions.md](architecture_decisions.md) (ADR-11 for atomic writes)
> **Depended on by:** [workflow.md](workflow.md)

## Table of Contents
- [Notebook Principles](#notebook-principles)
- [Data Principles](#data-principles)

---

## Notebook Principles

- First cell: markdown with title, purpose, inputs, outputs
- Every cell has a one-line comment
- Fully runnable top-to-bottom with zero manual steps (except credential entry in `00_setup`)
- Import from `src/` only — no business logic in notebook cells

## Data Principles

- Raw `.nc` files are immutable while present — never overwrite. They are also **transient**: under [architecture_decisions.md](architecture_decisions.md) ADR-36 each batch's scenes are deleted once reduced to partials, because the full corpus is ~2.45 TiB against far less free disk. **CDSE is the archive of record, not `data/raw/`.** Immutability-while-present is unchanged; what changed is how long "present" lasts. Deletion happens only after the partials *and* the manifest are safely written
- All intermediate outputs saved as `.parquet` with explicit schema, written atomically (temp file + `os.replace`, [architecture_decisions.md](architecture_decisions.md) ADR-11)
- Dates stored as UTC `pandas.Timestamp`; convert to `Asia/Shanghai` only for display
- NO₂ always in `mol/m²` until explicitly converted — document unit changes inline
