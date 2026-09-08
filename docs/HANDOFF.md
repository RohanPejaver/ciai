# HANDOFF — Session State Checkpoint

> **Ephemeral.** This is a state checkpoint, not permanent project structure —
> an *index into* the authoritative docs, never a competing source of truth.
> Where it contradicts `docs/architecture_decisions.md`, the ADR wins, and the
> contradiction is a bug in this file.
>
> **This file was rewritten wholly on 2026-09-08**, at the end of the session
> that ran B1 (the full Sentinel-5P acquisition) to completion and carried the
> pipeline through the Phase 2 gate and the Phase 3 coverage assessment.
> Every number below was produced by a command run this session against real
> data — not inherited from the prior handoff's prose, and not projected.

---

## §1 — Read this first

**CIAI (China Industrial Activity Index)** is a daily alternative economic
indicator derived from Sentinel-5P satellite NO₂ over four Chinese industrial
clusters, wind-corrected against ERA5 reanalysis, and validated against
China's manufacturing PMI.

**B1 (the full acquisition) is done.** 4,541 scenes, 2019-01-01 to
2026-08-30, manifest verified clean, zero scenes lost. Phase 1 is fully
`VERIFIED` — not `IMPLEMENTED`, `VERIFIED` — on real, complete data.

**Phase 2's gate has been run for real, for the first time, at full scale.**
8 of 9 Definition-of-Done items are `VERIFIED`. One — "LNY drop visible in
every year" — is `PARTIAL`: real, clear in 5 of 7 assessable years, not
clearly present in 2021 or 2025. That is reported here as a finding, not
smoothed into a pass.

**The coverage assessment (§6 of the operating prompt) has been run.** The
qualification rate is lower than any prior projection when measured over the
full 2019–2026 span (`q = 0.4995`), but the realized test-set size at
`test_start_date` clears `minimum_testable_n` comfortably for both horizons
(423 and 416 scored rows against a floor of 231). **ADR-35 outcome 1/2 is
live — Phase 3 is statistically reachable.** Whether a trained model actually
clears the accuracy bar is untested and out of this session's scope.

**Three real defects were found and fixed this session**, each exposed only
by running the pipeline at a scale nothing had exercised before: a
catalogue-query transport retry gap, a token-refresh retry gap, and an ERA5
per-request cost-limit that a single request over the full 7.7-year window
exceeded. All three are fixed, tested, committed, and pushed. Full detail in
§5 and §9.

**The one next action:** the user decides whether and when to run Phase 3
(notebook 03), under a separate brief. `china_pmi.csv` is sourced and
verified (B4 resolved this session) — Phase 4 is unblocked whenever Phase 3
produces something to validate. The Colab install check (P0-1) is the only
remaining open Phase 0 item and blocks nothing downstream.

---

## §2 — Current repository state

```text
Branch:              phase-3-5-implementation
HEAD:                (see `git log -1` — this file's own commit follows)
Tree:                clean after this file and its commit land
Remote:               origin/phase-3-5-implementation — 5 commits ahead as
                       of this session's work (4 fix/exec commits already
                       pushed mid-session at 71cb79e; the correction.py fix,
                       the notebook execution commit, and this handoff are
                       the remainder — push before ending the session)

Test suite:           545 passed, 0 failed, 0 skipped (pytest -q)
                       — 535 at session start, +10 from this session's three
                       defect fixes (2 acquisition, 1 correction) and their
                       tests

Black:                clean — 28 files unchanged
Disk:                 756 GiB free, 134 GiB used on the data volume
data/raw/:            1 file — `_cds_auth_check.nc`, the known-harmless ERA5
                       auth-probe artifact, unchanged all session
data/external/:       china_pmi.csv present and verified (B4 resolved)
```

**Commits this session** (chronological, oldest first):

1. `ef46364` fix(acquisition): retry catalogue-query transport failures
2. `03f5926` fix(acquisition): retry a transient token-refresh failure
3. `71cb79e` fix(acquisition): add token-refresh support to the catalogue query
4. `3888cf0` fix(correction): chunk ERA5 wind requests by calendar year
5. `dbdc867` docs(notebooks): record real end-to-end execution of 01 and 02
6. *(this file's commit)*

---

## §3 — Definition of Done, per phase

### Phase 0 — Setup

Unchanged from the prior handoff except where noted. Colab install check
(P0-1) is still `OPEN` — never attempted in any session on this project,
blocks nothing downstream.

### Phase 1 — Data Acquisition — **CLOSED, every item `VERIFIED`**

| Item | Status | Evidence |
|---|---|---|
| `no2_daily.parquet` exists, documented schema | `VERIFIED` | 11,196 rows, exact columns `date, roi_id, no2_mean, no2_pixel_count, qa_pass_rate, gap`, correct dtypes — confirmed by reading the parquet this session |
| `(date, roi_id)` uniqueness, weighted merge | `VERIFIED` | 0 duplicates across 11,196 rows; `no2_mean` reconstructed as pixel-weighted sum/count |
| Coverage 2019-01-01 to present, all 4 ROIs | `VERIFIED` | 2019-01-01 → 2026-08-30, exactly 2,799 rows/ROI. Latest date trails "today" (2026-09-08) by 9 days — normal CDSE catalogue/publication latency |
| QA filter applied, logged | `VERIFIED` | `qa_pass_rate` real and populated, 0–1 range across 10,332 non-gap rows |
| Gaps flagged, no silent NaN | `VERIFIED` | 861 gap rows (7.7% overall: BTH 3.7%, SX 2.5%, YRD 11.4%, PRD 13.1%); 741 of those linearly interpolated (`max_gap_interpolation_days=3`, **firing on real data for the first time this session — N9 resolved**); 120 stayed correctly NaN (gap too long to interpolate) |
| Manifest exists, resume keys on it | `VERIFIED` | 4,541 rows, stress-tested across **27 real crash/resume cycles this session**, zero data loss, zero scene lost permanently |
| Batched partials ≈ unbatched | `VERIFIED` | Fixture-level (existing) + a full 4,541-scene production run with zero uniqueness violations — the strongest evidence this claim has ever had |
| Resume skips already-acquired | `VERIFIED live` | The real notebook run found 4,540 already acquired, fetched only the 1 newly-published scene |
| Atomic parquet write | `VERIFIED` | Survived ~27 real crashes, zero corruption observed |
| `01_data_acquisition.ipynb` runs top-to-bottom | `VERIFIED live` | Executed for real via `nbclient` (no `nbconvert`/`papermill` installed) — all 7 code cells, `execution_count` 1–7, zero errors |

### Phase 2 — Signal Engineering ← GATE — **8 of 9 `VERIFIED`, one `PARTIAL`**

Run for real, at full scale, for the first time this session.

| Item | Status | Evidence |
|---|---|---|
| `anomaly_daily.parquet` schema (incl. `wind_speed_ms`) | `VERIFIED` | Exact match; **B3 (stale pre-ADR-29 schema) resolved** — the file on disk now carries `wind_speed_ms` |
| `ciai_daily.parquet` schema | `VERIFIED` | Exact match: `date, ciai_score, roi_count, low_coverage`, 2,799 rows |
| `(date, roi_id)` uniqueness on `anomaly_daily` | `VERIFIED` | 0 duplicates, 11,196 rows |
| Wind correction reduces variance ≥75% of ROIs | `VERIFIED` | **4/4 (100%)** — BTH −8.47%, PRD −8.26%, SX −10.11%, YRD −6.13% variance reduction, computed directly from `anomaly_score` vs `wind_corrected_anomaly` |
| `low_coverage`/`gap` fractions reported separately | `VERIFIED` | `gap_fraction=0.268%`, `low_coverage_fraction=50.05%` — the split itself is a finding: coverage is bottlenecked almost entirely by QA pass rate (1,395 below-threshold dates), not missing acquisitions (6 all-unobserved dates) |
| Both writes atomic | `VERIFIED` | Unchanged mechanism (ADR-11) |
| **COVID drop visible** | `VERIFIED`, with a real nuance | Not the deepest LNY-window dip — several other years dip harder *during* LNY itself. The distinguishing signature is **2020 is the only year that fails to recover afterward**: post-LNY (day 9–45) mean is −0.090 for 2020 vs. +0.012 to +0.511 for every other assessable year (2021–2026). That sustained-suppression pattern, not raw depth, is what's dramatic and visible. **This belongs in MODEL_CARD.md's known-limitations section, worded precisely** — "COVID visible via failure to recover, not via a deeper LNY dip" — not as "a dramatic LNY-window drop." |
| **LNY drop visible in every year** | `PARTIAL` — not met in 2/7 assessable years | Using the pipeline's own `holiday_flag`, restricted to Jan–Mar to isolate LNY from Golden Week/May Day: clear negative effect in 2020 (−0.233), 2022 (−0.363), 2023 (−0.694), 2024 (−0.424), 2026 (−0.455). **No dip in 2021 (diff ≈ −0.001) or 2025 (diff = +0.076).** 2019 has insufficient data to assess (no prior-year baseline exists for the acquisition's first year). This is a genuine finding from real data — no threshold was touched to reach it, and none should be touched to make it disappear. |
| `02_signal_engineering.ipynb` runs top-to-bottom | `VERIFIED live` | Executed for real via `nbclient`. **Failed once** on the ERA5 cost-limit defect (see §5), fixed, **succeeded on retry** — all 10 code cells, zero errors |

**This is a gate, and the LNY item did not cleanly pass.** Per the operating
prompt's own instruction, that is reported as a finding, not silently
absorbed into an overall "PASS." It did not block moving to the coverage
assessment (§6), because §6 does not depend on the LNY finding — but it must
surface in MODEL_CARD.md when Phase 3 eventually writes one, and it is not
this session's place to judge whether it is disqualifying.

### Phase 3 — ML Forecasting — **coverage assessed, nothing trained**

The coverage assessment (operating prompt §6) ran this session, ahead of any
training, exactly as instructed:

```text
1. Qualification rate q:
   - Full period (2019–2026): q = 0.4995 (1,398 of 2,799 dates)
   - By year: 2019=0.0055 (cold start — no prior-year baseline exists yet),
     2020=0.5328, 2021=0.5836, 2022=0.6356, 2023=0.5808, 2024=0.5683,
     2025=0.5890, 2026=0.5000 (partial year)
   - Test period specifically (2023-01-01 onward): q = 0.5650

2. build_features row count (shipped config): 791 rows,
   span 2020-01-29 -> 2026-08-16 (2019 drops out entirely -- consistent
   with its near-zero qualification rate)

3. Realized train/test split at test_start_date (2023-01-01):
   - t+7:  train=360, test=424 raw rows -> 423 scored rows
     (count_scored_rows against a persistence-baseline prediction,
     dropping zero-change rows)
   - t+14: train=360, test=417 raw rows -> 416 scored rows

4. minimum_testable_n(0.58, 0.01) = 231 -- confirmed by direct function
   call this session, not inherited

5. Comparison: 423 >= 231 and 416 >= 231, both with ~1.8x headroom.
   ADR-35 outcome 1/2 is live. Outcome 3 (insufficient power) does NOT
   apply. The Phase 3 gate is statistically reachable.
```

**Why this doesn't contradict the prior session's Monte Carlo projection**
(which put the crossover at "q ≈ 0.65–0.68"): that projection was about the
qualification *rate* alone crossing a threshold. What actually determines
test-set size is rate × window length, and the test window (2023–present,
~1,338 calendar dates) is long enough that even q=0.565 — still below both
the ~0.65–0.68 estimate and the pilot's naive 0.70 projection — produces far
more than 231 qualifying rows. **This is a correction to the prior framing**,
recorded here because the direct computation disagreed with the projection
and the project's own convention is to report that disagreement rather than
letting a repeated number stand uncorrected.

**Nothing beyond this was done.** No model trained, no `xgb_t7.pkl` /
`xgb_t14.pkl`, no SHAP, no directional-accuracy measurement, no
`MODEL_CARD.md`. `outputs/` does not exist. This is a deliberate hard stop
per the operating prompt's §7, not an oversight.

### Phase 4 — Validation

**`data/external/china_pmi.csv` now exists and is verified — B4 resolved
this session.** Loaded cleanly through the real `validation.load_pmi`
function: 91 months, 2019-01 → 2026-07, columns `date, pmi_nbs, pmi_caixin`,
no gaps, no duplicate months, all values in the plausible [20, 80] range.
Feb 2020 reads NBS=35.7 / Caixin=40.3 — both match the real historical
prints, a strong authenticity signal. One thing to disclose in
MODEL_CARD.md when Phase 4 eventually runs, not a blocker now: the
`pmi_caixin` column likely splices the original Caixin series with its 2025
RatingDog successor at the handover point (per the working file the user
originally supplied, since superseded).

Everything else in Phase 4 is unchanged from the prior handoff: code
`IMPLEMENTED`, nothing run, correctly blocked on Phase 3 producing a result
to validate against.

### Phase 5 — Dashboard

Unchanged. Code `IMPLEMENTED`, blocked on Phases 3–4.

---

## §4 — Verification tiers

```text
NEWLY LIVE-VERIFIED THIS SESSION, AT FULL SCALE (nothing below has ever
been exercised at this scale before):
  - The full 4,541-scene, 23+-batch acquisition, start to finish, including
    27 real crashes and resumes -- the "23-batch, 4,500+-scene shape" the
    prior handoff explicitly named as EXPLICITLY UNTESTED is now the most
    heavily-tested path in the project
  - max_gap_interpolation_days firing on real data for the first time (741
    rows interpolated) -- previously unit-tested only
  - The full Phase 2 pipeline (baseline, anomaly, wind correction, CIAI
    composite, coverage summary) on complete, non-pilot data
  - ERA5 fetch at full 7.7-year scale, across all 4 ROIs (found and fixed
    the cost-limit defect in the process)
  - Both notebooks running top-to-bottom for real, not mirrored by a script

STILL UNTESTED, NAMED NOT IMPLIED:
  - A real OS-level crash (kill -9, power loss) mid-write -- all crash
    tests to date, including this session's 27 real ones, are the process
    exiting on an unhandled exception, not a torn write from a killed
    process
  - Two consecutive crashes within the SAME batch attempt (this session's
    crashes were always resolved -- credentials/network re-verified,
    resumed -- before the next one occurred; none overlapped)
  - Colab as a runtime, at all, in any session (P0-1)
  - Everything in Phase 3 onward: no model has ever been trained on this
    codebase's real data
```

---

## §5 — Blocker and finding ledger

### Resolved this session

- **~~B1~~ — Acquisition authorization.** Resolved. Ran to completion:
  4,541/4,541 scenes, zero deferred at the end (some individual scenes were
  deferred mid-run and successfully retried on later resumes — see the
  defect entries below for why some of those retries initially failed).
- **~~B3~~ — `anomaly_daily.parquet` stale schema.** Resolved. The file on
  disk now carries `wind_speed_ms`, confirmed this session.
- **~~B4~~ — `china_pmi.csv` absent.** Resolved. User supplied it mid-session;
  verified against the real `load_pmi` function, not just eyeballed.
- **~~N9~~ — `max_gap_interpolation_days` never fired on real data.**
  Resolved. 741 rows interpolated on the real full-scale collapse.

### New defects found and fixed this session

All three found by running the pipeline at a scale nothing had exercised
before, all fixed per the operating prompt's standing prohibition ("fix a
defect this run exposes... with a test, a commit of its own, and a
prominent note"), all tested and committed separately.

- **D1 — `_fetch_catalogue_page` had no retry on transport failures.**
  A single `BrokenPipeError`/`ChunkedEncodingError` mid-crawl killed the
  entire ~14k-entry, 4-ROI catalogue query — and query_scenes runs before
  every single batch-loop invocation, so this was hit on *every* resume
  whenever the network blipped during the ~15–20 minute crawl. Observed
  live twice within the first hour of this session. Fixed `ef46364`:
  bounded exponential-backoff retry (`_MAX_QUERY_ATTEMPTS=5`), mirroring
  `download_scene`'s existing pattern. 3 new tests.
- **D2 — `get_cdse_token`'s "transient, retryable" errors were never
  retried.** `auth.get_cdse_token` labels some of its own failures
  transient, but nothing in `_download_with_reauth`'s reauthentication loop
  actually retried a *refresh* failure — one network blip fetching a fresh
  token spent one of only 3 consecutive-failure allowances on a fetch that
  never reached CDSE, rather than on a genuine rejection. Observed live
  during an overnight outage: scene 50/200 of batch 2 was lost this way.
  Fixed `03f5926`: `_refresh_token`, a bounded retry
  (`_MAX_TOKEN_REFRESH_ATTEMPTS=3`) around the token-provider call itself,
  separate from the reauthentication allowance it feeds. 2 new tests.
- **D3 — `query_scenes` had no re-authentication support at all**, unlike
  `bulk_download`. A full 4-ROI crawl (~14k entries) can run 15–20+ minutes
  — long enough to outlast a single CDSE token's ~10-minute lifetime — and
  when it did, the whole run crashed with no recovery path, exactly as
  D1/D2 predicted it eventually would even after those fixes. Fixed
  `71cb79e`: `query_scenes` now accepts an optional `token_provider`,
  reusing `_refresh_token` (D2) and the same bounded-reauthentication
  contract `bulk_download` already had. Both `scripts/run_acquisition.py`
  and `notebooks/01_data_acquisition.ipynb` updated to pass it. 3 new
  tests.
- **D4 — `fetch_era5_wind` issued one CDS request for the entire date
  range.** Every prior use of this function — unit tests, and any prior
  live use — covered short ranges or, at most, the ~3-year pilot window,
  which happened to fit under CDS's per-request cost limit. Notebook 02's
  first real run at full scale (~7.7 years) failed immediately: *"403 ...
  cost limits exceeded, Your request is too large."* Verified live before
  fixing that a single calendar year (365 days) succeeds cleanly in ~3
  minutes. Fixed `3888cf0`: `fetch_era5_wind` now splits the range into
  calendar-year chunks via `_year_chunks` and concatenates. 4 new tests.

**Pattern worth naming explicitly**: D1–D3 are all the same underlying
lesson — every retry/reauthentication mechanism in this codebase was
designed and unit-tested against short ranges or small batches, and each
gap only became visible once the pipeline actually ran at the scale it was
built for. D4 is the same lesson applied to a completely different API
(CDS/ERA5 instead of CDSE). **If Phase 3 or later phases introduce another
external API call that has only ever been exercised at small scale, expect
the same class of gap and look for it deliberately rather than assuming
unit tests already covered it.**

### The network reliability pattern, observed not fixed

Across the ~17 days of wall-clock acquisition time, **the run crashed 27
times**, every single one traced to genuine network instability (verified
each time by an independent credential + connectivity check before
resuming) rather than a code defect once D1–D3 landed. Signatures:
`BrokenPipeError`, `IncompleteRead`, DNS `NameResolutionError`, and
occasional CDSE `403`s under sustained load. Durations ranged from minutes
to one stretch of ~4.5 hours. This happened at every time of day, not on a
schedule — the earlier hypothesis that it was overnight-specific did not
hold up. **This is very likely local network infrastructure (Wi-Fi, router,
or ISP), not CDSE.** No code fix addresses it beyond what D1–D3 already
give: bounded, logged retries that eventually recover with zero data loss.
Every recovery reused already-downloaded files via the file-presence skip
and never re-fetched anything unnecessarily.

### Open, non-blocking

- **P0-1 — Colab install check.** Unchanged, `OPEN`, blocks nothing
  downstream.
- **The LNY-drop Phase 2 finding** (§3) — not a blocker to anything, but
  must reach MODEL_CARD.md when Phase 3 writes one.
- **The `pmi_caixin` Caixin/RatingDog splice** (§3, Phase 4) — same:
  disclose when Phase 4 runs, not a blocker now.
- **`main`/`origin/main` reconciliation** — unchanged from prior handoff,
  still the user's call, still not discussed this session.

---

## §6 — ADR ledger

Unchanged: 40 ADRs, ADR-01 through ADR-40, confirmed present this session
by the same grep the prior handoff used. No new ADR was written this
session — the four defects (§5) were fixed and documented in their commit
messages per the standing prohibition's "a prominent note" requirement,
which this project's convention treats as sufficient for a scoped bug fix
rather than a design decision requiring its own ADR. If a future session
judges any of D1–D4 to actually reflect a design decision worth an ADR
(e.g., "external API calls must chunk by a documented unit"), that is a
reasonable thing to propose, not something this session decided unilaterally.

---

## §7 — Data inventory

Every figure read from disk this session, at its final state.

```text
data/raw/                 1 file: _cds_auth_check.nc (harmless, unchanged
                           all session, sweep correctly ignores it)

data/processed/
  acquired_scenes.parquet  4,541 rows. Manifest, 368 KB.
  no2_partials.parquet     15,172 rows. Intermediate, additive.
  no2_daily.parquet        11,196 rows. date, roi_id, no2_mean,
                            no2_pixel_count, qa_pass_rate, gap.
                            Span: 2019-01-01 -> 2026-08-30.
  anomaly_daily.parquet    11,196 rows. date, roi_id, anomaly_score,
                            wind_corrected_anomaly, wind_speed_ms,
                            holiday_flag, qa_pass_rate,
                            low_confidence_baseline. Same span.
  ciai_daily.parquet       2,799 rows. date, ciai_score, roi_count,
                            low_coverage. One row per calendar date.

data/external/
  china_pmi.csv            91 months, 2019-01 -> 2026-07. date, pmi_nbs,
                            pmi_caixin. User-supplied, verified this
                            session (B4 resolved).

outputs/                   Still does not exist. No model, no figure, no
                            MODEL_CARD has ever been produced.
```

---

## §8 — What actually happened this session (for the next instance)

This session ran the operating prompt's §3 through §8 in full, across many
crash/resume cycles. If a future session needs to understand *how* the
acquisition was actually driven (not through the notebook directly, but
through a standalone script mirroring it), read
[`scripts/run_acquisition.py`](../scripts/run_acquisition.py) — it exists
because a 45–63 hour Jupyter-in-the-loop execution isn't practical to
babysit across dozens of crashes, so this session ran the same
`src/acquisition.py` functions from a plain script instead, and only
executed the real notebook once at the very end (§3 above) once the
manifest was already complete, to close out that specific DoD item with
real evidence rather than an argument that the mirroring was equivalent.

**The crash-recovery loop that ran 27 times, in full:**

```text
1. Notification: run_batch_loop crashed (TokenExpiredError, RuntimeError,
   or a CellTimeoutError from nbclient during notebook 02's ERA5 cell —
   different failure shapes at different points, same underlying cause
   every time: network instability outside this codebase's control).
2. Check the log tail to see exactly where and how.
3. Independently verify: fresh get_cdse_token() call succeeds, and a
   direct curl to the CDSE catalogue returns fast. Never skip this step --
   it is what distinguishes "safe to resume" from "something is actually
   broken and resuming blindly wastes more hours."
4. If verified healthy: relaunch scripts/run_acquisition.py via nohup,
   re-attach caffeinate -i -w <new PID> (the old one exits on its own when
   its watched PID dies -- confirmed every time, never needed manual
   cleanup), re-arm the log-tailing Monitor on the new log file.
5. If NOT verified healthy (never actually happened this session, but was
   the standing bar): stop, do not resume, report clearly rather than
   guess at a fix.
```

**`caffeinate -i -w <pid>`** was attached to every acquisition process
launch, tied to that process's lifetime specifically (not `-s`, which only
holds off sleep on AC power and does nothing on battery — the user's own
`caffeinate -s` attempt mid-session did nothing useful for exactly this
reason, though it was moot since `-i -w` was already covering it).

**Notebook execution used `nbclient` directly, not `nbconvert`.**
`nbconvert` and `papermill` are not installed and were not added as
dependencies — `nbclient` (the execution engine `nbconvert` itself wraps)
and `nbformat` were already present via the `ipykernel`/`jupyter` stack,
so no new dependency was introduced to close out the "runs top-to-bottom"
DoD items. **The first attempt at notebook 02 used a 3600-second per-cell
timeout and was killed by it** — the ERA5 cell can run for over an hour
once split into ~32 sequential yearly sub-requests across 4 ROIs, each
queued server-side. Re-ran with `timeout=None`. If a future session
executes a notebook this way, budget for cells that call external APIs in
a loop to need no fixed timeout, not a longer one.

---

## §9 — The critical path forward

1. **Phase 3, if and when the user wants it, under a separate brief.** The
   coverage assessment (§3 above, this session) says it's statistically
   reachable — that is not the same as saying a model will pass. Read
   `docs/machine_learning.md` and the actual `03_ml_forecasting.ipynb`
   before starting; this handoff does not repeat that phase's design.
2. **Phase 4** can run any time after Phase 3 produces a result — `china_pmi.csv`
   is ready and verified. Remember the Caixin/RatingDog disclosure (§5).
3. **`MODEL_CARD.md`** — only once Phase 3 has real numbers, and must carry
   both the COVID-recovery-signature wording and the LNY partial-finding
   from §3, worded precisely rather than glossed as a clean pass.
4. **Phase 5** assembles from Phases 3–4's real outputs.
5. **Merge/tag** — still the user's call, still undiscussed this session.

**Independent of all of the above:** the Colab install check (P0-1),
whenever someone wants to close it out. Blocks nothing.

---

## §10 — Corrections to the record

1. **The prior handoff's "23-batch, 4,500+-scene shape... EXPLICITLY
   UNTESTED" is now the single most-tested path in the codebase** — 4,541
   scenes, 27 real crashes, zero data loss. That finding is retired, not
   carried forward.
2. **The prior session's "q ≈ 0.65–0.68 crossover" projection does not
   match the realized numbers**, and not because the projection was
   careless — it conflated qualification *rate* with test-set *size*
   without fully accounting for how long the actual test window is. §3
   (Phase 3 section) records the corrected reasoning. Full-period q
   (0.4995) is also well below the ~0.70 pilot-era projection, consistent
   with the prior handoff's own caveat that the projection assumed
   ROI-independent cloud cover, which spatially correlated cloud cover
   violates.
3. **A number worth flagging for whoever writes MODEL_CARD.md**: this
   session's LNY finding (visible in 5/7, not 2021 or 2025) is new
   information nothing in this codebase's documentation predicted. It is
   not evidence of a bug — the mechanism (same-ISO-week baselining) is
   sound and independently verified via `holiday_flag` — but it is a real
   empirical property of the realized data that a model card claiming
   "LNY drop visible every year" would now be asserting something this
   session's direct measurement contradicts.

---

## §11 — Instructions to the next instance

**Read in this order:** this file in full, then `docs/CLAUDE.md` and
`docs/workflow.md`, then `docs/architecture_decisions.md` only for a
specific ADR a task references.

**Do not re-litigate, without new repository evidence:**

- Anything in §3's Phase 1 table — every item is `VERIFIED` on complete
  real data now, not a projection.
- The ADR-35 outcome-1/2 determination (§3, Phase 3) — computed directly
  this session from real `no2_daily`/`anomaly_daily`/`ciai_daily`, not
  inherited. If Phase 3 is run and the realized numbers differ
  meaningfully (e.g., if the acquisition or Phase 2 artifacts are
  regenerated), re-derive rather than assume this session's figures still
  hold — but do not assume they're stale just because time has passed
  either; re-check before deciding.
- D1–D4 (§5) and their fixes — each was verified live against the real
  failure before being fixed, not guessed at.

**Do not silently resolve the LNY partial-finding or the COVID-recovery
nuance** (§3) by rewording them into a clean pass when writing
MODEL_CARD.md later. They are real findings from real data.

**Before starting Phase 3**, read this file's §3 Phase 3 section in full —
it already contains the coverage assessment Phase 3's own brief will ask
for. Do not re-run it from scratch without first checking whether the
underlying data changed.

**Verify, do not inherit, every number you plan to act on** — this file
contains two corrections already (§10) that disagreed with a prior
session's numbers on direct re-derivation. The pattern is not exotic; it is
what happens whenever a number is checked instead of copied.
