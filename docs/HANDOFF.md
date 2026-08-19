# HANDOFF — Session State Checkpoint

> **Ephemeral.** This is a state checkpoint for the next session, not permanent
> project structure. It is an *index into* the authoritative docs, never a
> competing source of truth. If it contradicts `docs/architecture_decisions.md`,
> the ADR wins — and the contradiction is a bug in this file.
>
> **Written:** 2026-08-19 (supersedes the 2026-08-09 checkpoint).
> **Branch:** `phase-1-2-implementation` @ `9cadfeb`
> (branched from `main`, not merged, not pushed — see § 6).
> **Suite at write time:** 315 passed.

---

## 1. Current Project State

Status vocabulary is the one defined in the handoff request: `VERIFIED`,
`IMPLEMENTED`, `PARTIAL`, `OPEN`, `BLOCKED`, `N/A`.

**Read `docs/implementation_roadmap.md` for the checklist itself.** The items
below are quoted only enough to be identifiable.

### Phase 0 — Setup

**P0-1 — "All libraries install without error in a fresh Colab session"**
Status: `OPEN`
Evidence: a fresh **local** venv on Python 3.12.13 installed cleanly from
`requirements.lock` and ran the full suite (session 2026-08-09). **Colab itself
was never used in any session.**
Reference: `docs/architecture_decisions.md` § ADR-22 (environment), § ADR-07
(Colab is the primary runtime).
Remaining: run the install in an actual Colab session. The lockfile is
`--universal` with platform markers, so Colab/Linux resolution is covered on
paper but unproven.

**P0-2 — "CDSE bearer token returned successfully"**
Status: `VERIFIED`
Evidence: live tokens obtained repeatedly against the real CDSE Keycloak
endpoint across sessions, including 3 mid-run re-authentications during the
2026-08-09 pilot (see `§ 5 Verification Ledger`), and again on 2026-08-19 from
executed cell 4 of `00_setup_and_auth.ipynb` (2,363-char token).
Roadmap checkbox ticked 2026-08-19 — it had lagged the ledger.
Reference: `src/auth.py::get_cdse_token`, `tests/test_auth.py`.

**P0-3 — "GEE initialized with project ID"**
Status: `N/A`
Evidence: removed as a gate. No pipeline module calls Earth Engine.
Reference: `docs/architecture_decisions.md` § ADR-17. Roadmap line is struck
through. `src/auth.py::get_gee_client` is retained but unreachable — ADR-17
records the pending keep-or-remove decision.

**P0-4 — "CDS API key validated"**
Status: `VERIFIED`
Evidence: re-verified 2026-08-19 **from within the notebook** (executed cell 7):
request `62dc5216-bbea-43d0-999d-a35169f341a6`, status `accepted` → `successful`
in ~35 s, 24.6 kB netCDF written to `data/raw/_cds_auth_check.nc` (25,171 bytes)
containing variable `u10`, shape `(1, 2, 2)`, first value `0.3875`. The earlier
2026-08-09 standalone request (26.6 s) stands as corroboration. The ERA5 licence
blocker from the prior session is cleared.
Roadmap checkbox ticked 2026-08-19 — it had lagged the ledger.
Reference: `src/auth.py::get_cds_client`, `src/correction.py::fetch_era5_wind`.

**P0-5 — "`00_setup_and_auth.ipynb` runs top-to-bottom after credential entry only"**
Status: `VERIFIED` (local runtime only — **not** Colab; see P0-1)
Evidence: executed top-to-bottom 2026-08-19 via `nbclient` (kernel `python3`
from `.venv`, cwd `notebooks/`), 41.6 s wall clock, executed copy saved in
place. All six completion conditions checked explicitly:
1. All 7 code cells carry non-null `execution_count` (1–7, in order).
2. Zero `output_type: error` outputs; `nbclient` ran with `allow_errors=False`,
   so any raise would have aborted the run.
3. The CDS cell performed a **real retrieval**, not client construction — see
   P0-4 above for the request id, queue transitions, and the file it wrote.
4. The GEE cell printed `GEE_PROJECT not set — skipping (optional, ADR-17).`
   See the caveat directly below.
5. No credential value appears anywhere in the saved `.ipynb` — checked by
   substring-matching every non-empty `.env` value against the whole file
   (0 hits) and by scanning for JWT-shaped strings (0 hits).
6. Credential output is names and lengths only: `Loaded 3 credentials:
   CDSE_USERNAME, CDSE_PASSWORD, CDS_API_KEY` and `CDSE token acquired
   (2363 chars).`
**Caveat on condition 4 — read this before trusting it.** The local `.env` has a
non-empty `GEE_PROJECT`, which would have driven the cell into
`ee.Authenticate()`'s interactive browser flow. The run therefore set
`GEE_PROJECT=""` in the kernel's process environment first; `load_dotenv()` does
not override an already-present key, so the documented ADR-17 / `.env.example`
default (blank) is what the cell saw. That is the exact condition the DoD item
names. **The `GEE_PROJECT`-set branch was not exercised and remains unverified.**
Diff footprint: outputs, `execution_count`, nbformat-4.5 cell `id`s (the file
had none; `nbformat` adds them on write), and kernel-recorded `language_info`.
**No cell source and no cell ordering changed** — verified by comparing sources
cell-by-cell against `HEAD`.
Reference: `notebooks/00_setup_and_auth.ipynb`.

### Phase 1 — Data Acquisition

**P1-1 — "`data/processed/no2_daily.parquet` exists with schema …"**
Status: `VERIFIED`
Evidence: file exists, 4,536 rows, columns exactly
`date, roi_id, no2_mean, no2_pixel_count, qa_pass_rate, gap`, dtypes as
specified. Built from 87 real scenes.
Reference: `src/raster.py::build_no2_daily`, `tests/test_raster.py`,
`docs/data_pipeline.md` § Phase 1.
Note: the *schema* is verified; the *coverage* is not — see P1-3.

**P1-2 — "`(date, roi_id)` uniqueness enforced — … pixel-count-weighted mean"**
Status: `VERIFIED`
Evidence: real artifact has zero duplicate `(date, roi_id)`; `build_no2_daily`
raises rather than saving a violated key; weighted-mean merge and pass-rate
recombination are unit-tested
(`test_build_merges_same_day_scenes_by_pixel_count_weight`,
`test_build_recomputes_pass_rate_from_summed_totals`).
Reference: `docs/architecture_decisions.md` § ADR-18 (`roi_pixel_total` is the
intermediate that makes pass rates combinable).

**P1-3 — "Data covers 2019-01-01 to present for all 4 ROIs"**
Status: `OPEN`
Evidence: current artifact spans **2019-01-29 → 2022-03-07 and is sparse** —
191 observed ROI-days total (BTH 53, SX 54, YRD 43, PRD 41) out of 4,536 rows.
This is staged-pilot data, deliberately not full coverage.
Reference: `docs/implementation_roadmap.md` § Phase 1;
`config/model_params.yaml` → `acquisition_start_date`.
Remaining: the full ~200+-scene acquisition. **Pilot cleared its gates and the
recommendation is GO — but the user deferred starting it as a separate,
deliberate decision. Do not start it unprompted.** See `§ 4 Blocking`.

**P1-4 — "QA filter applied and pass rate logged per scene"**
Status: `PARTIAL`
Evidence: the filter is applied and verified against a real product —
`qa_value` is `uint8` with `scale_factor 0.01`, decoded to 0–1, and `open_nc`
rejects an undecoded file. `qa_pass_rate` is persisted per `(date, roi_id)`.
**Per-*scene* logging is not implemented**; `build_no2_daily` logs aggregate
scene counts only.
Reference: `docs/architecture_decisions.md` § ADR-08, § ADR-18;
`src/raster.py::apply_qa_mask`, `::extract_roi_mean`.
Remaining: decide whether per-ROI-day persistence satisfies the intent, or add
per-scene logging. Not yet adjudicated in any ADR.

**P1-5 — "No silent NaN rows — gaps flagged explicitly"**
Status: `VERIFIED`
Evidence: real artifact carries `gap` on every unobserved row (4,345 of 4,536);
short gaps interpolated, long gaps left NaN and flagged.
Reference: `docs/architecture_decisions.md` § ADR-19 (gap semantics), § ADR-26
(`gap` ≠ "unobserved" — attribution keys on `qa_pass_rate`).
`src/raster.py::flag_and_interpolate_gaps`.

**P1-6 — "Re-running notebook skips already-downloaded files"**
Status: `VERIFIED`
Evidence: the pilot resume reported `60 downloaded, 21 already present,
0 failed` against real CDSE. Idempotency is also unit-tested.
Caveat: verified for `bulk_download`, **not** by re-running the notebook (P1-8).
Reference: `docs/architecture_decisions.md` § ADR-15;
`src/acquisition.py::download_scene`.

**P1-7 — "Parquet write is atomic (ADR-11)"**
Status: `IMPLEMENTED`
Evidence: `io_utils.write_parquet_atomic` (temp-file + `os.replace`) with
interrupted-write tests for all three writers — `build_no2_daily`,
`save_anomaly_daily`, `save_ciai_daily` — each asserting the prior parquet
survives byte-identical and no `.tmp` remains.
Reference: `docs/architecture_decisions.md` § ADR-11; `tests/test_io_utils.py`.
Remaining: failure is *simulated*, never observed under a real crash. Marked
`IMPLEMENTED` rather than `VERIFIED` on that distinction alone.

**P1-8 — "`01_data_acquisition.ipynb` runs top-to-bottom reproducibly"**
Status: `BLOCKED` (was `OPEN`; reclassified 2026-08-19)
Evidence: **never executed** — all `execution_count: null`. The underlying
functions are real-data verified; the notebook wiring is not.
Why `BLOCKED` and not `OPEN`: inspection on 2026-08-19 confirms the notebook is
not a light wiring check — cell 4 sets `DATE_END = date.today()`, cell 8 queries
all 4 ROIs across the full window, and cell 10 calls `bulk_download` on the
result. **Executing this notebook *is* the full acquisition.** It cannot be run
for P1-8 without also doing P1-3, so it inherits B1's user gate.
See also **B2** in `§ 4` — the `bulk_download` call passes no `token_provider`.
Reference: `notebooks/01_data_acquisition.ipynb`.

### Phase 2 — Signal Engineering (context only; gate not yet assessed)

Not requested in detail, but substantial Phase 2 code exists and bears on the
next steps. `src/signal.py`, `src/correction.py`, `src/calendar_utils.py` are
implemented and unit-tested; the full chain has been run once on real pilot data
via scripts. `notebooks/02_signal_engineering.ipynb` is wired but **never
executed**. The Phase 2 wind-correction gate measured **4/4 ROIs reducing
variance vs a 0.75 floor** on pilot data — real but not full-coverage, so the
gate is not formally satisfied. Phase 2 DoD is otherwise unassessed.

---

## 2. Session Changelog

### Session 2026-08-19 (this checkpoint)

Scope was deliberately narrow: execute `00_setup_and_auth.ipynb` and close P0-5.
No `src/` code was written, read broadly, or refactored.

| Path | Substantive change |
|---|---|
| `notebooks/00_setup_and_auth.ipynb` | **Executed and saved.** Outputs + `execution_count` + nbformat cell ids + `language_info`. No source change. |
| `docs/implementation_roadmap.md` | Phase 0: ticked P0-2, P0-4, P0-5. P0-1 left unticked. |
| `docs/HANDOFF.md` | Rewritten to this state. |

Commands actually run:

```text
git status                                  clean at start
pytest -q                                   315 passed (before and after)
pip install nbclient ipykernel              into .venv only — see § 6
nbclient execute 00_setup_and_auth.ipynb    7/7 cells, 41.6 s, no errors
secret scan of the saved .ipynb             0 hits
netCDF4 read of _cds_auth_check.nc          u10 present, shape (1, 2, 2)
```

Not run: the full acquisition; `01`/`02` notebooks; any Colab session.

Decisions made this session:

| Decision | Authority | Status |
|---|---|---|
| P0-5 closes on local execution; Colab (P0-1) stays open and separate. | `docs/implementation_roadmap.md` (they are two distinct items) | Finalized |
| Notebook executed with `GEE_PROJECT` blanked, matching `.env.example` and ADR-17. | ADR-17 | Finalized |
| P1-8 reclassified `OPEN` → `BLOCKED`: running notebook `01` *is* the full acquisition. | Notebook `01` cells 4/8/10 | Finalized |
| Roadmap checkboxes for P0-2 / P0-4 ticked to match the ledger. | § 5 + this session's live calls | Finalized |

### Session 2026-08-09 (prior)

### Files created
| Path | Purpose |
|---|---|
| `docs/HANDOFF.md` | This checkpoint. |

### Files modified
| Path | Substantive change |
|---|---|
| `src/acquisition.py` | Added `token_provider` re-authentication path (ADR-27). |
| `src/signal.py` | `summarize_coverage` gained `low_confidence_fraction` / `extreme_anomaly_count` (ADR-28); added `_EXTREME_ANOMALY_THRESHOLD`. |
| `src/correction.py` | Annotation fix only: `cds_client`/`ds` typed `Any` (mypy baseline). |
| `docs/architecture_decisions.md` | Added ADR-27, ADR-28; TOC and range updated. |
| `docs/module_specifications.md` | `bulk_download` signature updated for `token_provider`. |
| `requirements.lock` | Regenerated (upstream `setuptools` 83→84 on the unsupported Intel-macOS branch). |
| `data/processed/*.parquet` | Regenerated from 87 real scenes — **generated artifacts, see § 6.** |

### Functions/classes implemented or modified
- `src/acquisition.py::bulk_download` — optional keyword-only
  `token_provider: Callable[[], str] | None`. Spec: ADR-27.
- `src/acquisition.py::_download_with_reauth` — **new** private helper owning the
  retry, so `download_scene` stays auth-unaware. Spec: ADR-27.
- `src/acquisition.py::_MAX_REAUTHENTICATIONS` — **new** constant (3,
  reset on success).
- `src/signal.py::summarize_coverage` — two new disclosure keys. Spec: ADR-28.

### Tests added or modified
| File | Behavior covered | Result |
|---|---|---|
| `tests/test_acquisition.py` | 5 new: re-auth + continue, same-scene retry, no-provider still aborts, bounded give-up, allowance resets after success (ADR-27). | pass |
| `tests/test_signal.py` | 2 new: thin-baseline disclosure keys, zero-when-absent (ADR-28). | pass |

### Commands actually run
```text
pytest -q                                   315 passed
black --check src/ tests/ scripts/          clean
uv pip compile … --output-file /tmp/…       lock in sync (after regeneration)
nslookup (system resolver) ×3               all CDSE/CDS hosts resolved, 15:32 / 15:39 / 16:14
python -c socket.gethostbyname              download host resolves from Python
cdsapi minimal ERA5 request                 HTTP success, 26.6 s, variable u10
CDSE token + 81-scene pilot download        81/81 saved, 0 failed, 3 re-auths
build_no2_daily on 87 real scenes           4,536 rows written
full Phase 2 chain on real data             ciai_daily + anomaly_daily written
mypy src/                                   8 errors, all missing third-party stubs
```
Not run: any notebook; any Colab session; the full acquisition.

### Decisions made this session
| Decision | Authority | Status |
|---|---|---|
| `bulk_download` takes a token provider; `acquisition.py` still holds no credentials. | ADR-27 | Finalized |
| Thin-baseline anomalies are disclosed, not filtered. | ADR-28 | Finalized |
| Pilot recommendation: GO for the full run, conditional on using `token_provider`. | — (this file, § 4) | **Provisional — awaiting user decision** |

---

## 3. Exact Continuation Point

Phase 0 has exactly one item left, and it needs a runtime this project has never
used. Everything after it is behind the user's acquisition decision.

```text
NEXT ACTION (recommended):
Close P0-1 — install from requirements.lock in a real Google Colab session and
run the suite there. This is the last open Phase 0 item, and ADR-07 makes Colab
the primary runtime, so it has never actually been exercised.

Read first:
- docs/implementation_roadmap.md § Phase 0
- docs/architecture_decisions.md § ADR-22 (lockfile), § ADR-07 (Colab)
- docs/project_overview.md § Local Setup

Completion condition:
A fresh Colab session installs from requirements.lock with no error and runs
pytest -q green. Note the lock is --universal with platform markers, so
Colab/Linux resolution is covered on paper but has never been proven.

Caveat: this needs a human in a browser. It is not executable headlessly from
this repo, so it may be a user task rather than an agent task.
```

If the user authorizes the full acquisition instead, that is `§ 4 B1`, and
**B2 must be resolved before the run starts**, not during it.

Do **not** execute `notebooks/01_data_acquisition.ipynb` to close P1-8. It is
not a wiring check; it is the acquisition itself. See P1-8 in `§ 1`.

---

## 4. Open Questions, Blockers, and Gates

### Blocking

**B1 — The full acquisition needs explicit user authorization.**
Why it matters: P1-3 cannot close without it, and it gates the entire Phase 2
formal assessment. The pilot cleared every technical gate and the recommendation
is GO, but the user deferred the decision deliberately.
To resolve: user says start. Two conditions attach — pass `token_provider` (a
token covers ~17 scenes; without it the run aborts 12–15 times), and expect
**~43+ hours**, not 20, for 4 ROIs across 2019–present at 36 s/scene pacing.
Reference: `docs/architecture_decisions.md` § ADR-27; `§ 5` below.

**B2 — Notebook `01` calls `bulk_download` without a `token_provider`.**
Found by inspection 2026-08-19, not yet acted on. ADR-27 added the re-auth path
and § 4 B1 makes passing it a *condition* of the GO recommendation, but
`notebooks/01_data_acquisition.ipynb` cell 10 still calls:
`bulk_download(scenes, RAW_DIR, token, rate_limit_per_hour=...)` — positional
token, no provider. A CDSE token covers roughly 17 scenes; a 200+-scene run
would abort 12–15 times. **Fix the cell before any full run**, passing a closure
over `auth.get_cdse_token`. Nothing is broken today because the notebook has
never been run.
Reference: `docs/architecture_decisions.md` § ADR-27; `src/acquisition.py::bulk_download`.

### Non-blocking

**N1 — CI drift gate fires on upstream releases, not just our changes.**
It compares the lock against a *fresh resolution*, so any transitive dependency
publishing a new version turns CI red. It did exactly that in the 2026-08-09
session (`setuptools` 83→84). Erodes the signal it exists to provide.
To resolve: redesign the gate to check the lock *satisfies* `pyproject.toml`
rather than *equals* a fresh resolve. Not attempted — it is a design change.
Reference: `.github/workflows/ci.yml`, `docs/architecture_decisions.md` § ADR-22.

**N2 — mypy is not wired into CI and has no clean baseline.**
`mypy src/` → 8 errors, **all** missing third-party stubs, zero real type errors.
Clearing them needs `pandas-stubs`, `types-PyYAML`, `types-lunardate` (a
dependency change → lockfile regeneration) plus `ignore_missing_imports` for
`cdsapi`, which ships none. `python_version` is deliberately `3.11` (the
declared floor, not the 3.12 runtime).
To resolve: user decides whether mypy should gate CI.

**N3 — `get_gee_client` is unreachable dead code.**
Kept deliberately. The open question is the *pairing*: either GEE gets a
consumer, or the function + its test + the `earthengine-api` dependency + the
`.env.example` entry are removed together.
Reference: `docs/architecture_decisions.md` § ADR-17.

**N4 — P1-4 "logged per scene" is unadjudicated.** See P1-4 above.

**N5 — `compute_baseline` is O(ROIs × weeks × years) in Python loops.**
Deliberately not optimised; irrelevant at 4 ROIs. Trigger for revisiting is ROI
expansion.
Reference: `docs/architecture_decisions.md` § ADR-03 (tracked-consequence note).

**N6 — `data/` is 49 GB and will grow several-fold.** Gitignored. ADR-07 expects
these artifacts to survive Colab resets, which implies a Drive/backup story that
does not exist yet.

### Verification pending

- **Atomic parquet writes** (P1-7) — simulated, never observed under a real crash.
- **Notebooks `01` and `02`** — wired, never executed. `00` is now executed and
  verified (P0-5); `01` is gated on B1 because running it *is* the acquisition.
- **Colab environment** — never used, despite being the ADR-07 primary runtime.
  P0-5 was closed on a **local** kernel; that says nothing about P0-1.
- **The `GEE_PROJECT`-set branch of notebook `00`** — only the skip path ran.
- **Phase 2 gates** — COVID-drop visibility, LNY drop in every year, and the
  `low_coverage` fraction all require full-coverage data. The wind gate measured
  4/4 on pilot data but is not formally satisfied.
- **ADR-28 disclosure at scale** — pilot `low_confidence_fraction` was 0.858,
  inflated by the thinned prior year. ADR-10 means the COVID window keeps
  `baseline_years_used = 1` even at full coverage; the number must be re-read
  after the full run.

---

## 5. Verification Ledger

All entries are session 2026-08-09 unless marked 2026-08-19.

```text
Unit tests:                 VERIFIED — 315 passed (pytest -q), Black clean.
                            Re-run 2026-08-19: still 315 passed.
Notebook execution:         VERIFIED (00 only, 2026-08-19) — 7/7 code cells,
                            41.6 s, zero errors, allow_errors=False, local
                            kernel. NOT Colab. 01 and 02 still unexecuted.
Integration tests:          NOT VERIFIED — no test exercises >1 module together.
                            Cross-module behavior was checked only by ad-hoc
                            driver scripts, which are not in the repo.
External API auth:          VERIFIED — CDSE token live (incl. 3 mid-run
                            re-auths); CDS/ERA5 live (minimal request, 26.6 s).
                            Re-confirmed 2026-08-19 from inside notebook 00:
                            CDSE token 2,363 chars; CDS request
                            62dc5216-…-a35169f341a6 accepted → successful,
                            u10 netCDF written and read back.
Secret hygiene:             VERIFIED (2026-08-19) — no .env value and no
                            JWT-shaped string appears in the saved notebook.
Real data retrieval:        VERIFIED — 81/81 pilot scenes, 0 failures, ~49 GB.
                            src/acquisition.py.
Real data processing:       VERIFIED — 87 scenes → no2_daily.parquet (4,536
                            rows). Real values sanity-checked; QA/swath/scaling
                            behavior confirmed against a real product (ADR-18).
End-to-end pipeline:        PARTIAL — full chain (acquisition → raster → signal
                            → correction → calendar → CIAI → saves) ran on real
                            data via scripts. NOT run through the notebooks,
                            which are the documented entry points.
Statistical validation:     NOT VERIFIED — pilot is not statistically
                            meaningful. Wind slopes were negative for all 4 ROIs
                            (physically correct) and variance fell 2.4–7.8%, but
                            on ~30–37 points per ROI over one month.
Performance/resource:       VERIFIED (partial) — 543 MB/scene mean; 81 scenes
                            ≈ 75 min wall clock, pacing-dominated (36 s of ~50 s
                            per scene); 800 GB disk free.
```

---

## 6. Repository State

- **Branch:** `phase-1-2-implementation`, branched from `main` at `316e00e`.
  **Not merged to `main` and not pushed.** To merge when you're ready:
  `git checkout main && git merge phase-1-2-implementation`
- **HEAD:** `9cadfeb` — "docs(handoff): correct branch reference to match
  committed state", on top of `f3b0e2d` (the Phase 1/2 implementation, 35 files).
- **Working tree:** at handoff time, modified and **uncommitted**:
  `notebooks/00_setup_and_auth.ipynb` (executed), `docs/implementation_roadmap.md`,
  `docs/HANDOFF.md`. Nothing else. `data/` is gitignored and was not
  committed; `.env` was not committed.
- **Newly created 2026-08-19:** nothing tracked. `data/raw/_cds_auth_check.nc`
  (25 kB) is written by notebook cell 7 on every run; it is gitignored and
  harmless — no module globs `data/raw/`, scenes are addressed by explicit path.
- **Created in recent sessions, still central:** `src/acquisition.py`,
  `src/raster.py`, `src/signal.py`, `src/correction.py`, `src/calendar_utils.py`,
  `src/io_utils.py`, their tests, `notebooks/01`–`02`, `scripts/`,
  `requirements.lock`, `.github/workflows/ci.yml`.
- **Actively being developed:** nothing mid-edit. The tree is consistent and green.
- **Generated artifacts — do not hand-edit:** `data/raw/*.nc` (87 files, ~49 GB,
  immutable once written per `docs/coding_standards.md`),
  `data/processed/*.parquet` (regenerate via the pipeline, never by hand).
  All of `data/` is gitignored.
- **Environment assumptions:** Python **3.12** (`/opt/homebrew/bin/python3.12`),
  `.venv` installed from `requirements.lock`. **2026-08-19: `nbclient` and
  `ipykernel` were added to `.venv` to execute notebooks.** They are *not* in
  `pyproject.toml` or `requirements.lock` and were deliberately left out — a
  `pip install --dry-run` confirmed they add only new packages and upgrade
  nothing already pinned, so the pipeline pins are untouched. A fresh clone
  needs `pip install nbclient ipykernel` before it can execute a notebook. If
  notebook execution should be a first-class dev workflow, they belong in the
  `dev` extra — that is a dependency change and was not made unilaterally — install from the lock, not from
  `pyproject.toml`, which re-resolves and defeats the pin. Setup steps:
  `docs/project_overview.md` § Local Setup.
- **Credentials:** required variables and the optional one are documented in
  `docs/configuration.md` § Credentials and `.env.example`. `.env` is gitignored.
  **No secret values appear in this file or in any committed notebook output.**

---

## 7. Documentation Pointers

```text
Phase gates / DoD          → docs/implementation_roadmap.md § Phase 0, § Phase 1
Module call order          → docs/architecture.md § Module Call Order
Function contracts         → docs/module_specifications.md
Parquet schemas            → docs/data_pipeline.md § Phase 1, § Phase 2
Config keys + data contracts → docs/configuration.md
Credentials                → docs/configuration.md § Credentials
Style / magic-number policy → docs/coding_standards.md
Test philosophy            → docs/testing_strategy.md
Task workflow              → docs/workflow.md
Local setup                → docs/project_overview.md § Local Setup

CDSE API reality (OData, RPRO, download host) → ADR-16
TROPOMI file structure (group, swath, qa scaling) → ADR-18
Gap semantics              → ADR-19, ADR-26
Interpolated-row rules     → ADR-20
Baseline window + NaN rules → ADR-10, ADR-23
Wind correction            → ADR-04, ADR-24
Holiday anchors            → ADR-05, ADR-25
Environment / lockfile / CI → ADR-22
Token re-authentication    → ADR-27
Thin-baseline disclosure   → ADR-28
```

Live re-verification of the CDSE findings: `scripts/verify_live_cdse.py`
(manual, needs credentials, never runs in CI).

---

## 8. Instructions to the Next Claude Code Instance

1. Read `docs/CLAUDE.md`.
2. Read this file.
3. Read only the documents/ADRs listed under `NEXT ACTION`.
4. Verify repository state before modifying anything — run `pytest -q` and
   `git status` first, and confirm the tree is green before adding to it.
5. Do not redo completed work. Sections 1 and 5 are the record of what is done.
6. Do not reopen a finalized ADR without repository evidence of a contradiction.
   ADR-27 and ADR-28 are the newest and are finalized.
7. Do not mark anything `VERIFIED` without evidence you can point at. "The code
   exists" is not evidence. "Unit tests pass" is not evidence of real-data
   behavior.
8. Implement/verify only the `NEXT ACTION` first.
9. Run the verification the relevant DoD item actually demands.
10. Rewrite this file at the end of your session with the new state. It is
    ephemeral — replace it, do not append to it.

**Do not execute `notebooks/01_data_acquisition.ipynb`.** Running it is the full
acquisition, not a notebook smoke test — see P1-8 and B2.

**Do not start the full acquisition without the user asking.** It is a ~43-hour,
200+-scene job. The recommendation is GO and the technical gates are cleared, but
the decision is explicitly the user's.
