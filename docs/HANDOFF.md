# HANDOFF — Session State Checkpoint

> **Ephemeral.** This is a state checkpoint for the next session, not permanent
> project structure. It is an *index into* the authoritative docs, never a
> competing source of truth. If it contradicts `docs/architecture_decisions.md`,
> the ADR wins — and the contradiction is a bug in this file.
>
> **Written:** 2026-08-19 (supersedes the earlier 2026-08-19 checkpoint).
> **Branch:** `phase-3-5-implementation` @ `2b8222d`
> (branched from `phase-1-2-implementation` @ `9cadfeb`; neither is merged to
> `main` and neither is pushed — see § 6).
> **Suite at write time:** 433 passed, Black clean.

---

## 0. The one-paragraph version

Every `src/` module the project calls for now exists and is unit-tested:
`model.py`, `validation.py`, and `viz.py` landed this session, along with six
ADRs (ADR-29…ADR-34) resolving contradictions that made the published specs
non-implementable as written. **No phase gate past Phase 0 is met, and none
could be**, because the gates are *measurements* and the only data on disk is
staged pilot data. Concretely: `build_features` returns **0 rows** on the
current `ciai_daily.parquet`, so Phase 3 cannot be scored at all. That is the
correct behaviour, not a defect. The machinery is built; the measurement is
blocked on the acquisition, which remains the user's decision (§ 4 B1).

---

## 1. Current Project State

Status vocabulary: `VERIFIED`, `IMPLEMENTED`, `PARTIAL`, `OPEN`, `BLOCKED`,
`N/A`.

**Read `docs/implementation_roadmap.md` for the checklist itself.** Items below
are quoted only enough to be identifiable. Phases 0–2 are unchanged from the
previous checkpoint except where this session touched them; they are summarised
rather than restated.

### Phases 0–2 — carried forward, one change

Phase 0 has one item open (**P0-1**, a fresh Colab install — Colab has still
never been used in any session). Phase 1 is `OPEN`/`BLOCKED` throughout: the
artifact schema is `VERIFIED` but coverage is not, because the data is pilot
data (**P1-3**). Phase 2's gates all need full-coverage data.

**The one change this session:** **P2-1**'s schema line now reads
`date, roi_id, anomaly_score, wind_corrected_anomaly, wind_speed_ms,
holiday_flag, qa_pass_rate, low_confidence_baseline` — `wind_speed_ms` was
added by ADR-29. Status stays `OPEN`, and the artifact **currently on disk is
stale against it** (§ 4 B3).

> **Not re-adjudicated.** `docs/project_overview.md` previously said "Phase 1
> complete", which contradicts the roadmap's entirely-unticked Phase 1. This
> session rewrote that status line to describe code-vs-measurement honestly but
> did **not** re-open the Phase 1/2 item judgements — those belong to whoever
> assesses the full run.

### Phase 3 — ML Forecasting

Every item is `BLOCKED` on data. The distinction that matters: the *code* is
`IMPLEMENTED` and unit-tested; the *gate* is a measurement that cannot be taken.

**P3-1 — "XGBoost trained and serialized: `xgb_t7.pkl`, `xgb_t14.pkl`"**
Status: `BLOCKED`
Evidence: `model.train_xgboost` and `model.save_model` are implemented and
tested (round-trip, no temp file left, hyperparameters forwarded verbatim). No
artifact exists because no model can be trained — see P3-3.
Reference: `src/model.py`, `tests/test_model.py`, ADR-31.

**P3-2 — "SHAP summary plot saved per horizon"**
Status: `BLOCKED`
Evidence: `model.compute_shap` and `viz.make_shap_summary` are implemented and
tested. Both need a trained model.
Note: the artifact is **`.html`, not `.png`** — see § 7 "Deviations", item 1.

**P3-3 — "Directional accuracy ≥ 0.58 … and strictly exceeds both baselines"**
Status: `BLOCKED`
Evidence, measured this session against the real `ciai_daily.parquet`:

```text
ciai_daily.parquet:  1,134 dates, 2019-01-29 → 2022-03-07 (contiguous daily)
  non-null ciai_score:            31 of 1,134
  low_coverage == True:        1,112 of 1,134  (22 dates survive exclusion)
  rows with score AND lag_7:      17
  rows with score AND lag_14:     11
  rows with score AND lag_28:      6
build_features(...) →            0 rows
```

Requiring all of `ciai_lag_7/14/28` and `ciai_roll_7/28` simultaneously leaves
nothing. `train_test_split_temporal` then raises, as designed:
`"Temporal split at 2023-01-01 has no rows with a defined target …"`.
**Do not lower `test_start_date`.** The pilot ends 2022-03-07; the split is
empty by construction and the guard firing is the correct outcome.
Reference: § 4 B1; `docs/implementation_roadmap.md` § Phase 3.

**P3-4 — "One-sided binomial test … p < 0.01 at the actual scored N"**
Status: `BLOCKED`
Evidence: `compute_binomial_significance` is implemented and tested against a
hand-derived value (`p = 0.5**10` at 10/10), and `count_scored_rows` exists so
`n` is *measured* rather than assumed — ADR-12 forbids a hardcoded N, and the
scored count is smaller than the test set once NaN and zero-change rows drop
out. A test asserts the p-value moves when `n` moves at fixed accuracy.

**P3-5 — "`outputs/models/MODEL_CARD.md` written … no placeholders"**
Status: `BLOCKED` — **file deliberately not created.** See § 4 B6.

**P3-6 — "`03_ml_forecasting.ipynb` runs top-to-bottom reproducibly"**
Status: `BLOCKED`
Evidence: written, statically verified (parses; every `from src.…` name
resolves), left **unexecuted**. Executing it on pilot data would only record
the empty-split error.

### Phase 4 — Validation

**P4-1 — "`data/external/china_pmi.csv` exists with NBS and Caixin series"**
Status: `BLOCKED` — the file does not exist and **must not be fabricated**.
See § 4 B4.

**P4-2 — "Pearson r computed at lags -3 to +3 months (7 lags) with p-values"**
Status: `IMPLEMENTED`
Evidence: `compute_cross_correlation` produces exactly `2*max_lag+1` rows. The
**sign convention is pinned by test**, not by docstring: a synthetic series
where CIAI leads PMI by exactly 2 months yields `find_lead_lag == +2`, and the
mirror construction yields `-2`. Getting this backwards inverts the project's
central claim, which is why it is asserted both ways.

**P4-3 — "Lead-lag plot saved"** — Status: `BLOCKED`. Needs P4-1.
Note: `.html`, and it holds the dual-axis CIAI/PMI figure — § 7 "Deviations",
items 1 and 2.

**P4-4 — "At least one lag achieves p < 0.05 on NBS"** — Status: `BLOCKED`.
ADR-33 fixes NBS as the pre-registered series; Caixin is a robustness check and
never a second attempt at the bar.

**P4-5 — "MODEL_CARD discloses `n_lags_tested` … and the 2-series context"**
Status: `BLOCKED` with P3-5. The template in `docs/machine_learning.md` now
carries the ADR-33 line, so it is ready to fill.

**P4-6 — "ADR-13 stopping rule"** — Status: `N/A` until a result exists.

**P4-7 — "`04_validation.ipynb` runs top-to-bottom"** — Status: `BLOCKED`.
Written and statically verified; unexecuted. It raises at section 1 without the
PMI CSV, which is the intended behaviour (a missing prerequisite is not a gate
failure).

### Phase 5 — Dashboard

**P5-1 — "Interactive Plotly map showing each ROI's latest anomaly"**
Status: `IMPLEMENTED`
Evidence: `make_roi_map` tested for centroid placement, latest-non-null colour
selection, zero-centred diverging scale, hover payload, and the
ROI-in-data-but-not-in-config skip. Not exercised on real data.

**P5-2 — "Time series: CIAI vs PMI dual-axis, COVID and LNY annotated"**
Status: `IMPLEMENTED`
Evidence: 3 traces, `yaxis2.overlaying == "y"`. **LNY annotations are asserted
against `calendar_utils.get_lny_dates`** — both the labels and the drawn line
positions — which is the executable form of ADR-05's no-hardcoding rule.

**P5-3 — "SHAP summary chart embedded"** — Status: `BLOCKED` end-to-end.
The factory is tested (ranking, mean-absolute so signed values do not cancel),
but the chart needs a trained model, so the dashboard cannot include a real one.

**P5-4 — "`dashboard.html` is a single self-contained file"**
Status: `PARTIAL`
Evidence: `export_dashboard` was run this session on three real figures — a
4.9 MB document with **no `<script src=>`, no external `<link>`, no remote
`<img>`/`<iframe>`**, plotly inlined once, written atomically with no temp file
left. The *property* is verified. The *artifact* at
`outputs/figures/dashboard.html` does not exist, because notebook `05` needs
both a PMI file and a trained model.
Note: the assertion form specified for this item cannot work — § 7
"Deviations", item 3.

**P5-5 — "`05_dashboard.ipynb` runs top-to-bottom"** — Status: `BLOCKED`.

---

## 2. Session Changelog

### Session 2026-08-19 (this checkpoint) — Phases 3–5

Four commits on `phase-3-5-implementation`:

| Commit | Contents |
|---|---|
| `30f31ed` | `chore(repo)` — carried the previous session's uncommitted notebook-`00` outputs, Phase 0 roadmap ticks, and HANDOFF revision onto this branch unchanged, so it started from a clean tree. |
| `3b1e07d` | `feat(model,validation,viz)` — the three modules, their tests, the ADR-31 config keys, the ADR-29 schema change. |
| `b33f2be` | `feat(notebooks)` — notebooks `03`, `04`, `05`; `model.load_model`. |
| `53eb5b8` | `docs` — ADR-29…ADR-34 and every document update they force. |
| `0f34526`, `2b8222d` | This handoff; a direct assertion that train dates precede test dates. |

### Files created

| Path | Purpose |
|---|---|
| `src/model.py` | Features, target, temporal split, training, directional evaluation, SHAP, save/load. |
| `src/validation.py` | PMI ingest, monthly aggregation, cross-correlation, lead-lag, ADR-13 summary. |
| `src/viz.py` | Three figure factories plus the self-contained dashboard writer. |
| `tests/test_model.py` | 55 tests. |
| `tests/test_validation.py` | 28 tests. |
| `tests/test_viz.py` | 24 tests. |
| `notebooks/03_ml_forecasting.ipynb` | Phase 3 — unexecuted. |
| `notebooks/04_validation.ipynb` | Phase 4 — unexecuted. |
| `notebooks/05_dashboard.ipynb` | Phase 5 — unexecuted. |

### Files modified

| Path | Substantive change |
|---|---|
| `src/config.py` | `ModelParams` gains `forecast_horizon_days` and `xgboost_params`; new `_MAPPING_KEYS` group and `_require_number_mapping` validator returning a `MappingProxyType` (ADR-31). |
| `src/signal.py` | `wind_speed_ms` added to `ANOMALY_DAILY_COLUMNS`; `save_anomaly_daily` docstring (ADR-29). |
| `config/model_params.yaml` | Two new keys plus a header note that one key is a nested mapping. |
| `tests/conftest.py` | `VALID_MODEL_PARAMS` gains both keys. |
| `tests/test_config.py` | Shipped-inventory assertion extended; 8 new rejection cases; immutability and no-coercion tests. |
| `tests/test_signal.py` | Anomaly fixture gains `wind_speed_ms`. |
| `docs/architecture_decisions.md` | ADR-29…ADR-34; TOC, stated range `01–34`, ADR-14's explicit-parameter list. |
| `docs/module_specifications.md` | `build_features` signature; `build_target`, `count_scored_rows`, `save_model`, `load_model`, `aggregate_ciai_monthly` added; `evaluate_directional_accuracy` / `compute_persistence_baseline` / `make_roi_map` / `export_dashboard` rewritten; stale `save_anomaly_daily(df, path: Path)` corrected to `path: Path \| None = None` (and the same for `save_ciai_daily`). |
| `docs/configuration.md`, `data_pipeline.md`, `implementation_roadmap.md`, `machine_learning.md`, `validation.md`, `glossary.md`, `project_overview.md` | Updates forced by the six ADRs. |

### Functions implemented

`model.py` — `build_features`, `build_target`, `train_test_split_temporal`,
`train_xgboost`, `evaluate_directional_accuracy`, `count_scored_rows`,
`compute_persistence_baseline`, `compare_baselines`,
`compute_binomial_significance`, `compute_shap`, `save_model`, `load_model`,
`ModelError`, `RANDOM_BASELINE_ACCURACY`.
`validation.py` — `load_pmi`, `aggregate_ciai_monthly`,
`compute_cross_correlation`, `find_lead_lag`, `summarize_validation`,
`ValidationError`.
`viz.py` — `make_roi_map`, `make_timeseries`, `make_shap_summary`,
`export_dashboard`, `VizError`.

Two functions are **beyond the published spec**, added for the same reason the
spec itself added `save_model` — nothing else could satisfy a DoD item:
`count_scored_rows` (so `n` for the binomial test is measured, not assumed, and
the notebook does not compute it inline) and `load_model` (so notebook `05`
explains the model Phase 3 saved rather than retraining a divergent copy).

### Commands actually run

```text
git checkout -b phase-3-5-implementation
pytest -q                    315 → 430 → 432 passed
black --check src/ tests/ scripts/    clean (26 files)
mypy src/                    17 errors, all import-untyped (see N2)
brew install libomp          system change — see N7
```

Plus several throwaway smoke scripts (not in the repo) that exercised the full
model chain on synthetic data, built a real 4.9 MB dashboard, and measured
`build_features` against the real `ciai_daily.parquet`.

### Decisions made this session

| Decision | Authority | Status |
|---|---|---|
| `wind_speed_ms` is persisted rather than dropping the wind feature. | ADR-29 | Finalized |
| `build_features` takes windows as keyword parameters and `anomaly_df` as a second input. | ADR-30 (resolving ADR-14) | Finalized |
| XGBoost hyperparameters are one nested config mapping, stored immutably. | ADR-31 | Finalized |
| Target is the h-day-ahead *change*; the directional metric differences nothing. | ADR-32 | Finalized |
| NBS is pre-registered; Caixin is a robustness check; gate on NBS alone. | ADR-33 | Finalized |
| `make_roi_map` takes the per-ROI table; `go.Scattermap` on plotly 6.9.0. | ADR-34 | Finalized |
| Self-containment asserted against markup, not a substring search. | ADR-34 | Finalized |
| Figures are `.html`, not `.png`. | User decision, this session | Finalized |
| `brew install libomp` to make `xgboost` importable locally. | User decision, this session | Finalized |
| MODEL_CARD.md **not** written. | § 12 of the task; `docs/machine_learning.md` "no placeholders" | Finalized |

---

## 3. Exact Continuation Point

```text
NEXT ACTION:
Nothing further can be built. Every remaining Phase 3/4/5 item is a
measurement, and every measurement needs data that does not exist yet.

The two decisions that unblock everything, both the user's:

  1. Authorize the full acquisition (§ 4 B1). Fix B2 FIRST — notebook 01
     cell 10 still passes a positional token with no token_provider, and a
     ~43-hour run will abort 12-15 times without it.

  2. Source data/external/china_pmi.csv from NBS and Caixin (§ 4 B4).
     Independent of (1); Phase 4 needs both this and the CIAI series.

After the acquisition completes, in order:
  a. Re-run notebook 02. This regenerates anomaly_daily.parquet with the
     ADR-29 schema and clears B3.
  b. Run notebook 03. Expect real PASS/FAIL rows, not BLOCKED.
  c. Write outputs/models/MODEL_CARD.md from the numbers 03 prints.
  d. Run notebook 04, then 05.

Read first:
- docs/implementation_roadmap.md § Phase 3, 4, 5
- docs/architecture_decisions.md § ADR-29 … ADR-34 (new this session)
- § 4 and § 7 of this file
```

Do **not** execute `notebooks/01_data_acquisition.ipynb` to close P1-8 — running
it *is* the acquisition. Do **not** lower `test_start_date` to make notebook
`03` produce rows.

---

## 4. Open Questions, Blockers, and Gates

### Blocking

**B1 — The full acquisition needs explicit user authorization.** *(carried)*
Unchanged. The pilot cleared every technical gate and the recommendation is GO,
but the user deferred deliberately. Two conditions attach: pass `token_provider`
(B2), and expect **~43+ hours**, not 20.
Reference: ADR-27; § 5.

**B2 — Notebook `01` calls `bulk_download` without a `token_provider`.**
*(carried, deliberately untouched)*
Cell 10 still passes the token positionally. **This session did not fix it** —
it belongs to the acquisition decision, not to Phase 3–5 work. Fix it before any
full run, passing a closure over `auth.get_cdse_token`.
Reference: ADR-27; `src/acquisition.py::bulk_download`.

**B3 — `anomaly_daily.parquet` on disk has a pre-ADR-29 schema.** *(new)*
The file carries the old seven columns and **lacks `wind_speed_ms`**, so
`build_features` raises `ModelError: anomaly_df: missing required column(s):
wind_speed_ms` against it. Not regenerated here: doing so needs a live ERA5
fetch, which is a Phase 2 operation. **The next run of notebook `02` fixes it**
with no code change.
Reference: ADR-29.

**B4 — `data/external/china_pmi.csv` does not exist and is user-supplied.**
*(new)*
Phase 4 cannot start without it. `load_pmi` raises a `FileNotFoundError` naming
the path, the required columns, and the fact that the pipeline "does not create,
download, or synthesise it". Source the manufacturing PMI from NBS
(stats.gov.cn) and Caixin/S&P Global, with columns `date, pmi_nbs, pmi_caixin`.
**Do not fabricate it** — it is the only external validation the project has.

**B5 — Notebooks `03`, `04`, `05` are unexecuted.** *(new)*
Written, statically verified (each parses; every `from src.…` name resolves),
`execution_count: null` throughout. Left unexecuted deliberately: on pilot data
`03` hits the empty-split guard and `04`/`05` hit the missing PMI file, so an
executed notebook would be a record of expected errors. Clears with B1 + B4.

**B6 — `outputs/models/MODEL_CARD.md` is not written.** *(new)*
Blocked on P3-3. `docs/machine_learning.md` requires every field filled with no
placeholders, and the Results table is a three-way comparison plus a p-value at
the actual N — none of which exists. A card of `X%` placeholders is worse than
no card. Write it from notebook `03`'s output, and carry over **every** Known
Limitations entry including the ADR-10 thin-COVID-baseline caveat and the new
ADR-33 two-series line.

### Non-blocking

**N1 — CI drift gate fires on upstream releases.** *(carried, unchanged)*
Compares the lock against a fresh resolution, so any transitive release turns CI
red. Redesign to check the lock *satisfies* `pyproject.toml`. Not attempted —
out of scope, and a design change.

**N2 — mypy is not wired into CI and has no clean baseline.** *(carried,
number updated)*
`mypy src/` → **17 errors, all `import-untyped`, zero real type errors.** The
count rose from 8 purely because three new modules import `pandas`, `scipy`,
`shap`, and `plotly`, none of which ships stubs. Verified: filtering
`import-untyped` leaves an empty list, and the pre-existing 8 modules still
report exactly 8.

**N3 — `get_gee_client` is unreachable dead code.** *(carried, untouched)*

**N4 — P1-4 "logged per scene" is unadjudicated.** *(carried)*

**N5 — `compute_baseline` is O(ROIs × weeks × years) in Python loops.**
*(carried)*

**N6 — `data/` is 49 GB and will grow several-fold.** *(carried)* No backup
story yet, despite ADR-07 expecting artifacts to survive Colab resets.

**N7 — `libomp` was installed on this machine via Homebrew.** *(new)*
`xgboost` 3.4.0 is in the lockfile and was installed, but could not load:
`Library not loaded: @rpath/libomp.dylib`. That is a **system** library, not a
Python package, so no dependency changed — but without it `tests/test_model.py`
cannot run on macOS at all. Colab ships it, so this only affects local work. A
fresh macOS clone will need `brew install libomp`; consider noting it in
`docs/project_overview.md` § Local Setup if another machine hits it.

### Verification pending

- **Everything in § 1 marked `BLOCKED`** — all await B1 and/or B4.
- **The three new notebooks** — never executed (B5).
- **`make_roi_map` on real data** — unit-tested only; the real
  `anomaly_daily.parquet` cannot feed it until B3 clears.
- **Colab environment** — still never used (P0-1), still the ADR-07 primary
  runtime.
- **Atomic writes under a real crash** — still simulated only, now also for
  `save_model` and `export_dashboard`.
- **Basemap rendering** — `make_roi_map` uses MapLibre with a `carto-positron`
  style. The figure object is asserted, but no browser has ever rendered it.

---

## 5. Verification Ledger

Entries are session 2026-08-19 (Phases 3–5) unless marked otherwise.

```text
Unit tests:                 VERIFIED — 433 passed (pytest -q), Black clean
                            across 26 files. Up from 315: +55 test_model,
                            +28 test_validation, +24 test_viz, +11 test_config.
Type checking:              VERIFIED (scope-limited) — mypy src/ reports 17
                            errors, every one import-untyped. Zero real type
                            errors. Pre-existing baseline of 8 unchanged.
Model chain on synthetic:   VERIFIED — features → target → split → train →
                            predict → three-way compare → binomial → SHAP →
                            save → load ran end to end on a 400-day synthetic
                            series. Real xgboost + real shap, not stubs.
Model chain on real data:   NOT VERIFIED — build_features returns 0 rows on the
                            actual ciai_daily.parquet (see P3-3). The guard
                            fires correctly; nothing downstream can run.
Lag sign convention:        VERIFIED — a synthetic series with CIAI leading PMI
                            by 2 months yields find_lead_lag == +2; the mirror
                            construction yields -2.
Dashboard self-containment: VERIFIED (property, not artifact) — a real 4.9 MB
                            document from three real figures: zero <script src>,
                            zero external <link>/<img>/<iframe>, plotly inlined
                            once, no .tmp left behind.
PNG export:                 NOT POSSIBLE — kaleido absent (plotly's image
                            engine) and matplotlib absent (shap's plotter).
                            Neither is declared in pyproject.toml. Figures are
                            HTML instead, by user decision.
Notebook execution:         NOT VERIFIED — 03/04/05 unexecuted by design (B5).
                            Static check only: each parses, and every name
                            imported from src/ resolves.
Real data retrieval:        VERIFIED (prior session) — 81/81 pilot scenes.
Statistical validation:     NOT VERIFIED — and now precisely quantified: 22 of
                            1,134 dates survive low-coverage exclusion, 6 have
                            both a score and a 28-day lag, 0 survive the full
                            feature set. The pilot cannot support Phase 3.
```

---

## 6. Repository State

- **Branch:** `phase-3-5-implementation`, branched from
  `phase-1-2-implementation` at `9cadfeb`. **Neither branch is merged to `main`
  and neither is pushed.** To merge when ready:
  `git checkout main && git merge phase-1-2-implementation && git merge phase-3-5-implementation`
- **Working tree:** clean at write time.
- **Commits this session:** `30f31ed`, `3b1e07d`, `b33f2be`, `53eb5b8`, plus the
  commit carrying this file.
- **Diff vs `9cadfeb`:** 26 files, +3,802 / −116.
- **Nothing was committed that `.gitignore` excludes** — no `.env`, no `data/`,
  no `outputs/`, no `.nc`, no keys.
- **Generated artifacts on disk, not in git:** `data/raw/*.nc` (~49 GB, 87
  pilot scenes), `data/processed/*.parquet`. `anomaly_daily.parquet` is stale
  against the current schema (B3). `outputs/` is empty — nothing has produced a
  model or figure.
- **Dependencies unchanged.** `pyproject.toml` and `requirements.lock` were not
  touched. The only environment change is the system `libomp` (N7).

---

## 7. Deviations from the Phase 3–5 task specification

Recorded so the next instance does not read these as mistakes.

1. **Figures are `.html`, not `.png`** (`shap_summary_t{h}.html`,
   `lead_lag.html`). PNG export needs `kaleido`; `shap.summary_plot` needs
   `matplotlib`. Neither is in `pyproject.toml` or `requirements.lock`, and the
   task forbade adding dependencies. Surfaced to the user, who chose HTML.
   `viz.export_dashboard` writes them, so they inherit the atomic write.
2. **`lead_lag.html` holds the dual-axis CIAI-vs-PMI figure**, not a
   correlogram. `docs/module_specifications.md` defines no correlogram factory,
   and inventing a fourth one was out of scope. The per-lag numbers are printed
   as tables in notebook `04` § 3.
3. **ADR-34's self-containment assertion was changed.** The specified test —
   "assert the output contains no `src=\"http` and no `cdn.plot.ly`" — **can
   never pass**. Plotly 6.9.0's own minified bundle contains `cdn.plot.ly` as
   the default `topojsonURL` and a `https://unpkg.com/maki@…` icon URL inside
   its map code; both are inert for these figures but present as bytes in any
   correctly-inlined page. The test asserts against the *markup* instead (no
   `<script src>`, no external `<link>`/`<img>`/`<iframe>`), which is the
   property that actually matters and can actually regress. Recorded in ADR-34.
4. **SHAP figures are per horizon**, not a single `shap_summary`. With two
   models a single file would have to pick one arbitrarily.
5. **The ADR-29 anomaly table has eight columns, not seven.** The task called it
   "the ADR-29 seven-column table"; adding `wind_speed_ms` to the existing seven
   makes eight. Cosmetic, noted for precision.
6. **Two functions beyond the spec** — `count_scored_rows` and `load_model`.
   Rationale in § 2.

---

## 8. Documentation Pointers

| Question | Document |
|---|---|
| Why is it built this way? | `docs/architecture_decisions.md` — now ADR-01…**ADR-34** |
| What is the exact signature? | `docs/module_specifications.md` |
| What does "done" mean? | `docs/implementation_roadmap.md` |
| What are the config keys? | `docs/configuration.md` |
| What is the target variable? | `docs/machine_learning.md`; ADR-32 |
| Which PMI series gates Phase 4? | `docs/validation.md`; ADR-33 |
| What is the anomaly schema? | `docs/data_pipeline.md`; ADR-29 |
| Unfamiliar term? | `docs/glossary.md` |
| How should I work? | `docs/CLAUDE.md`, `workflow.md`, `coding_standards.md` |

---

## 9. Instructions to the Next Claude Code Instance

1. **Read `docs/CLAUDE.md` first, then `docs/workflow.md`.** They are the
   process, not background reading.
2. **Do not treat any Phase 3/4/5 item as passing.** Every one is `BLOCKED` or
   `IMPLEMENTED`; none is `VERIFIED`. If you find yourself about to report a
   directional accuracy, check where the number came from — on the current data
   there is no test set to compute one on.
3. **Do not lower `test_start_date`, widen the lag windows, or relax the
   low-coverage exclusion to make the pipeline produce rows.** The empty result
   is the honest one. `train_test_split_temporal`'s error message says this
   explicitly, on purpose.
4. **Do not fabricate `china_pmi.csv`.** See B4.
5. **Do not start the acquisition** (B1) or execute notebook `01`. Running it
   *is* the ~43-hour acquisition.
6. **Do not reopen ADR-29…ADR-34** without repository evidence of a
   contradiction. They were written this session against the code as it stands.
7. **If you regenerate `anomaly_daily.parquet`**, that clears B3 — update P2-1
   and this file.
8. **On macOS, `xgboost` needs `libomp`** (N7). If `import xgboost` raises
   `XGBoostError`, that is the cause; it is not a Python dependency problem.
