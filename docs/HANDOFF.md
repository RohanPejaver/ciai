# HANDOFF — Session State Checkpoint

> **Ephemeral.** This is a state checkpoint, not permanent project structure —
> an *index into* the authoritative docs, never a competing source of truth.
> Where it contradicts `docs/architecture_decisions.md`, the ADR wins, and the
> contradiction is a bug in this file.
>
> **This file was rewritten wholly on 2026-08-22**, from a full repository
> audit rather than from working memory. Every number below was produced by a
> command run during this session; where a figure could not be freshly
> re-derived within this session's scope, it is labelled with when it was last
> measured and by what method, rather than stated as current fact. See § 10
> for why this matters: two commit messages and one prior handoff claim in
> this project have already been found to assert things the repository did
> not support.

---

## §1 — Read this first

**CIAI (China Industrial Activity Index)** is a daily alternative economic
indicator derived from Sentinel-5P satellite NO₂ over four Chinese industrial
clusters, wind-corrected against ERA5 reanalysis, and validated against
China's manufacturing PMI. The pipeline has six phases (0–5: setup,
acquisition, signal engineering, ML forecasting, PMI validation, dashboard),
gated in order.

**Every phase's code exists and is unit-tested. No phase past Phase 0 has been
*measured*, because the only NO₂ data on disk is a 2019–2022 pilot slice with
95% of ROI-days unobserved.** Phase 1 (the full acquisition) is fully
designed, live-rehearsed twice against real data, and unauthorized. It is the
single blocking item.

**The one next action:** the user authorizes Phase 1 (B1, § 5), or does not.
Nothing technical stands in the way of that decision — § 8 is the complete
operating manual for running it. Independent of that decision, two human
tasks can happen at any time and block only their own phase: sourcing
`data/external/china_pmi.csv` (blocks Phase 4 only) and a Colab install check
(blocks one Phase 0 item only). See § 9 for the full ordered path.

---

## §2 — Current repository state

Every figure below was produced this session.

```text
Branch:              phase-3-5-implementation
HEAD:                2127fd1
Tree:                clean (git status --short: empty)
Remote:               origin/phase-3-5-implementation @ 2127fd1 — IN SYNC
Parent branch:        phase-1-2-implementation (local, not pushed separately)
Branch point:         9cadfeb, off main @ 316e00e
main (local):         316e00e "test variable"
origin/main:          a27f67e "Update README.md" — 7 commits ahead of local
                       main, all README-only; phase-3-5-implementation is
                       NOT merged into either

Test suite:           535 passed, 0 failed, 0 skipped (pytest -q)
  test_acquisition.py   121   test_model.py         81
  test_raster.py         79   test_signal.py         59
  test_config.py         57   test_correction.py     33
  test_validation.py     28   test_calendar_utils.py 28
  test_viz.py            24   test_auth.py           19
  test_io_utils.py        6

Black:                clean — "27 files would be left unchanged"
mypy src/:             18 errors reported, 18 of 18 are import-untyped
                       (missing third-party stubs: pandas, scipy, yaml,
                       shap, plotly, cdsapi, lunardate). 0 real type errors.

ADRs:                 40 total (ADR-01 .. ADR-40), all present, no gaps.
                       Only ADR-35 carries an explicit STATUS line
                       (ACCEPTED 2026-08-21) — every other ADR is accepted
                       by this project's convention of no status line
                       meaning settled. Body order is NOT strictly
                       numerical from ADR-35 onward (35, 38, 37, 36, 39, 40
                       in file order) — cosmetic, TOC is correct, not fixed
                       this session (out of scope for a docs-only audit
                       session; noted, not touched).

xgboost import:        OK on this machine (3.4.0) — the libomp fix from a
                       prior session (N7) still holds locally. This is a
                       system library fix, not a repo state, and will not
                       carry to a fresh machine or Colab without redoing it.
```

---

## §3 — Definition of Done, per phase

Source: `docs/implementation_roadmap.md`, checked item-by-item against the
repository this session. `IMPLEMENTED` means the code exists and is
unit-tested; `VERIFIED` means a real measurement was taken and it passed.
These are different words on purpose.

### Phase 0 — Setup

| Item | Status | Evidence |
|---|---|---|
| Libraries install in fresh Colab | `OPEN` | Colab has never been used in any session on this project. Local install is `VERIFIED` (535 tests pass locally), Colab is not. |
| CDSE bearer token returned | `VERIFIED` | Live token round-trips repeatedly across sessions, most recently this session's catalogue freshness check (§ 8). |
| GEE initialized | `N/A` | Dropped as a gate, GEE is optional (ADR-17). |
| CDS API key validated | `VERIFIED` | Notebook 00 cell 11 (`execution_count=6`) recorded a real accepted CDS retrieval in a prior session; not re-run this session. |
| `00_setup_and_auth.ipynb` runs top-to-bottom | `PARTIAL` | 6 of 7 code cells carry real execution evidence from a prior session. Cell 12 (the auth-probe cell) had its `execution_count`/output deliberately cleared after its source changed (writes to a tempdir now) and was never re-executed to regenerate fresh evidence — confirmed this session: `execution_count: None`, 0 outputs. |

### Phase 1 — Data Acquisition

| Item | Status | Evidence |
|---|---|---|
| `no2_daily.parquet` exists with documented schema | `IMPLEMENTED`, coverage `OPEN` | File exists, 4,536 rows, exact schema `date, roi_id, no2_mean, no2_pixel_count, qa_pass_rate, gap` — confirmed by reading the parquet this session. Span **2019-01-29 → 2022-03-07**, not "2019-01-01 to present." |
| `(date, roi_id)` uniqueness, weighted merge | `IMPLEMENTED` | `raster.build_scene_partials`/`collapse_partials` exist, unit-tested (79 tests in `test_raster.py`). |
| Coverage 2019-01-01 to present, all 4 ROIs | `BLOCKED` | The full acquisition has not run. |
| QA filter applied, logged | `IMPLEMENTED` | `TROPOMI_OFFL_QA_THRESHOLD = 0.75` in `raster.py`, applied in `apply_qa_mask`. |
| Gaps flagged, no silent NaN | `IMPLEMENTED` | `gap` column present and populated in `no2_daily.parquet`. |
| `acquired_scenes.parquet` manifest exists, resume keys on it | `IMPLEMENTED`, `VERIFIED` on real data at small scale | `acquisition.load_manifest`/`record_acquired`/`unacquired` exist, unit-tested, and this session's live rehearsal (§ 4) exercised the manifest against three real scenes. **The file itself does not exist on disk right now** — confirmed absent this session — because no batch has ever run to completion in the working tree. |
| Batched partials collapse to the unbatched table, rtol | `VERIFIED`, twice, at small scale | Fixture-level (`tests/test_raster.py`) and live, 2026-08-21, three real scenes, `rtol=1e-12`, exact match. **Not verified at the 200-scene batch size or the 23-batch shape.** |
| Resume skips already-acquired scenes | `VERIFIED` at small scale | Live rehearsal, 2026-08-21: a fully-resumed run downloaded nothing. |
| Atomic parquet write | `IMPLEMENTED` | `io_utils.write_parquet_atomic`, used throughout; simulated-crash behaviour unit-tested, never observed under a real OS-level crash (kill -9 mid-write). |
| `01_data_acquisition.ipynb` runs top-to-bottom | `BLOCKED` | Never executed — running it *is* the acquisition. Confirmed this session: 0 of 7 code cells carry `execution_count`. |

### Phase 2 — Signal Engineering ← GATE

| Item | Status | Evidence |
|---|---|---|
| `anomaly_daily.parquet` schema (incl. `wind_speed_ms`) | `IMPLEMENTED` in code, **`OPEN` on disk** | `signal.ANOMALY_DAILY_COLUMNS` includes `wind_speed_ms`. The file **currently on disk lacks it** — confirmed by reading it this session: columns are `date, roi_id, anomaly_score, wind_corrected_anomaly, holiday_flag, qa_pass_rate, low_confidence_baseline`, missing `wind_speed_ms`. Stale pre-ADR-29 artifact from before that column was added to the schema; regenerated by the next real run of notebook 02. |
| `ciai_daily.parquet` schema | `VERIFIED` (schema only) | File exists, exact schema `date, ciai_score, roi_count, low_coverage`, 1,134 rows, confirmed this session. |
| `(date, roi_id)` uniqueness on `anomaly_daily` | `IMPLEMENTED` | Enforced in `save_anomaly_daily`, unit-tested. |
| COVID drop visible | `BLOCKED` | Not assessable on 2-year pilot data with 95% of ROI-days unobserved; needs full coverage. |
| LNY drop visible every year | `BLOCKED` | Same reason. |
| Wind correction reduces variance in ≥75% of ROIs | `BLOCKED` | Never measured on full data. |
| `low_coverage`/`gap` fractions reported separately | `IMPLEMENTED`, `VERIFIED` on pilot data | `signal.summarize_coverage` exists and was run this session against the real pilot artifacts: `gap_fraction=0.952`, `low_coverage_fraction=0.981`, `low_coverage_dates_all_unobserved=1080`, `low_coverage_dates_below_threshold=32`, `low_confidence_fraction=0.858`, `extreme_anomaly_count=24`. These are real pilot-data numbers, not a full-coverage measurement. |
| Atomic writes | `IMPLEMENTED` | Same mechanism as Phase 1. |
| `02_signal_engineering.ipynb` runs top-to-bottom | `OPEN` | Never executed on the current code; last known execution predates several schema changes (ADR-29, ADR-37, ADR-38). |

### Phase 3 — ML Forecasting

| Item | Status | Evidence |
|---|---|---|
| XGBoost trained, serialized (`xgb_t7.pkl`, `xgb_t14.pkl`) | `IMPLEMENTED`, `BLOCKED` on measurement | `model.train_xgboost`/`save_model`/`load_model` exist, unit-tested. `outputs/` directory does not exist on disk — confirmed this session. |
| SHAP summary per horizon (HTML, not PNG) | `IMPLEMENTED`, `BLOCKED` | `model.compute_shap`, `viz.make_shap_summary` exist and are unit-tested against synthetic data. No real model exists to explain. |
| Directional accuracy ≥ 0.58, beats both baselines | `BLOCKED` | `build_features` on the **current pilot data, run fresh this session, returns 2 rows.** Confirmed: `build_features(ciai_daily, anomaly_daily.assign(wind_speed_ms=3.0), ...) → 2 rows`. There is no usable test set. |
| Binomial p < 0.01 at actual scored N | `IMPLEMENTED`, `BLOCKED` | `compute_binomial_significance`, `count_scored_rows` exist, unit- and mutation-tested (n changes the p-value at fixed accuracy, per ADR-12's requirement). Nothing to compute it on. |
| `MODEL_CARD.md` written | `BLOCKED` | Confirmed absent this session (`outputs/models/MODEL_CARD.md` does not exist). Correctly not fabricated — a card of placeholders would be worse than no card. |
| `03_ml_forecasting.ipynb` runs top-to-bottom | `BLOCKED` | Unexecuted — confirmed 0 of 7 code cells carry `execution_count`. Would report `UNDERPOWERED`/`BLOCKED` rows rather than raise if run now, by design. |

### Phase 4 — Validation

| Item | Status | Evidence |
|---|---|---|
| `china_pmi.csv` exists | `BLOCKED` | Confirmed this session: `data/external/` **does not exist as a directory**. User-supplied; must not be fabricated. |
| Pearson r at 7 lags | `IMPLEMENTED` | `validation.compute_cross_correlation` exists, unit-tested including the load-bearing sign-convention test (a synthetic 2-month CIAI lead returns lag `+2`, not `-2`). |
| Lead-lag figure saved | `IMPLEMENTED`, `BLOCKED` | `viz.make_timeseries` + `export_dashboard` exist and are tested. No PMI data to plot against. |
| p < 0.05 on NBS (pre-registered) | `BLOCKED` | No PMI file. |
| MODEL_CARD discloses 14-correlation, 2-series context | `BLOCKED` | Depends on Phase 3's MODEL_CARD, which is blocked. |
| ADR-13 stopping rule | `N/A` | No result exists yet to apply a stopping rule to. |
| `04_validation.ipynb` runs top-to-bottom | `BLOCKED` | Unexecuted; would raise a clear `FileNotFoundError` at section 1 without the PMI file — that is by design, not a bug. |

### Phase 5 — Dashboard

| Item | Status | Evidence |
|---|---|---|
| ROI map (per-ROI, bounding-box centroid) | `IMPLEMENTED` | `viz.make_roi_map` exists, unit-tested for centroid placement, latest-non-null colour, zero-centred diverging scale. Never run against a real anomaly table. |
| Time series CIAI/PMI, COVID/LNY annotated | `IMPLEMENTED` | `viz.make_timeseries` exists, unit-tested including LNY dates asserted against `calendar_utils.get_lny_dates` (not a hardcoded table). |
| SHAP chart embedded | `IMPLEMENTED`, `BLOCKED` | Needs a trained model (Phase 3). |
| `dashboard.html` self-contained | `IMPLEMENTED` | `export_dashboard` exists, unit-tested for markup-level self-containment (no `<script src>`, no external `<link>`/`<img>`/`<iframe>`) — deliberately not tested by searching for the substring `cdn.plot.ly`, which Plotly 6.9.0's own minified bundle always contains (ADR-34). |
| `05_dashboard.ipynb` runs top-to-bottom | `BLOCKED` | Unexecuted; needs Phases 3 and 4's outputs. |

**Summary: every phase's code is `IMPLEMENTED`. No phase past Phase 0 has a
single `VERIFIED` measurement on full data**, because full data does not
exist yet. This is the correct and expected state, not a defect.

---

## §4 — Verification tiers

```text
UNIT-TESTED ONLY (fixtures/stubs, no real data, no real crash):
  - Every src/ function's individual contract (535 tests)
  - run_batch_loop's full sequencing and 8-point crash-injection matrix
    (7d10bf0) — asserted via monkeypatched collaborators, real filesystem
    writes, synthetic scene dicts
  - The rolling-window / lag-semantics fix (ADR-38) — regression test
    proven to fail against the pre-fix code at fixture level

MUTATION-TESTED (a reverted fix is proven to break the test):
  - The last-batch orphan-sweep gap — TWICE: once at fixture level
    (source-reverted, test fails), once against real downloaded bytes
    in the 2026-08-21 rehearsal — sweep_orphaned_scenes monkeypatched
    to a no-op (equivalent to the fix not existing, ONLY for that
    specific resume call — see § 11 for why this does not generalize);
    a real 469.7 MB file survived resume, then was correctly swept once
    the patch was removed
  - The data-loss path (record_acquired recording the whole batch
    instead of only what downloaded) — fixture-level

LIVE-VERIFIED (real CDSE download, real NetCDF, real crash injection):
  - Partials-vs-unbatched equivalence on real Sentinel-5P files, rtol=1e-12
  - Crash mid-download, crash between partials-append and manifest-write,
    crash on the LAST batch (2026-08-21, 3 real scenes, 30/30 checks)
  - Free-space guard firing/permitting, downloaded-byte accounting exact
    against catalogue ContentLength
  - CDSE retry-with-backoff (a live BrokenPipeError recovered
    automatically during a rehearsal, incidentally, not by design)

EXPLICITLY UNTESTED — named, not implied:
  - The 23-batch, 4,500+-scene shape. Every live proof to date used 3-5
    scenes and 1-2 batches. Nothing bounds memory growth, log volume, or
    cumulative state across hundreds of bulk_download calls.
  - A crash on the last batch of a run with MORE than two batches (e.g.
    batch 20 of 23). The bug's precondition (pending == [] on resume) is
    identical regardless of batch count, by inspection of the code, but
    this has never been observed at that scale.
  - Two consecutive crashes in one run.
  - `max_gap_interpolation_days` (short-gap linear interpolation) — has
    NEVER fired on real data. The pilot's gaps are months long, not days
    long, so the interpolation branch in `raster.flag_and_interpolate_gaps`
    has zero real-data coverage despite being unit-tested (N9).
  - A real OS-level crash (kill -9, power loss) mid-write. All "crash"
    tests to date are injected Python exceptions inside a try/except at a
    known point — a genuinely torn write to a parquet or .nc file has
    never been produced or tested against.
  - Colab as a runtime, at all, in any session (P0-1).
```

---

## §5 — Blocker and finding ledger

### Blocking B1 (the acquisition)

- **B1 — Acquisition needs explicit user authorization.** `OPEN`. Nothing
  technical remains — every item below it in this list that could block it is
  resolved. This is the one item requiring the user.

### Resolved blockers (carried for context, not action)

- **~~B2~~ — Notebook 01 lacked a `token_provider`.** Resolved `fbf0211`
  (2026-08-19).
- **~~B7~~ — Corpus (2.45 TiB) larger than free disk.** Resolved in design by
  ADR-36's batched acquisition (`1264366`), then live-rehearsed twice
  (v1 `a521ab8`, v2 `335ca93`).

### Open, non-blocking to B1

- **B3 — `anomaly_daily.parquet` on disk has a stale pre-ADR-29 schema.**
  `OPEN`. Confirmed this session: missing `wind_speed_ms`. Clears automatically
  on the next real run of notebook 02. Does not block the acquisition, which
  writes `no2_daily.parquet` only.
- **B4 — `data/external/china_pmi.csv` does not exist.** `OPEN`, user task,
  independent of B1. Blocks Phase 4 only. Confirmed this session: the
  directory itself does not exist.
- **B5 — Notebooks 01/02/03/04/05 unexecuted.** `OPEN`. Confirmed this
  session (0 of 7/10/7/7/7 code cells carry `execution_count`). Expected —
  each depends on data the pipeline has not produced yet.
- **B6 — `outputs/models/MODEL_CARD.md` not written.** `OPEN`. Confirmed
  absent this session. Correctly withheld rather than filled with
  placeholders; blocked on Phase 3 producing a real result.

### Non-blocking findings (N-numbers)

- **N1 — CI drift gate fires on upstream releases**, not just project
  changes. `OPEN`, design question, out of scope for this session.
- **N2 — mypy not wired into CI.** `OPEN`. This session's `mypy src/` run:
  18 errors, all `import-untyped`, 0 real — same shape as every prior
  session.
- **N3 — `get_gee_client` is unreachable dead code.** `OPEN`, deliberate
  (ADR-17 leaves it paired with a future GEE consumer or removed together).
- **N4 — P1-4 "logged per scene" is unadjudicated.** `OPEN`.
- **N5 — `compute_baseline` is O(ROIs × weeks × years) in Python loops.**
  `OPEN`, irrelevant at 4 ROIs, revisit on ROI expansion.
- **N6 — `data/` storage.** Reframed by ADR-36 (batching means the raw
  corpus never lands on disk at once); `OPEN` only in the sense that no
  backup/Drive story exists for Colab session resets under ADR-07.
- **N7 — `libomp` needed for `xgboost` on macOS.** `OPEN` as a portability
  note. Confirmed this session: `xgboost` still imports cleanly on **this**
  machine; this is a local Homebrew fix from a prior session, not something
  the repository carries — a fresh clone or Colab session needs it redone.
- **~~N8~~ — ADR-35 unratified.** Resolved `fe5ad97` (2026-08-21). Confirmed
  this session: `docs/architecture_decisions.md` line 419 reads
  `STATUS: ACCEPTED 2026-08-21`.
- **N9 — `max_gap_interpolation_days` has never fired on real data.**
  `OPEN`. Restated in § 4 as an explicit untested path — the pilot's gaps
  are months, not days, so the short-gap interpolation branch has zero
  real-data exercise despite being unit-tested.
- **~~N10~~ — Orphaned scenes never swept.** Resolved `ec94e2b` (the rule),
  then `7d10bf0` (the last-batch gap in that rule), then **live-verified
  2026-08-21** (`335ca93`, § 4).

---

## §6 — ADR ledger

40 ADRs, ADR-01 through ADR-40, all present — confirmed by grep this session,
cross-checked against the TOC count (40 entries). **Every ADR is `ACCEPTED`**
except:

- **ADR-35 — the only ADR with an explicit status line**, because it is the
  only one that was ever anything other than immediately accepted. History:
  drafted `PROPOSED` in one session, carried `PROPOSED — awaiting user
  approval` across three more, **ratified `ACCEPTED 2026-08-21`** with a
  third outcome added at ratification (`fe5ad97`). The third outcome —
  insufficient statistical power, distinct from a tested-and-failed
  model — exists because `minimum_testable_n(0.58, 0.01) = 231` (confirmed
  this session, independently re-derived, not read off a prior report; see
  § 9).

**ADRs whose *text* was corrected after being found to assert something
false** (not amendments to the decision, corrections to the record):

- **ADR-36** — originally claimed a crash between the manifest write and the
  file deletion cost "nothing." A live rehearsal (2026-08-19) proved this
  false: it caused a silent double-count. The ADR text carries a `>` corrected
  block stating this in place, rather than being silently rewritten.
- **ADR-37** — corrected `signal.summarize_coverage`'s
  `low_coverage_dates_all_interpolated` key, which was misnamed (a NaN pass
  rate means *unobserved* per ADR-26, not *interpolated* — on pilot data the
  true interpolated count is 0, the old key read 1,080).
- **ADR-38** — records that `build_features`' lag semantics were audited and
  found *correct* (a positional shift equals a calendar shift because the
  composite is one contiguous row per date), while its rolling-window
  `min_periods` default was found *broken* (silently required N consecutive
  non-NaN observations, making 28-day windows nearly always undefined at
  realistic coverage rates) and fixed.

**Body-order note, not a status issue:** ADR-35 through ADR-40 do not appear
in strictly ascending order in the file body (35, 38, 37, 36, 39, 40) — the
TOC is in correct numerical order; only the body positions drifted as ADRs
were appended across sessions. Cosmetic, confirmed this session, not fixed
(out of scope for a docs-audit-only session; flagged for whoever next edits
that file).

---

## §7 — Data inventory

Every figure read from disk this session.

```text
data/raw/                88 entries, 51,305,500 KB total
                          87 files matching S5P_*.nc (real Sentinel-5P
                          scenes, pilot download from a prior session)
                          1 file: _cds_auth_check.nc — an ERA5 probe
                          artifact from notebook 00's auth-check cell,
                          left over from BEFORE that cell was fixed to
                          write into a tempdir. It sits in a directory
                          documented as immutable Sentinel-5P scenes.
                          Harmless to sweep_orphaned_scenes (keyed on
                          manifest membership, this file is never in any
                          manifest) but will be misread as a corrupt or
                          unexpected product by any future code that globs
                          data/raw/*.nc expecting only S5P files. Not
                          deleted this session (data/ is read-only this
                          session, and it was already prohibited in the
                          two prior sessions that touched this file).

data/processed/
  no2_daily.parquet       4,536 rows. date, roi_id, no2_mean,
                          no2_pixel_count, qa_pass_rate, gap.
                          Span: 2019-01-29 -> 2022-03-07.
  anomaly_daily.parquet   4,536 rows. date, roi_id, anomaly_score,
                          wind_corrected_anomaly, holiday_flag,
                          qa_pass_rate, low_confidence_baseline.
                          *** MISSING wind_speed_ms *** — stale
                          pre-ADR-29 schema (B3). Same span.
  ciai_daily.parquet      1,134 rows. date, ciai_score, roi_count,
                          low_coverage. Same span. Only 31 of 1,134 rows
                          have a non-null ciai_score; 1,112 of 1,134 are
                          low_coverage=True.
  acquired_scenes.parquet ABSENT — no batch has completed in this
                          working tree.
  no2_partials.parquet    ABSENT — same reason.

data/external/            DOES NOT EXIST AS A DIRECTORY. china_pmi.csv
                          (B4) is user-supplied and must never be
                          fabricated.

data/rehearsal/           Does not exist — correctly cleaned up after
                          every live rehearsal session to date.

outputs/                  Does not exist. No model, no figure, no
                          MODEL_CARD has ever been produced in this
                          working tree.
```

---

## §8 — The acquisition operating manual

Written so a cold instance, or the user directly, can run Phase 1 without
re-deriving anything.

### The function to call

`acquisition.run_batch_loop(scenes, dest_dir, *, token_provider,
manifest_path, partials_path, rois, batch_scenes, free_space_margin_gib,
rate_limit_per_hour) -> dict`. Notebook 01, section 4, already builds every
argument from config and calls it — confirmed by reading the notebook this
session. Running the notebook top-to-bottom **is** starting the acquisition.

### The per-batch sequence — do not reorder

```text
0. sweep_orphaned_scenes  — reclaim what a crashed batch left behind,
   BOTH unconditionally once before the loop starts AND again at the top
   of every batch iteration (the first catches a crash on the prior
   run's LAST batch; the second catches a crash within the current run)
1. require_free_space     — refuse a batch that would not fit; raises
   OSError, uncaught, ends the run
2. bulk_download           — fetch, re-authenticating in place on token
   expiry (ADR-27)
3. select_downloaded       — the subset that actually landed; NEVER the
   whole requested batch (a failed download must stay unacquired)
4. build_scene_partials -> append_partials  — reduce to additive sums,
   append atomically; idempotent on scene_name (a re-processed batch
   overwrites, never doubles, its own contribution)
5. record_acquired         — mark only what was downloaded, atomically
6. delete_batch_files      — only now; reclaims the disk
```

Steps 4→5→6 are the crash-safety contract: a crash before step 4 costs one
batch of re-download; between 4 and 5, the append is idempotent so no
double-count; between 5 and 6, the scene stays on disk until the next sweep
(step 0) reclaims it — including on the run's very next invocation, even if
that invocation has nothing left to do.

### The numbers

```text
Config (read fresh from config/model_params.yaml this session):
  acquisition_batch_scenes:            200
  acquisition_free_space_margin_gib:   100
  cdse_rate_limit_per_hour:            100   (= 36 s/scene)

Corpus size — LAST FULL ENUMERATION 2026-08-21, NOT re-enumerated this
session (a full unique-scene count with per-product ContentLength takes
several minutes of catalogue paging; this session's scope is documentation,
not a fresh full crawl):
  4,513 unique OFFL/RPRO scenes, ~2.45 TiB total, largest single batch
  measured at 116.14 GiB (batch #20 of 23).

FRESHNESS CHECK run this session (count-only, no ContentLength, ~2 sec):
  summed per-ROI product counts (BTH+YRD+PRD+SX, includes cross-ROI
  duplicates): 15,323, up from 15,301 measured 2026-08-20 — consistent
  with the catalogue growing by a small number of new products per day.
  The unique-scene figure above should be treated as approximately
  current, not exact, until re-enumerated.

Peak working set:        116.14 GiB (largest batch) + 100 GiB margin
                          = 216.14 GiB
Free space (this session): 841,735,700,480 bytes = 783.94 GiB
Headroom:                 ~568 GiB, ~3.6x the peak requirement — LAST
                          COMPUTED WITH THE 2026-08-21 CORPUS FIGURE;
                          free space itself is fresh (this session),
                          the corpus side of the comparison is not.

Batches:                  23 (last holds 113 scenes) — 2026-08-21 figure
Wall time per batch:      ~2.0 h at the 100/hr rate limit
Wall time total:          45-63 h (45h at the rate limit; up to 63h at
                          the ~50s/scene pace actually observed in the
                          original 2026-08-19 pilot download)
Network traffic:          ~2.45 TiB total — this is TRAFFIC, not disk
                          usage; disk peak stays at ~216 GiB throughout
                          because each batch is deleted after reduction
```

### Crash behaviour, by where it happens (from § 4's live-verified matrix)

| Crash point | Cost |
|---|---|
| During download | One batch's worth of re-download. Nothing manifested, nothing in partials for that batch — live-verified. |
| Between partials-append and manifest-write | Re-processed on resume; idempotent append absorbs it, no double-count — live-verified. |
| Between manifest-write and delete, non-last batch | Files reclaimed by the next batch's in-loop sweep — live-verified in a fixture-level test; not the live-rehearsal's primary case. |
| Between manifest-write and delete, LAST batch | Files reclaimed by the unconditional pre-loop sweep on the next invocation — **live-verified 2026-08-21, mutation-checked against real bytes.** This was the actual bug (fixed `7d10bf0`) that made the earlier rows in this table worth stating explicitly rather than assuming. |

### What the human operator must do

- **Disable system sleep for the run's duration** — `caffeinate -i` on macOS,
  or the OS equivalent. A sleeping machine ends the run; nothing already
  written is lost, but the remainder must be manually resumed.
- **This is not a start-and-walk-away job.** 45–63 hours across multiple
  sessions is expected (ADR-07); the design survives a session reset, but a
  human has to notice and restart it.
- **Safe interrupt points arrive roughly every 2 hours** (one per batch).
  Interrupting mid-batch costs at most that batch's downloads; nothing
  already recorded in the manifest is lost.
- **Do not manually touch `data/raw/` during a run.** The 87 pilot scenes and
  the auth-probe file are not part of the acquisition's working set and the
  sweep will not target them by name — but manual deletion during a live run
  is indistinguishable from corruption after the fact.

---

## §9 — The critical path forward

1. **B1 — user authorizes the acquisition.** Nothing technical remains; § 8
   is the complete operating manual. This is the only step requiring the
   user's decision.
2. **The acquisition runs.** 45–63 hours, resumable at ~2-hour batch
   boundaries (§ 8).
3. **Notebook 02 runs, closing the Phase 2 gate.** Regenerates
   `anomaly_daily.parquet` on the current schema (clearing B3) and produces
   the real `ciai_daily.parquet`.
4. **The coverage assessment happens here, BEFORE any Phase 3 training —
   not after.** This is a judgment this session makes explicitly, with
   reasoning, because getting the order wrong is how a power limitation gets
   misread as a modelling failure:

   - `minimum_testable_n(0.58, 0.01) = 231` — confirmed this session by
     direct function call, not inherited from a report.
   - The daily-qualification rate at which the projected *test-set* row
     count (post-`test_start_date`, at the `t+7` horizon, the more
     favourable of the two configured horizons) crosses 231 was
     **re-derived this session** by Monte Carlo simulation over the full
     `2019-01-01`–`2026-08-22` calendar span, 5 seeds per rate. Result:
     the crossover is **noisier and somewhat higher than a prior session's
     "roughly 0.645" estimate** — this session's runs put the mean test-set
     row count at 211 rows at q=0.645 (below 231) and did not clearly clear
     231 until roughly **q≈0.65–0.68**, with substantial seed-to-seed
     variance at every rate tested (e.g. at q=0.64: seed range 167–251
     rows). **Treat "≈0.65" as the operative threshold, not "0.645"** — this
     is a correction to a figure repeated in a prior session's task
     framing, made here because this session's own re-derivation disagreed
     with it and the forensic rule requires reporting that rather than
     repeating the inherited number.
   - This is knowable **the moment notebook 02 finishes** — `ciai_daily.parquet`
     directly gives the qualification rate — and does not require training
     anything.
   - **If the measured rate is below that threshold, Phase 3 is in ADR-35
     outcome 3 (insufficient power) by construction**, regardless of what a
     trained model's accuracy would have been. `test_start_date` is not
     moved, `roi_qa_pass_rate_threshold` is not lowered, the lag set is not
     shortened to manufacture rows — ADR-35 says so explicitly, and it is
     now `ACCEPTED`, in force.
5. **Phase 3 runs** (notebook 03), reporting PASS / tested-and-fails /
   UNDERPOWERED per ADR-35's three outcomes, whichever is live.
6. **Phase 4 runs** (notebook 04) — needs `china_pmi.csv` (B4), independent
   of the acquisition, sourceable at any time before this step.
7. **Phase 5 runs** (notebook 05), assembling the dashboard from Phases 3–4's
   real outputs.
8. **MODEL_CARD.md is written** — only once Phase 3 has produced real
   numbers to put in it.
9. **Merge and tag** — `main` is 7 README-only commits behind `origin/main`;
   reconcile that separately from this branch's merge, which is the user's
   call and has not been discussed this session.

**Independent of the entire numbered path above, doable at any time:**
sourcing `data/external/china_pmi.csv` (B4, blocks only step 6) and a Colab
install check (P0-1, blocks only one Phase 0 checklist item, blocks nothing
downstream).

---

## §10 — Corrections to the record

Found this session by checking claims against the repository rather than
against prior handoffs. Listed so the next instance does not need to
re-discover them.

1. **A prior handoff (superseded by this one) asserted the batch loop
   "cannot lose an observation."** This was **false when written** — a real
   defect (`record_acquired(batch)` recording failed downloads as acquired)
   made exactly that possible, and was fixed in `df57e1a`. The fix is real
   and confirmed present in the current codebase this session. The claim, as
   originally stated, was not qualified and should not have been.
2. **Two commit messages in this project's history (`7d10bf0`, `12794bd`)
   contain inaccurate prose about which commit contains which file.**
   `7d10bf0`'s message says two specific fixes were "recorded in the next
   commit" when they are in `7d10bf0` itself. `12794bd`'s message claims it
   shares a doc-file diff with the next commit, when that file is entirely
   in `fe5ad97`. Neither commit was amended (per this project's standing
   no-amend rule); both corrections were written into a prior handoff and
   are preserved in this rewrite. Verify any claim about "which commit has
   X" with `git show --stat <sha>`, not by reading a commit's own message.
3. **A prior session's estimate of "qualification rate ≈0.645 crosses the
   power threshold" does not reproduce exactly.** This session's independent
   Monte Carlo re-derivation (§ 9) puts the crossover closer to 0.65–0.68
   with real variance. Not a large discrepancy, but repeating "0.645" as a
   precise figure overstates the precision of a projection that itself rests
   on an admittedly-violated independence assumption about cloud cover.
4. **`data/raw/` has been called "88 pilot scenes" in at least one prior
   session's prose.** It is 87 Sentinel-5P scenes plus one ERA5 auth-probe
   file (§ 7). The count "88" is correct; the description "88 pilot scenes"
   is not.

---

## §11 — Instructions to the next instance

**Read in this order:** this file in full, then `docs/CLAUDE.md` and
`docs/workflow.md` before touching any code, then `docs/architecture_decisions.md`
only for the specific ADR a task references — it is 40 entries long and
reading it end to end is not a substitute for reading the task.

**Do not re-litigate, without new repository evidence:**

- The lag semantics in `model.build_features` (ADR-38). A positional shift
  equals a calendar shift *because* the composite is one contiguous row per
  date — audited, explained, asserted by a contiguity check. This looks
  wrong on first read and is not.
- The `record_acquired`-after-`append_partials`-before-`delete_batch_files`
  ordering (ADR-36, ADR-39). A real crash proved why this exact order
  matters, twice, at two different points in that ordering, on real data.
- ADR-35's three outcomes, now `ACCEPTED`. Do not silently reopen it; if the
  user wants to amend it, that is their call to initiate.

**A technique that does NOT generalize — do not reuse it without re-deriving
the reasoning:** the 2026-08-21 rehearsal's mutation check monkeypatched
`sweep_orphaned_scenes` to a no-op **for the whole function**, and treated
that as equivalent to removing only its pre-loop call site. That equivalence
held **only** because, for that specific resume call, nothing was pending —
so the in-loop call site was dead code for that one invocation. Applied to
any scenario with pending batches, neutering the whole function would also
disable the in-loop sweep, which is a different and unintended mutation. Any
future mutation check needs its own version of this argument, not a copy of
this one.

**Before starting the acquisition (B1), read §8 in full** — it is written to
be sufficient on its own, including what a crash costs at every step and what
the human operator must do.

**Before training anything in Phase 3, read §9 item 4.** Measure the
qualification rate from `ciai_daily.parquet` first. Do not discover
ADR-35's outcome 3 after training instead of before.

**Verify, do not inherit, every number you plan to act on.** This file
contains one already (§10 item 3) that disagreed with a prior session's
figure on direct re-derivation. The pattern is not exotic; it is what
happens whenever a number is checked instead of copied.
