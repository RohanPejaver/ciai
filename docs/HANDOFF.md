# HANDOFF — Session State Checkpoint

> **Ephemeral.** This is a state checkpoint for the next session, not permanent
> project structure. It is an *index into* the authoritative docs, never a
> competing source of truth. If it contradicts `docs/architecture_decisions.md`,
> the ADR wins — and the contradiction is a bug in this file.
>
> **Written:** 2026-08-21 (rehearsal v2 session; supersedes the orchestration
> extraction + ADR-35 ratification checkpoint written earlier the same day).
> **Branch:** `phase-3-5-implementation`, pushed through `f447fb5`; this
> session's commit `335ca93` is local only as of this writing — see § 6.
> **Suite at write time:** 535 passed, Black clean, 0 real mypy errors
> (unchanged — this session is a live script, not a unit-test change).

---

## 0. The one-paragraph version

> ### ✅ Finding #8 is closed. The last-batch fix is now proven against real bytes.
>
> **The rehearsal now calls `acquisition.run_batch_loop` directly.** v1 tested
> a hand-rolled replica of the batch sequence — which had already drifted from
> the real function once (v1's own `select_downloaded` stand-in, found stale
> 2026-08-21). v2 deletes that replica entirely. There is no second copy of the
> sequencing anywhere in this repository now.
>
> **The last-batch orphan-sweep fix (§ 4I, previous checkpoint) has been run
> against a real crashed batch, for the first time.** Three real scenes, one
> live download that is itself the crash injection: `delete_batch_files`
> raised on the *second* of two batches, after its manifest write, leaving a
> real 469.7 MB file orphaned on disk. Resume swept it, byte-exact, and named
> it in the audit log.
>
> **The mutation check is the result that actually matters:** with the fix's
> pre-loop sweep neutered (no source edit — monkeypatched to a no-op, which is
> exactly equivalent to the fix not existing for this specific resume, since
> nothing is pending and the in-loop call site never executes), the same
> orphaned file **survived** resume. Reverting the fix reproduces the bug
> against real data. **30/30 checks passed.**
>
> **B1 is still open.** Every technical objection to the run has now been
> answered against real data, not just fixtures. What remains is a decision
> and the operational items in § 4H — plus one methodological one, new this
> session: **do not train before knowing which ADR-35 outcome is live.**
> `minimum_testable_n(0.58, 0.01) = 231`, and the qualification rate that
> decides whether Phase 3 is even testable is knowable from `ciai_daily.parquet`
> the moment notebook 02 finishes — before notebook 03 ever runs.

> ### ⛔ A multi-agent audit found a silent data-loss path. It is fixed.
>
> `record_acquired(batch)` recorded the **whole batch**, but `bulk_download`
> returns only successes. A scene whose download failed was written to the
> manifest, contributed no partials, and `unacquired()` never returned it
> again — **a permanent hole in the series with no trace.** Over 4,513 scenes
> and 23 batches this was not hypothetical. Fixed in `df57e1a` and pinned by
> mutation-checked tests. **The previous checkpoint's claim that the loop
> "cannot lose an observation" was false when written.**
>
> Two further defects from the same audit, also fixed: the deletion path had
> no containment check (a manifest name of `../victim.nc` deleted outside the
> working directory), and the sweep's audit log named the manifest spelling
> rather than the file it actually unlinked.
>
> ### The code is ready. What remains is a decision.
>
> N10 is closed (ADR-39): **at the start of each batch, delete any `.nc` whose
> scene the manifest already records.** Every technical blocker in front of the
> acquisition is now resolved, rehearsed, or measured. The readiness numbers are
> in § 4G — peak working set **216 GiB against 785 GiB free (3.6× headroom)**,
> **23 batches**, **2.0 h per batch**, **45–63 h total**, clean start confirmed,
> credentials live.
>
> **B1 is still open and still yours.** This session produced measurements, not
> a recommendation.
>
> ### ✅ ADR-35 is ratified. The batch loop's sequencing is now pinned by tests.
>
> Two things this session closes, both outstanding since prior checkpoints:
>
> **ADR-35 — ACCEPTED 2026-08-21**, with a third outcome added at
> ratification. Two outcomes (pass / tested-and-fails) were not enough:
> Phase 3's gate is unreachable below **n = 231** scored rows
> (`model.minimum_testable_n(0.58, 0.01)`, computed and independently
> re-verified, not eyeballed), and the projected ~313-row test set clears that
> with real but not comfortable margin. Outcome 3 — **insufficient power** —
> is now written down: below 231, `test_start_date` is not moved,
> `roi_qa_pass_rate_threshold` is not lowered, the lag set is not shortened.
> `03_ml_forecasting.ipynb` reports the comparison itself.
>
> **The batch loop moved from a 42-line notebook cell into
> `acquisition.run_batch_loop` (ADR-40)**, because the repository's own rules
> already required it (`docs/repository_structure.md`'s ~20-line threshold)
> and because the untestability was not hypothetical: both real defects this
> project has shipped (`8bb4cf2`'s double-count, `df57e1a`'s lost observation)
> were *sequencing* bugs invisible to a suite that unit-tested every function
> involved. The sequence is now asserted by call-order and crash-injection
> tests rather than trusted by convention.
>
> **A multi-agent adversarial review of the extraction found a third defect of
> the same shape, still live.** A crash between the manifest write and the
> deletion of the **final** batch left `pending == []` on resume, so the loop
> body — where the orphan sweep lived — never executed again. Up to one batch
> (~117 GiB) would have been orphaned **permanently**, with nothing in the
> system ever reaching it. Fixed: the sweep now also runs once, unconditionally,
> before the loop even checks whether anything is pending. Full account,
> including four smaller findings, in § 4I.
>
> **This session ran no downloads, per the standing prohibition.** The fix is
> mutation-tested and unit-tested; it has not been exercised against a real
> crashed batch. See § 4I's verification-tier table before treating the loop
> as proven at scale — it is proven correct, not proven at scale.
>
> ### B7: rehearsed against the live API — and it found a real defect
>
> **Status: rehearsed, defect found, fixed, re-rehearsed clean. 21/21 checks
> pass.** `scripts/rehearse_batch_loop.py` downloaded five real scenes into a
> scratch directory and proved the three things fixtures cannot (§ 4F).
>
> **The defect was a silent data corruption.** A crash between the partial
> write and the manifest write caused the resumed run to count that batch's
> observations **twice** — doubling `no2_pixel_count` and skewing `qa_pass_rate`
> and `no2_mean`. ADR-36 had claimed that window cost "nothing"; it was wrong,
> and only real scenes exposed it. Fixed in `8bb4cf2`: partials carry
> `scene_name` and appending de-duplicates on it. Reproduced at fixture level by
> a regression test that fails against the pre-fix code.
>
> **One finding left open, deliberately:** files orphaned by a crash are never
> swept (§ 4F). Over ~23 batches that would eat the headroom ADR-36 exists to
> preserve. It is a decision for the user, not a fix to make inline.
>
> ### A defect that would have survived the acquisition is fixed
>
> `build_features` returned **0 rows** at the projected ~70% qualification rate
> — not because of thin data, but because `.rolling(28)` defaults to requiring
> 28 *consecutive* non-NaN scores. More data would not have fixed it. Now
> **237 rows** on the same synthetic series, and ~630 projected over the full
> window (§ 4E). Two smaller latent bugs went with it.
>
> The § 4B coverage findings stand unchanged: only **50% of observed ROI-days
> clear `roi_qa_pass_rate_threshold = 0.6`**, and the acquisition remains
> necessary but not obviously sufficient (§ 4C).

Every `src/` module the project calls for now exists and is unit-tested:
`model.py`, `validation.py`, and `viz.py` landed this session, along with six
ADRs (ADR-29…ADR-34) resolving contradictions that made the published specs
non-implementable as written. **No phase gate past Phase 0 is met, and none
could be**, because the gates are *measurements* and the only data on disk is
staged pilot data. Concretely: `build_features` returns **0 rows** on the
current `ciai_daily.parquet`, so Phase 3 cannot be scored at all. That is the
correct behaviour, not a defect. The machinery is built; the measurement is
blocked on the acquisition, which remains the user's decision (§ 4 B1). The
storage obstacle that previously sat in front of B1 is now resolved in design
(§ 4D).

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

### Session 2026-08-21 (this checkpoint, later) — rehearsal v2

Three real scenes downloaded, into `data/rehearsal/`, deleted at the end.
`data/raw/` byte-identical at 88 entries / 51,305,500 KB throughout.
`data/processed/` untouched, same mtimes. Config and dependencies unchanged.
No notebook executed.

| Commit | Contents |
|---|---|
| `335ca93` | `test(acquisition)` — `scripts/rehearse_batch_loop.py` rewritten to call `run_batch_loop` directly; v1's hand-rolled loop deleted. |

**30/30 checks pass.** Full account, including exactly why the mutation-check
technique is valid for this specific scenario and not in general: § 4J.

**No `src/` change this session** — the last-batch sweep fix from earlier
today (`7d10bf0`) needed proving against real data, not correcting. The
rehearsal confirms it: reverting it (monkeypatched, not source-edited) leaves
a real 469.7 MB file orphaned; with it active, the file is swept, byte-exact,
and named in the audit log.

### Session 2026-08-21 (earlier) — orchestration extraction, ADR-35 ratification, audit

No scenes downloaded (prohibited this session — the five-scene rehearsal
budget was spent last session). `data/raw/` byte-identical at 88 entries /
51,305,500 KB. `data/processed/` untouched. Config and dependencies
unchanged. Notebooks 01/03/04/05 remain unexecuted; notebook 00 keeps its
prior six cells' execution evidence and had one cell's stale output cleared
(§ 4I finding #9).

| Commit | Contents |
|---|---|
| `7d10bf0` | `feat(acquisition)` — `run_batch_loop` extraction (ADR-40), sequencing/crash tests, supporting docs, plus findings #1 (last-batch sweep gap) and #5 (eager validation) from the adversarial pass. |
| `12794bd` | `fix(acquisition)` — findings #2 (notebook 03 UNDERPOWERED mislabeling) and #3 (rehearsal script divergence, partial). |
| `fe5ad97` | `docs(model)` — ADR-35 ratified with a third outcome; `minimum_testable_n`; findings #4, #6, #7. |
| `aa49fd8` | `fix(notebooks)` — auth probe to tempdir; finding #9. |

**Full account of what was found, fixed, and left open: § 4I.** That section
also corrects two prose inaccuracies in this session's own commit messages
about which commit contains which file — found while checking my own work,
not by any external reviewer, and left uncorrected in the commit history
itself per the standing no-amend rule.

**Suite 496 → 535** (34 sequencing/crash tests, 8 for the audit fixes, 7 for
`minimum_testable_n`, plus smaller additions). `minimum_testable_n(0.58, 0.01)
== 231`, independently re-verified by me after the implementing agent reported
it, not accepted on the agent's word.

**Six agents this session**: two implementers running in parallel on disjoint
files (extraction+tests+docs; `minimum_testable_n`+notebook 03+auth probe),
one adversarial Verification Agent briefed to falsify the extraction, one
follow-up implementer for what it found. I wrote both ADR-35's ratification
text and ADR-40 myself, in parallel with the agents, to keep
`architecture_decisions.md` free of concurrent-write conflicts.

### Session 2026-08-20 (earlier) — multi-agent audit

No scenes downloaded. `data/raw/` byte-identical at 88 entries / 51,305,500 KB.
`data/processed/` untouched. Notebooks unexecuted.

Six agents: three independent investigators (repository / tests / architecture),
one implementer, one adversarial verifier, one implementer for what the verifier
found. The investigators were deliberately not shown each other's conclusions.

| Commit | Contents |
|---|---|
| `df57e1a` | `fix(acquisition)` — data-loss path, path containment, audit log, stale rehearsal script, conftest guard; +8 tests. |
| `ee3d792` | `docs` — four falsified claims corrected. |

**What the audit caught that four prior single-agent sessions did not:**
1. `record_acquired(batch)` losing failed downloads — the highest-severity
   defect found in this project so far.
2. The ADR-39 fix was **unpinned**: reverting it broke zero tests, because the
   logic lived in a notebook and no test executes notebooks. The repair moved
   it into `src/`.
3. `scripts/rehearse_batch_loop.py` had gone stale and asserted the opposite of
   shipped behaviour.
4. Pre-existing path traversal in the deletion path.
5. `data/raw/` is 87 S5P scenes plus an auth artifact, not 88 pilot scenes.

**Convergent evidence:** the recon agent and the test agent independently found
the sweep had no caller in `src/`, from different starting points. The
architecture agent independently found the data-loss path. Where the recon
agent and the architecture agent disagreed about whether the *sweep* endangers
the pilot scenes, the architecture agent was right — the sweep's boundary is
sound; `delete_batch_files` consumes them, correctly.

### Session 2026-08-20 (earlier) — orphan sweep and readiness audit

No scenes downloaded. `data/raw/` byte-identical at 88 entries / 51,305,500 KB
(**87 S5P scenes plus `_cds_auth_check.nc`** — see the correction below);
`data/processed/` never written to. One catalogue enumeration (metadata only,
~4,600 records) to size the peak batch exactly, and one token check.

| Commit | Contents |
|---|---|
| `ec94e2b` | `feat(acquisition)` — ADR-39's orphan sweep, eight tests, docs, notebook `01` step 0. |
| *(this)* | `docs` — § 4G readiness audit, § 4H operational checklist, N10 resolved. |

**Suite 480 → 488.** The survival test was written first and deliberately kept
first in its section: it is what bounds the risk of a delete loop running
unattended for 46 hours.

**Task 2 produced no code.** The readiness audit is measurement, and its output
is § 4G.

### Session 2026-08-19 (earlier) — live batch-loop rehearsal

Five real scenes downloaded into `data/rehearsal/` under a narrow, explicit
authorization, and deleted. **`data/raw/` byte-identical at 88 entries /
51,305,500 KB; `data/processed/` never written to; free space back to baseline
within host drift.** B1 was not exercised.

| Commit | Contents |
|---|---|
| `8bb4cf2` | `fix(raster)` — the double-count defect the rehearsal exposed; partials gain `scene_name`, appending is idempotent; ADR-36's crash-cost table corrected. |
| `a521ab8` | `test(acquisition)` — `scripts/rehearse_batch_loop.py`. |
| *(this)* | `docs` — § 4F and the B7/N10 updates. |

**Suite 477 → 480** (three fixture-level tests for the defect and the new
partials identity). The rehearsal itself is not a pytest test and never runs in
CI: it needs live credentials and 2.5 GB of transfer.

**What the rehearsal changed about the ADRs.** ADR-36's crash-cost table said a
failure between the partial write and the manifest write cost "nothing". It cost
a silent double-count. The claim is corrected in place rather than left to be
contradicted by the code.

### Session 2026-08-19 (earlier) — batching, feature fixes, coverage key

Three independent changes, three ADRs, three commits. **No scene was downloaded
or deleted; `data/raw/` is byte-identical at 88 files / 51,305,500 KB, and free
space is unchanged.**

| Commit | Contents |
|---|---|
| `1fd79f1` | `fix(model)` — ADR-38: rolling `min_periods`, `holiday_flag` coercion, contiguity assertion, `compare_baselines` returns `n_scored`. |
| `0f1e57e` | `fix(signal)` — ADR-37: `low_coverage_dates_all_unobserved`. |
| `1264366` | `feat(acquisition)` — ADR-36: batched acquisition, additive partials, manifest, transient raw scenes; ADR-15 amended. |

**Suite 433 → 477.** New config keys: `rolling_min_periods_fraction` (0.5),
`acquisition_batch_scenes` (200), `acquisition_free_space_margin_gib` (100).

**Two contract changes worth knowing about.** `summarize_coverage` renamed a
return key (ADR-37), and the `scene` dict gained `content_length` (ADR-36) — an
*additional* field, not a member of `_SCENE_KEYS`, so `download_scene` still
does not require it.

**Existing tests that had to move, and why.** All 67 `test_raster.py` tests pass
**unedited** — that was the design goal and the proof the batching semantics did
not shift. In `test_acquisition.py`, the catalogue fixture gained
`ContentLength` (it is in every live response, so the fixture was simply less
faithful than the service) and one assertion of the exact `scene` shape gained
`content_length`, which is the executable form of the contract ADR-36 changed.
In `test_model.py` the shared helper gained the new required keyword. Nothing
was weakened to make a test pass.

### Session 2026-08-19 (earlier) — pre-acquisition diagnostics

No pipeline code changed. This session produced evidence, fixed one notebook
bug, and drafted one proposed ADR.

| Commit | Contents |
|---|---|
| `fbf0211` | `fix(acquisition)` — B2: notebook `01` now passes a `token_provider` closure; stale markdown and the "~20h" scale corrected. |
| *(this)* | `docs` — ADR-35 (proposed); § 4A/4B/4C findings; blocker and ledger updates. |

**Also done, with no commit:** `phase-3-5-implementation` **pushed** to
`origin` (26 files verified free of `data/`, `outputs/`, `.nc`, `.env`, `.pkl`;
`.env` values and JWT-shaped strings confirmed absent from every diffed file
before pushing). `main` untouched at `316e00e`; no tag created.

**Live network calls made:** CDSE OAuth (1 token) and 22 OData catalogue
requests returning metadata only (`$select=Id,Name,ContentLength`). **Zero
scenes downloaded** — `data/raw/` is byte-identical at 88 files / 51,305,500 KB
before and after.

**Measurement code was deliberately not committed.** Both diagnostics ran as
throwaway scripts; they are one-time measurements, not pipeline logic
(CLAUDE.md § 2). The durable artifact is § 4A and § 4B, not the code.

### Session 2026-08-19 (prior) — Phases 3–5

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
NEXT ACTION: a user decision. Nothing further can be built without one.

  1. AUTHORIZE THE ACQUISITION (B1) — the only blocker in front of Phase 1.
     Storage is handled (B7 / ADR-36), token expiry is handled (B2 /
     ADR-27), and the loop is now rehearsed end to end on real scenes
     (§ 4F). ~23 batches, 45-63 h, resumable at batch granularity.
     Everything technical is now done: storage (ADR-36), token expiry
     (ADR-27), orphan accumulation (ADR-39), and a live rehearsal that
     found and fixed a corruption defect. The readiness numbers are in
     § 4G and the operational checklist in § 4H.
     One thing to weigh first, and it is not technical: § 4C's read that
     the acquisition is necessary but NOT obviously sufficient for
     Phase 3.

  2. RATIFY OR REJECT ADR-35 (N8) — the Phase 3 stopping rule. Best
     settled BEFORE a number exists, which is the whole reason it was
     written early. If ratified, its two-negative-results amendment is
     still to be drafted.

  3. SOURCE data/external/china_pmi.csv (B4) — independent of everything
     above. Phase 4 needs it; it must not be fabricated.

When the acquisition runs, in order:
  a. Notebook 01, sections 4-5. Watch the FIRST batch closely — that is
     the real verification of ADR-36. Check that partials appear, the
     manifest grows, and .nc files are deleted, in that order.
  b. Notebook 02. This regenerates anomaly_daily.parquet on the ADR-29
     schema and clears B3. Watch max_gap_interpolation_days, which will
     execute for the first time on real data (N9).
  c. Notebook 03. Expect real PASS/FAIL rows, not BLOCKED.
  d. Write outputs/models/MODEL_CARD.md from what 03 prints.
  e. Notebooks 04 and 05.

Read first:
- § 4D (operating the batch loop), § 4E (the feature fix, measured vs
  projected), § 4B (coverage), § 4C (the hedged read)
- docs/architecture_decisions.md § ADR-36, ADR-37, ADR-38; ADR-15 as amended
```

Do **not** execute `notebooks/01_data_acquisition.ipynb` to test the loop —
running it *is* the acquisition. Do **not** lower `test_start_date`,
`roi_qa_pass_rate_threshold`, `min_rois_for_coverage`, or
`max_gap_interpolation_days` in response to any measurement.

---

## 4A. FINDING — acquisition size, reconciled against the live catalogue

**Method.** Authenticated via `auth.get_cdse_token`, then queried the CDSE OData
catalogue with `acquisition.build_product_filter` — the *same* filter expression
the pipeline uses — over `acquisition_start_date` (2019-01-01) to 2026-08-19 for
all 4 ROIs, with `$select=Id,Name,ContentLength`. **Catalogue metadata only; not
one scene byte was downloaded.** Deduplicated by product `Id` across ROIs and
filtered to `ACCEPTED_PROCESSING_MODES` client-side, exactly as `query_scenes`
does.

```text
per-ROI product counts (all processing modes)
  BTH  4,220     YRD  3,693     PRD  3,336     SX  4,052
  sum 15,301  ->  unique products 4,619   (swaths cover several ROIs at once)

processing mode of the 4,619 unique products
  OFFL  2,383   keep
  RPRO  2,128   keep
  NRTI    108   dropped client-side (ADR-16)
  -----------
  SCENES TO DOWNLOAD          4,511

size, from ContentLength on every one of the 4,511
  mean 598 MB | median 607 MB | min 309 MB | max 635 MB
  TOTAL  2,697,433,185,173 bytes = 2,512 GiB = 2.45 TiB

wall time
  at cdse_rate_limit_per_hour = 100/hr (== exactly 36 s/scene)   45 h  (1.9 d)
  at the pilot-observed ~50 s/scene                              63 h  (2.6 d)

disk
  free on the data volume            792 GiB
  already present (87 pilot scenes)   49 GiB
  additional bytes required       ~2,463 GiB
  SHORTFALL                       ~1,671 GiB      VERDICT: DOES NOT FIT
```

**Cross-check.** The catalogue mean of **598 MB/scene** matches the **597
MB/scene** actually on disk across the 87 pilot scenes to within 0.2%. The
estimate is not an extrapolation from a small sample; it is the sum of 4,511
real `ContentLength` values, and it agrees with measured reality.

**Reconciling the two stale figures.** `cdse_rate_limit_per_hour = 100` is
exactly 36 s/scene, so 43 h × 100/hr ≈ 4,300 scenes. **The "~43 hours" figure was
right all along; the "200+ scenes" figure was the wrong one** — the two never
described the same job. Wall time is not the binding constraint. **Storage is.**

---

## 4B. FINDING — the ADR-09 coverage check, finally run

ADR-09 asked for the actual `low_coverage=True` fraction to be reported once real
data existed — "a check, not an assumption." It had never been run. It has now.
Computed ad hoc from the parquets on disk; deliberately **not** committed as a
module, since it is a one-time measurement rather than pipeline logic.

### B1. ROI-day census — and a surprise

```text
gap    qa_null  no2_null    rows
False  False    False        191    observed AND usable
True   False    False         15    observed, has a qa_pass_rate, gap-flagged
True   False    True          10    observed, qa present, no usable mean
True   True     True        4,320   never observed at all

observed (qa_pass_rate not null)   216   ( 4.76%)
absent                           4,320   (95.24%)
interpolated                         0   ( 0.00%)   <-- see below
per ROI: identical — 54 observed of 1,134 for each of BTH/YRD/PRD/SX
```

**Zero rows were interpolated.** `max_gap_interpolation_days = 3` (ADR-08) never
fired once, because the pilot's gaps are months long, not days. This is not a
defect — the rule simply had no opportunity — but it means the interpolation path
is **entirely unexercised on real data** and remains so.

### B2. `qa_pass_rate` among the 216 observed ROI-days — the headline

```text
POOLED   n=216   min 0.000   median 0.615   mean 0.550   max 1.000
         clearing 0.6:  108 / 216  =  50.0%

per ROI            n    median   mean    clearing 0.6
  BTH             54    0.878   0.681      64.8%
  SX              54    0.782   0.677      64.8%
  PRD             54    0.495   0.466      44.4%
  YRD             54    0.251   0.375      25.9%     <-- worst by far

distribution is strongly BIMODAL (cloud is close to all-or-nothing):
  (0.0, 0.1]  46 rows        (0.9, 1.0]  64 rows
  exactly 0.0: 21            exactly 1.0: 2
```

**Half of everything the satellite actually saw fails the threshold**, and the
Yangtze River Delta fails it three times in four.

### B3. Pass rate by calendar month — and why it cannot answer the question asked

```text
month   n_observed   median_qa   clearing 0.6
  Jan          16      0.460        37.5%
  Feb         160      0.554        47.5%
  Mar          40      0.854        65.0%

months with ZERO observations: Apr May Jun Jul Aug Sep Oct Nov Dec
```

**The pilot sampled only January, February and March.** The question "do clearing
days cluster in summer, putting the winter gates at risk?" **cannot be answered
from this data**, and no answer should be inferred from it. What *can* be said is
narrower and still useful: **within the winter window the Phase 2 gates actually
live in** — the COVID drop (Feb–Mar 2020) and every LNY — roughly **half** of
observed ROI-days clear 0.6, with January the weakest month sampled at 37.5%.

### B4. `signal.summarize_coverage`, every key separately (ADR-20, ADR-26)

```text
gap_fraction                          = 0.9524
low_coverage_fraction                 = 0.9806
low_coverage_dates_all_interpolated   = 1080
low_coverage_dates_below_threshold    = 32
low_confidence_fraction               = 0.8581
extreme_anomaly_count                 = 24
n_roi_days                            = 4536
n_dates                               = 1134
```

Never merged into one "coverage" number: `gap_fraction` is an **acquisition**
shortfall that more downloads fix, while `low_coverage_dates_below_threshold` is
a **threshold/weather** effect that they do not.

### B5. Qualifying ROIs per date — where the headroom actually is

`min_rois_for_coverage = 2`. Of the **54 dates with any observation at all**:

```text                        QA-qualifying      FULLY qualifying
                              (qa >= 0.6)     (+ anomaly defined)
  0 qualifying ROIs                 8                  23
  1 qualifying ROI                 11                   9    <- one ROI short
  2+ qualifying ROIs (contribute)  35                  22
```

**13 dates clear the QA bar on >=2 ROIs but still fail**, because the anomaly is
undefined — no usable baseline (ADR-23). Overall **37 of the 108 QA-clearing
ROI-days (34.3%) have no defined `wind_corrected_anomaly`.**

That number is the encouraging one in this section. A missing baseline is a
*history* problem: the same-ISO-week median needs observations from prior years,
which the pilot mostly lacks. **More data fixes it directly.** A failed QA check
is a *weather* problem and more data does not.

### B6. Two things stated, not acted on

Per the session instructions, findings that touch a standing ADR are reported and
stopped there. Neither of these was changed.

1. **The evidence bears on ADR-09's `roi_qa_pass_rate_threshold = 0.6`.** Half of
   observed ROI-days fail it, and YRD fails it 74% of the time. Whether 0.6 is
   the right bar — and whether a per-ROI bar would be more honest than a single
   national one — is **ADR-09's rationale to revisit, and the user's call.** No
   threshold was touched, and none should be touched in response to a result.
2. **A naming inconsistency in `summarize_coverage`'s contract.** The key
   `low_coverage_dates_all_interpolated` is computed from
   `qa_pass_rate.isna()`, which ADR-26 defines as **"unobserved"**, explicitly
   *not* "interpolated". The implementation follows ADR-26 correctly; the key
   *name* uses the vocabulary ADR-26 rejected. On this pilot the gap is stark:
   the key reads 1,080 while the true interpolated count is **0**. Renaming a
   documented return key is an ADR-20 contract change, so it is reported here
   rather than done.

---

## 4C. Will the acquisition unblock Phase 3? — a hedged read

**Necessary, plausibly sufficient for Phase 2, genuinely uncertain for Phase 3.**
Stated with the hedging the evidence actually supports.

**The strongest reason for optimism** is that the dominant term is pure download
volume. 95.24% of ROI-days were never observed, and every one of those is fixed
by fetching scenes. On top of that, 34.3% of the ROI-days that *did* clear QA
failed only because no baseline existed yet — also fixed by more data, since
baselines are built from prior years. Two of the three loss mechanisms are
volume-limited.

**The reason for caution is the third mechanism, and it does not improve with
volume.** Only 50% of observed ROI-days clear `roi_qa_pass_rate_threshold`, and
the composite needs **>= 2 of 4 ROIs clearing on the same date**. If per-ROI
clearing were independent at the observed rates (0.648, 0.648, 0.444, 0.259),
roughly 60% of fully-observed dates would reach 2 — but cloud is spatially
correlated across a single overpass, so real dates will cluster into
all-clear and all-clouded far more than independence implies, and that estimate
should be read as an optimistic ceiling rather than a forecast.

**Two limits on how far any of this can be pushed.** First, the sample is 216
observed ROI-days confined to **January–March**; there is no summer observation
at all, so the annual pass rate is genuinely unknown in both directions. Second,
Phase 3 needs far more than a non-empty composite: `build_features` requires
`ciai_lag_7/14/28` **and** `ciai_roll_7/28` all defined simultaneously, which
needs a *run* of qualifying dates, not a scatter of them. Nothing measured here
constrains how often 28-day windows will fill.

**The honest summary: the acquisition is necessary and is not obviously
sufficient.** It should unblock Phase 2's COVID and LNY visual gates, which need
individual dates rather than runs. Whether it unblocks Phase 3's directional
metric depends on a clustering property of the composite that **no data currently
on disk measures.** Nobody should treat 43 hours and 2.5 TiB as buying a
guaranteed Phase 3 result — and the storage shortfall in § 4A has to be resolved
before any of this is even reachable.

---

## 4D. ADR-36 — operating the batch loop

Enough detail to run it without re-deriving the design.

```text
CONFIG            acquisition_batch_scenes           = 200
                  acquisition_free_space_margin_gib  = 100
WORKING SET       200 x 598 MB  ~=  117 GiB peak, against 791 GiB free
TOTAL BATCHES     4,511 scenes / 200  =  23 batches
ARTIFACTS         data/processed/no2_partials.parquet     (additive partials)
                  data/processed/acquired_scenes.parquet  (the manifest)
ENTRY POINT       notebooks/01_data_acquisition.ipynb, sections 4 and 5
```

**Per-batch order — this is the crash-safety contract, not a style choice:**

```text
0. sweep_orphaned_scenes(RAW_DIR, load_manifest())        reclaim crash orphans
1. require_free_space(batch, RAW_DIR, margin_bytes=...)   refuse if it won't fit
2. bulk_download(batch, ...)                              token_provider re-auths
3. build_scene_partials(saved, rois)                      additive sums
4. append_partials(partials)                              atomic
5. record_acquired(select_downloaded(batch, saved, ...))  atomic — ONLY what
                                                          actually downloaded
6. delete_batch_files(batch, RAW_DIR)                     only now
```

Step 0 was added by ADR-39 and this block previously omitted it. Step 5 records
**only the scenes whose download succeeded**: `bulk_download` returns successes
only, so recording the whole batch made a failed download permanently invisible
to `unacquired()` — a silent lost observation. Found by the multi-agent audit of
2026-08-20.

**Crash-recovery cost by where it stops:**

| Failure point | Cost |
|---|---|
| Before or during 2 | Re-download that batch (~200 scenes, ~72 min) |
| Between 2 and 4 | Same — the partials were never written |
| After 4, before 5 | Nothing lost; the batch re-downloads because the manifest never recorded it, and `drop_duplicates` on `scene_id` keeps the manifest clean |
| After 5, before 6 | Nothing lost; leftover `.nc` files, and a re-run deletes them harmlessly |
| After 6 | Indistinguishable from success |

The worst case is **one batch of re-download**. Nothing can lose an observation,
because deletion is strictly last.

**Resume keys on the manifest, never on file presence.** A processed scene's
`.nc` is gone, so presence would mean "acquired very recently" rather than "not
yet acquired", and a naive resume would re-fetch all 2.45 TiB. `unacquired()`
filters on `scene_id`. ADR-15 is **amended** in place to record the move.

**Why the partials are safe.** `build_scene_partials` emits sums
(`no2_weighted_sum`, `no2_pixel_count`, `qa_pass_count`, `qa_total_count`), never
means, so partials from different batches combine by summation and a UTC date
whose scenes straddle a boundary still reconstructs exactly the pixel-count
weighted mean. `tests/test_raster.py` processes a fixture as one batch and as
three, with a deliberately straddling date, and compares with
`assert_frame_equal(rtol=1e-12)`. The tolerance is deliberate: float64 addition
is not associative, so a strict `==` would fail on correct code.

**The cheapest proof the semantics did not move:** `build_no2_daily` is now a
thin wrapper over `collapse_partials(build_scene_partials(...))`, and **all 67
pre-existing `test_raster.py` tests pass unedited.**

---

## 4E. ADR-38 — the feature defect, measured and projected

Two numbers, and they must not be confused.

**MEASURED, on the current pilot `ciai_daily.parquet`:**

```text
qualifying (non-low-coverage) dates in the pilot:  22 of 1,134
build_features before the fix                   ->  0 rows
build_features after  the fix                   ->  2 rows
```

**Two rows is the expected result and is not evidence the fix failed.** The
pilot has 22 qualifying dates in total; nothing fills a 28-day window under any
`min_periods`. This number stays near zero until the acquisition runs.

**PROJECTED, at the ~70% qualification rate, over 2019-01-01 → 2026-08-19:**

```text
calendar dates in the window            2,788
rows returned (12 random seeds)         mean 630, min 567, max 691  (22.6%)
split at test_start_date = 2023-01-01   ~339 train / ~313 test
```

That is in line with the ~600-row / ~350-250 figure the task projected, so
nothing here contradicts it. **The 70% rate is itself an
independence-assuming estimate from winter-only pilot data** (§ 4B) and should
be read as such — cloud is spatially correlated across a single overpass, so
real dates will cluster more than independence implies.

**The lag semantics were audited and are CORRECT.** Recorded here so the
question is not reopened: a positional `.shift(n)` is a calendar-day shift
*because* `signal.build_ciai_score` emits exactly one row per date over a
contiguous daily range, including dates where nothing qualified. Do not reindex,
do not reorder, and do not rewrite lags to count only non-null rows. That
invariant is now **asserted** rather than assumed — a missing date row raises
`ModelError` naming the gap.

Two smaller defects went with it: `holiday_flag` used
`.astype("bool")` on a `.map()` result, and `NaN.astype("bool")` is `True`, so a
failed lookup silently became a holiday; and `compare_baselines` now returns
`n_scored`, because pairing its `model_accuracy` with
`count_scored_rows(y_true, y_pred_model)` fed `compute_binomial_significance` an
accuracy and a sample size measured over different row sets.

---

## 4F. FINDING — the live batch-loop rehearsal

`scripts/rehearse_batch_loop.py`, run 2026-08-19. Five real scenes into
`data/rehearsal/`, deleted at the end. `data/raw/` byte-identical throughout,
`data/processed/` never written to. **21/21 checks pass** after one fix.

### The five scenes — reuse these for any re-rehearsal

Chosen to hit the hard cases rather than the easy ones. A future re-rehearsal
should reuse them rather than re-deriving a set.

```text
#  date        mode   MB   name
0  2019-03-01  RPRO  469   S5P_RPRO_L2__NO2____20190301T031704_20190301T045834_07147_03_020400_20221106T192449.nc
1  2019-03-01  RPRO  469   S5P_RPRO_L2__NO2____20190301T045834_20190301T064005_07148_03_020400_20221106T192451.nc
2  2019-03-02  RPRO  466   S5P_RPRO_L2__NO2____20190302T025809_20190302T043939_07161_03_020400_20221106T192819.nc
3  2019-03-02  RPRO  470   S5P_RPRO_L2__NO2____20190302T043939_20190302T062109_07162_03_020400_20221106T193006.nc
4  2024-06-04  OFFL  617   S5P_OFFL_L2__NO2____20240604T042842_20240604T061012_34416_03_020600_20240610T051016.nc

batches of 3 and 2  ->  2019-03-01's pair merges inside batch 1
                        2019-03-02's pair STRADDLES the boundary
                        both ADR-16 processing modes present
total 2,490,406,983 bytes (2.49 GB)
```

### THE DEFECT — a crash caused silent double-counting

**This is why the rehearsal was worth running.** Fixtures had passed; real
scenes did not.

The loop appends partials (step 4), records the manifest (step 5), then deletes
(step 6). A crash between 4 and 5 leaves the partials written and the batch
unrecorded, so the resumed run re-processes exactly those scenes — and their
contribution was **summed a second time**. The manifest's `drop_duplicates`
protected the manifest, not the partials.

```text
resumed collapse vs clean collapse, BEFORE the fix:
  no2_pixel_count   DIFFERS      <- doubled
  qa_pass_rate      DIFFERS      <- skewed on straddling dates
  no2_mean          identical    <- survived only by luck of the ratio
at fixture level the same defect corrupts no2_mean on 33% of rows
```

ADR-36 had explicitly claimed that window cost "nothing". It was wrong, and the
ADR is corrected in place.

**The fix (`8bb4cf2`):** partials carry `scene_name`, and `append_partials`
de-duplicates on `(scene_name, date, roi_id)`, so re-processing a batch
overwrites its earlier contribution rather than adding to it.
`build_scene_partials` no longer aggregates across scenes within a batch —
that identity must survive to the append — and the sum is deferred to
`collapse_partials`. Recording the manifest *first* was rejected: it converts a
recoverable double-count into a silent lost observation.
`test_reappending_a_batch_does_not_double_count_it` reproduces it against
fixtures and fails on the pre-fix code.

### The three proofs, after the fix

```text
PROOF 1 — partials match the unbatched path on real NetCDF
  7,692 rows both ways; 5 (date, roi_id) keys received contributions from
  more than one batch; assert_frame_equal(rtol=1e-12) passes.

PROOF 2 — crash at the worst moment
  crashed batch absent from manifest (retried, the safe direction);
  resume recorded all 5 scenes (no under-skip);
  manifest holds exactly the 5 ids (no over-skip);
  resumed collapse == clean collapse (no double-count).

PROOF 3 — free-space accounting
  downloaded bytes == catalogue ContentLength sum, delta +0 (exact);
  delete_batch_files reported exactly the bytes on disk (exact);
  guard fired on an impossible requirement, with the shortfall named;
  guard permitted a batch that fits.
```

**A bonus verification nobody planned:** scene 3 hit a live
`BrokenPipeError` mid-download. The retry-with-backoff path recovered it
automatically and the run completed with 5/5. That path had also never
executed against the real service.

### OPEN FINDING — orphaned files are never swept

After a crash, the batch's `.nc` files remain. Nothing sweeps them:
`delete_batch_files` only ever covers the batch it just processed, and a
resumed run downloads into the same directory without clearing it. In the
rehearsal, 5 files persisted through the crash.

At full scale this matters. A crash rate of even one batch in five leaves
~117 GiB of orphans behind every few batches, and the working-set ceiling
ADR-36 exists to enforce assumes the directory is empty at the start of each
cycle. **Reported, not fixed** — whether to sweep on resume, and on what rule
(everything not in the current batch? everything older than N hours?), is a
decision with consequences for a re-run's ability to reuse a partial download.

### A note on what was NOT proven

Free space at the whole-volume level is noisy: it drifts ~1.5 MB in 30 idle
seconds and 14.3 MB between two readings minutes apart with nothing running.
The first rehearsal used a 1 MB bound and "failed" on host background activity
rather than on anything the rehearsal did. The deterministic claims — bytes
written vs `ContentLength`, bytes deleted vs bytes on disk — are asserted
**exactly** and both come out exact. The volume-level check is corroboration
only, bounded at 512 MB, which is still below one scene (~598 MB) so it would
still catch a scene left behind.

---

## 4G. ACQUISITION READINESS AUDIT — the numbers for the B1 decision

Measured 2026-08-20. **This section is measurement, not a recommendation.** It
deliberately contains no opinion on whether to run.

### 1. Working set vs free space

```text
free space now                  :   784.57 GiB   shutil.disk_usage
largest batch ContentLength sum :   116.14 GiB   exact, batch #20 of 23
acquisition_free_space_margin   :   100.00 GiB   config
PEAK WORKING SET REQUIREMENT    :   216.14 GiB
HEADROOM                        :   568.42 GiB   (3.6x)                FITS
```

The peak is the *largest single batch*, not the corpus: raw scenes are deleted
after reduction (ADR-36) and orphans are swept at batch start (ADR-39), so the
2.45 TiB corpus never lands on disk at once. Sized from the catalogue's exact
`ContentLength` values per batch, not from a mean scene size.

### 2. Batches and wall time

```text
scenes                     :  4,513         unique OFFL/RPRO, 2019-01-01..2026-08-20
acquisition_batch_scenes   :    200         config
batches                    :     23         last holds 113
cdse_rate_limit_per_hour   :    100         = 36 s/scene
PER BATCH                  :    2.0 h       <- the unattended stretch
TOTAL at the rate limit    :   45.1 h       (1.9 days)
TOTAL at pilot ~50 s/scene :   62.7 h       (2.6 days)
corpus                     :  2,513 GiB     (2.45 TiB)
```

**The scene count moved from 4,511 to 4,513 in one day** — CDSE publishes
continuously, so the corpus grows by roughly 2 scenes/day and the plan is built
fresh from the catalogue at run time rather than from any figure recorded here.

### 3. Clean start — confirmed

```text
data/processed/acquired_scenes.parquet   ABSENT
data/processed/no2_partials.parquet      ABSENT
load_manifest() -> 0 rows; unacquired() would return all 4,513 scenes
```

The rehearsal left nothing behind. The first run begins at batch 1, not part-way
through a resumed state.

### 4. State of `data/processed/`

```text
no2_daily.parquet       4,536 rows   2019-01-29 -> 2022-03-07    pilot only
anomaly_daily.parquet   4,536 rows   2019-01-29 -> 2022-03-07    STALE SCHEMA
ciai_daily.parquet      1,134 rows   2019-01-29 -> 2022-03-07    pilot only
```

`anomaly_daily.parquet` is missing `wind_speed_ms` and so predates ADR-29;
`build_features` raises `ModelError` against it. **This does not block the
acquisition**, which writes `no2_daily.parquet` only. It is regenerated by the
next run of `02_signal_engineering.ipynb` (B3).

### 5. Credential readiness

```text
load_env()           OK — CDSE_USERNAME, CDSE_PASSWORD, CDS_API_KEY all set
CDSE token endpoint  OK — responded with a valid token
```

No credential or token value was printed, logged, or stored, and no catalogue
query was issued for this check. **Not verified here:** the CDS/ERA5 credential,
which gates Phase 2's wind correction rather than the acquisition. Last
confirmed live 2026-08-19.

### 6. Blocker ledger — what blocks what

| Item | Blocks the acquisition? | Blocks what instead |
|---|---|---|
| **B1** authorization | **YES — the only one** | — |
| B3 stale `anomaly_daily` schema | No | Phase 2 re-run, then Phase 3 |
| B4 `china_pmi.csv` absent | **No — fully independent** | **Phase 4 only** |
| B5 notebooks `03`–`05` unexecuted | No | Phases 3–5, pending data |
| B6 MODEL_CARD not written | No | Phase 3 completion |
| P0-1 Colab install unverified | **No — fully independent** | **Phase 0 only** |
| N8 ADR-35 unratified | No | Phase 3 interpretation |
| ~~B2~~, ~~B7~~, ~~N10~~ | Resolved | — |

**B4 and P0-1 are worth calling out.** Neither has anything to do with the
acquisition: `china_pmi.csv` is a user-sourced file that Phase 4 needs, and
P0-1 is a Colab environment check. Both can be done before, during, or after the
run, or not at all without affecting it.

---

## 4H. What the user must do before starting

Operational, not code. None of this is automated and none of it should be.

- **Disable system sleep for the whole run.** On macOS the run dies with the
  machine: `caffeinate -i` in front of the command, or Settings → Displays →
  "Prevent automatic sleeping on power adapter". A laptop that sleeps at batch 9
  wastes the download in flight, though nothing already recorded is lost.
- **Expect to shepherd it, not to start it and walk away.** 45–63 hours is two
  to three days. ADR-07 anticipates session resets; the design survives them, but
  somebody has to notice and restart.
- **The safe interrupt point is a batch boundary, and they arrive every ~2.0
  hours.** Interrupting mid-batch costs at most that batch's downloads —
  re-downloaded on resume, never lost, because the manifest only records a batch
  after its partials are safely written. There is no need to wait for a "good"
  moment: the loop is designed so that any moment is recoverable.
- **Keep an eye on the sweep line in the log.** It normally reports nothing.
  Reclaimed bytes at batch start mean a previous batch crashed after
  downloading — worth knowing, even though the loop handles it.
- **Do not delete anything under `data/raw/` by hand while it runs.** The 88
  pilot scenes are not part of the acquisition's working set, and the sweep will
  not touch them, but a manual deletion during a run is indistinguishable from
  corruption after the fact.
- **Budget for ~2.5 TiB of download traffic**, not storage — the disk peak is
  216 GiB, but every one of those bytes crosses the network.

---

---

## 4I. This session — orchestration extraction, ADR-35 ratification, audit

### What moved and why

`acquisition.run_batch_loop` replaces the notebook cell that used to hold the
per-batch sequence. Nothing about the sequence itself changed by design — the
extraction was required to be behaviour-preserving, and the agent doing it
reported five differences rather than hiding them (three cosmetic, one
disclosed-but-real extra `token_provider()` call on a fully-resumed run, one a
false "pure" comment). All five are recorded in ADR-40's addendum.

A Verification Agent — briefed to falsify, not confirm — then found the
extraction correct but exposed **a real defect that predates it**: the orphan
sweep (ADR-39) only ran inside the per-batch loop. A crash between the
manifest write and the deletion of the **last** batch leaves nothing pending
on resume, so the loop body — and the sweep inside it — never runs again.
Those files, up to one batch's worth (~117 GiB), were orphaned **permanently**.
Verified independently (not taken on the agent's word): reverting the fix
makes a new regression test fail with the orphaned files still present after
resume. Fixed by sweeping once, unconditionally, before the loop even checks
what is pending.

### Every finding from the adversarial pass, fixed or not

| # | Finding | Severity | Disposition |
|---|---|---|---|
| 1 | Last-batch crash never swept | **High** | **Fixed**, mutation-tested |
| 2 | `notebooks/03` labelled a genuinely bad model `UNDERPOWERED` whenever `n` was also low, hiding a real `FAIL` | **Medium** | **Fixed** — outcome 3 now requires the accuracy bar and both baselines cleared |
| 3 | `rehearse_batch_loop.py`'s crash proof used a dict stand-in instead of the real `select_downloaded()` | **Medium** | **Fixed** (the part verifiable offline) |
| 4 | `select_downloaded`'s "pure" comment was false (`Path.resolve()` follows symlinks) | Low | **Fixed** — comment corrected |
| 5 | `run_batch_loop` silently accepted negative margin / non-positive rate limit whenever nothing was pending, contradicting its own docstring | Medium | **Fixed**, eager validation added |
| 6 | `NaN` reached `minimum_testable_n`'s search loop unrejected | Low | **Fixed** |
| 7 | Five `SUMMARY_KEYS` had zero test assertions, including `bytes_freed` | Low | **Fixed** — added |
| 8 | `rehearse_batch_loop.py` still hand-rolls the loop rather than calling `run_batch_loop` directly (no real `bulk_download`/`require_free_space` path) | Medium | **Not fixed** — would need mocking a live download inside the real function; this session prohibits any download, so it could not be verified and is not shipped untested |
| 9 | `notebooks/00_setup_and_auth.ipynb` cell 12's recorded output no longer matched its edited source (writes to a tempdir now, output still described the old path) | Medium | **Fixed** by clearing that one cell's `execution_count`/output rather than leaving it stale or hand-editing fake output |

Item 8 is the one deliberately left open. Reproducing it correctly needs the
same kind of care that produced items 1–7 — verified against something, not
asserted — and this session had no way to verify a change to the one script
that has ever touched the live API.

### Verification tiers — do not conflate these

```text
Unit-tested:            everything in the table above except #8 and #9's
                        underlying question of whether the CDS/ERA5
                        credential still works today
Mutation-tested:        the last-batch sweep fix (#1) — reverting it makes
                        a new regression test fail; I ran this myself,
                        not on any agent's report of it
Rehearsal-tested:       NOT this session. scripts/rehearse_batch_loop.py
                        was edited but not run — no download was permitted
Real crash/recovery:    NOT tested at scale. Five real scenes (last
                        session, 2026-08-19) is the only time any of this
                        has touched real data; #1's fix has never been
                        exercised against a real crashed batch
Not tested at all:      item 8 (rehearsal/run_batch_loop divergence)
```

### A correction to this session's own commit messages

Two of this session's four commit messages describe file membership
inaccurately, discovered while checking my own work before writing this
section. Neither affects any code — both are prose describing which commit a
change landed in:

- `7d10bf0`'s message says the audit's five findings were "recorded in the
  next commit rather than folded in here." **Untrue for two of them** — the
  last-batch sweep fix and the eager-validation fix are already inside
  `7d10bf0`'s own diff, not `12794bd`'s.
- `12794bd`'s closing paragraph says it and the ADR-35 ratification commit
  share one `docs/architecture_decisions.md` diff. **Untrue** — that file is
  entirely in `fe5ad97`, not `12794bd`, which touches only
  `notebooks/03_ml_forecasting.ipynb` and `scripts/rehearse_batch_loop.py`.

Per the standing git rule, neither commit was amended. The authoritative
account of what each commit actually contains is the table below, taken from
`git show --stat` directly rather than from either message's prose.

| Commit | Actually contains |
|---|---|
| `7d10bf0` | `run_batch_loop` extraction + sequencing/crash tests + supporting docs (`architecture.md`, `data_pipeline.md`, `glossary.md`, `module_specifications.md`, `testing_strategy.md`) + notebook 01 + **findings #1 and #5 from the table above** |
| `12794bd` | Findings #2 and #3 only: `notebooks/03_ml_forecasting.ipynb`, `scripts/rehearse_batch_loop.py` |
| `fe5ad97` | ADR-35 ratification, `minimum_testable_n`, its tests, **and** ADR-40's addendum (findings #4, #6, #7 documented there) — all of `docs/architecture_decisions.md`'s diff |
| `aa49fd8` | Finding #9 and the auth-probe tempdir fix: `notebooks/00_setup_and_auth.ipynb` only |


---

## 4J. This session — rehearsal v2: the real loop, crashed on the last batch

### What changed

`scripts/rehearse_batch_loop.py` was rewritten, not patched. v1's hand-rolled
`run_loop` — the thing that already drifted from the shipped function once —
is gone. Every scenario in v2 calls `acquisition.run_batch_loop` itself, with
only its collaborators (`bulk_download`, `delete_batch_files`,
`record_acquired`, `sweep_orphaned_scenes`) monkeypatched per scenario, the
same technique `tests/test_acquisition.py`'s sequencing harness already uses.
No branch, flag, or environment variable was added to `src/acquisition.py` to
make this possible — the brief's stop condition on that point was not hit.

### Three scenes, eight proofs, one download

```text
0  2019-03-01  RPRO  469 MB  S5P_RPRO_L2__NO2____20190301T031704_...nc
1  2019-03-02  RPRO  466 MB  S5P_RPRO_L2__NO2____20190302T025809_...nc
2  2019-03-02  RPRO  470 MB  S5P_RPRO_L2__NO2____20190302T043939_...nc

batches of [2, 1] at acquisition_batch_scenes=2 -> batch 2 is scene #2 alone
2019-03-02 carries BOTH same-ROI scenes (#1, #2) AND straddles the boundary
total downloaded: 1,404,950,433 bytes, matching the catalogue ContentLength
sum exactly (delta 0, within the 1 MB tolerance)
```

Reuse this exact set for any v3 — it hits both v1 hard cases (same-date pair,
boundary straddle) simultaneously rather than trading one for the other,
which the task's Task 2 flagged as possibly infeasible at three scenes. It
was not infeasible; `2019-03-02` does double duty.

**The one live download doubles as the crash injection.** `delete_batch_files`
was wrapped to call through normally on its first invocation (batch 1) and
raise on its second (batch 2, the last) — simulating a crash after the
manifest write and before the delete. Every byte `bulk_download` actually
returns is copied into a pristine cache the instant it lands, regardless of
what happens afterward, so five further scenarios replay from cache with zero
further network calls: a clean uncrashed reference, partials-vs-unbatched, a
crash mid-download of batch 1, and the `8bb4cf2` double-count scenario
replayed against real NetCDF instead of fixtures.

### The result that matters: the mutation check

```text
[PASS] WITHOUT the pre-loop sweep, the orphaned file(s) survive resume —
       reverting the fix reproduces the original bug, so this rehearsal
       would have failed against the pre-fix code
[PASS] the orphaned file(s) are gone after resume ([])
[PASS] bytes_swept (469,692,133) matches the orphan's real size
       (469,692,133) within 1,048,576
[PASS] the sweep's audit log names the file it removed
```

The neutering technique needs stating plainly, because it looks like it might
be too weak to prove anything: `sweep_orphaned_scenes` was monkeypatched to a
no-op **function-wide**, not just at its pre-loop call site. That is only
valid because, for this specific resume, nothing is pending — `unacquired()`
returns nothing, `plan_batches` returns no batches, the `for` loop body never
executes, and the in-loop call to the same function is therefore dead code for
this one invocation. Neutering the whole function is behaviourally identical
to removing only the pre-loop call, **for this call, and only this call** — it
would not be a valid mutation check for a scenario with pending batches. This
reasoning is the actual proof, not the fact that a check passed; a future
reader should re-derive it before trusting the technique in a different
context.

**30/30 checks passed.** Full list: guard fires / permits (2), live crash
fires + pending empty + exactly one orphan + downloaded bytes exact (5),
mutation check (1), resume clears the orphan + bytes match + log names it (3),
clean reference processes both batches + defers nothing + deletion bytes
exact (3), partials-vs-unbatched on real NetCDF (1), crash-during-download +
resume with no under-skip (5), crash-between-partials-and-manifest + resume
with no double-count (4), cleanup/authorization audit (4).

### What was NOT exercised

- **A crash on the last batch of a run with MORE than two batches.** This
  session's shape is 2 batches; the bug's precondition (`pending == []` after
  the crashed batch) is identical regardless of batch count, but nobody has
  watched it happen at, say, batch 20 of 23.
- **Two consecutive crashes in one run.** Untested combinatorially, though
  nothing in the design suggests batch-to-batch state beyond the manifest and
  partials tables, which are both append-only and idempotent.
- **The full 23-batch, 45–63-hour shape.** Three scenes and 1.4 GB is not
  4,511 scenes and 2.45 TiB. Nothing in this session bounds cumulative
  behaviour at that scale — memory growth, log volume, or a slow leak across
  hundreds of `bulk_download` calls remain unmeasured.

### Verification tiers, updated

```text
Unit-tested:            run_batch_loop's sequencing and crash-state matrix
                        (34 tests, 7d10bf0), the last-batch sweep gap
                        specifically (1 fixture-level regression test)
Mutation-tested:        the last-batch sweep fix, TWICE now — once at
                        fixture level (7d10bf0, reverting the pre-loop
                        sweep call in source), once against real bytes
                        this session (monkeypatching the sweep to a
                        no-op) — both confirm reverting the fix loses
                        the orphan reclaim
Rehearsal-tested (v2):  run_batch_loop itself, not a replica — partials
                        equivalence, three crash points (last-batch,
                        mid-download, partials-before-manifest), and
                        free-space accounting, ALL against real NetCDF
                        and a real crash injection
Real crash/recovery:    YES, for the first time, for the last-batch case
                        specifically — this is what finding #8 blocked
NOT tested:             the 23-batch scale question above; a crash during
                        the sweep itself; concurrent runs
```


## 4. Open Questions, Blockers, and Gates

### Blocking

**B1 — The full acquisition needs explicit user authorization.** *(carried —
and now the only thing standing in the way)*
Still the user's decision, still deferred. Both prior preconditions are now
met: `token_provider` is fixed (B2) and the storage obstacle is resolved in
design (B7). Scale: **4,511 scenes, 2.45 TiB fetched but never more than
~117 GiB held at once, 45–63 h across ~23 batches**.
What to weigh before saying go: the run is long, the batch loop has never
executed against the live API (B7), and § 4C's read is that the acquisition is
**necessary but not obviously sufficient** for Phase 3.
Reference: ADR-27, ADR-36; § 4A; § 4C; § 4D.

**~~B7 — The corpus is ~1,671 GiB larger than the free disk.~~ REHEARSED AND
SOUND** — `1264366` (ADR-36), `8bb4cf2` (the defect it exposed).
The corpus is unchanged at 2,512 GiB against 791 GiB free. What changed is that
it no longer has to be held at once: scenes are processed 200 at a time
(~117 GiB) and each batch's `.nc` files are deleted after reduction to additive
partials, with CDSE as the archive of record. `require_free_space` refuses to
start a batch that would not fit, sized from exact `ContentLength` values plus a
100 GiB margin.
**Now rehearsed against the live API** on five real scenes, with all three
proofs passing (21/21 checks, § 4F). The rehearsal found and fixed a silent
double-counting defect that fixtures had missed. What remains unexercised is
*scale*: five scenes and two batches, not 4,511 and 23, so nothing here bounds
cumulative behaviour — orphan accumulation (§ 4F) is the known instance of that.
Reference: ADR-36; § 4D (operating it); § 4F (the rehearsal).

**~~B2 — Notebook `01` calls `bulk_download` without a `token_provider`.~~
RESOLVED** this session in `fbf0211`.
Cell 10 now passes `token_provider=lambda: get_cdse_token(env["CDSE_USERNAME"],
env["CDSE_PASSWORD"])` — a closure that re-authenticates rather than replaying a
dead token, keeping credentials in `auth.py` per ADR-27. The surrounding
markdown told the user to re-run section 2 by hand on `TokenExpiredError`, which
is wrong once the provider works; it now documents the automatic behaviour, and
the stale "~20h" scale is replaced with the measured figures from § 4A.
`bulk_download`'s re-auth path was already covered by
`test_bulk_reauthenticates_and_continues` and three siblings, so no new test was
required. Verified by inspection and a static scope check that every name the
closure captures is bound earlier in the notebook. **Notebook still unexecuted.**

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

**N6 — `data/` storage.** *(carried, reframed by ADR-36)* The raw corpus no
longer needs to fit: `data/raw/` is now a transient ~117 GiB working set rather
than a 2,512 GiB archive. What survives of N6 is the *processed* artifacts —
`no2_partials.parquet`, `acquired_scenes.parquet`, and the three existing
parquets — which are a few MB but are now the **only** local record of a
45–63 hour run. ADR-07 expects artifacts to survive a Colab reset and there is
still no backup story. Losing the manifest costs a full re-download; losing the
partials costs the same. That is a sharper risk than before, on a smaller
object.

**N7 — `libomp` was installed on this machine via Homebrew.** *(new)*
`xgboost` 3.4.0 is in the lockfile and was installed, but could not load:
`Library not loaded: @rpath/libomp.dylib`. That is a **system** library, not a
Python package, so no dependency changed — but without it `tests/test_model.py`
cannot run on macOS at all. Colab ships it, so this only affects local work. A
fresh macOS clone will need `brew install libomp`; consider noting it in
`docs/project_overview.md` § Local Setup if another machine hits it.

**~~N8 — ADR-35 is drafted but not ratified.~~ RESOLVED** — `fe5ad97`.
**ACCEPTED 2026-08-21**, four sessions after being drafted. Three outcomes:
pass, tested-and-fails (one re-check pass, feature set and `xgboost_params`
only), and insufficient power (scored `n` below
`minimum_testable_n(min_directional_accuracy, binomial_significance_threshold)`
= **231** for the shipped config — report and stop, never move
`test_start_date`, `roi_qa_pass_rate_threshold`, or the lag set to buy rows).
`03_ml_forecasting.ipynb` makes the power comparison itself. It is now **in
force**. Reference: `docs/architecture_decisions.md` § ADR-35.

**~~N10 — Files orphaned by a crashed batch are never swept.~~ RESOLVED,
with a follow-on gap closed a session later** — `ec94e2b` (ADR-39), then
`7d10bf0` (the last-batch case, § 4I). **The rule, so nobody re-derives it: at
the start of each batch, delete any `.nc` in the working directory whose scene
the manifest already records** — plus, since 2026-08-21, once unconditionally
**before** the per-batch loop even checks what is pending, which is what
reclaims a crash on the **final** batch. A recorded scene has been reduced and
its bytes are provably redundant; an unrecorded one is either the current batch
or work still owed, and is never touched. Safe because ADR-11/ADR-15 make
downloads atomic — a partial never occupies a canonical path, so there is no
partial to discard. Sweeping everything outside the current batch was
rejected: it turns a recoverable re-download into a silent lost observation,
the same asymmetry that put `record_acquired` after `append_partials` in
`8bb4cf2`. Every deletion logged at INFO. The original finding, for context:
`delete_batch_files` only covers the batch it just processed, so a batch that
crashes after downloading leaves its `.nc` files behind and a resumed run
downloads into the same directory without clearing them. Demonstrated in the
rehearsal (§ 4F). At ~117 GiB per batch this eats the headroom ADR-36 exists to
enforce. **Deliberately not fixed**: the sweep rule is a real decision (sweeping
everything not in the current batch would discard a partially-completed
download that a re-run could otherwise reuse), and it is the user's.

**N9 — `max_gap_interpolation_days` has never fired on real data.** *(new)*
`max_gap_interpolation_days = 3` (ADR-08) interpolates runs of missing days no
longer than three. On the pilot it executed **zero** times, because the gaps are
months long, not days (§ 4B). The path is unit-tested but has never run against
a real series, and it will **first execute during the full acquisition** — on
data nobody has seen, at the point where the composite is being built. Worth
watching in the first post-acquisition run of notebook `02`: interpolated rows
carry `gap=True` and `qa_pass_rate=NaN`, so they must never enter the composite
(ADR-20).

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
Batch loop orchestration:   EXTRACTED, SEQUENCE-PINNED, AND NOW LIVE-
                            REHEARSED (2026-08-21, ADR-40 + § 4J) — sweep/
                            free-space/download/select/partials/manifest/
                            delete asserted by call-order tests AND run for
                            real: run_batch_loop itself, not a replica,
                            called with three real scenes, crashed on the
                            LAST batch on purpose. 30/30 checks pass,
                            including a mutation check against real bytes
                            (not just fixtures) confirming the fix is
                            load-bearing. UNEXERCISED AT 23-BATCH SCALE —
                            three scenes and two batches bound nothing about
                            memory, log volume, or state across hundreds of
                            calls; see § 4J's "not exercised" list.
Batched acquisition (live): v1 (2026-08-19, 5 real scenes, 21/21 checks)
                            SUPERSEDED by v2 (2026-08-21, 3 real scenes,
                            30/30 checks) for every proof v2 re-covers — v1's
                            own crash/resume proof used a hand-rolled replica
                            that has since been deleted (finding #8, closed).
                            v1's live-only finding still stands: a real
                            BrokenPipeError recovered automatically via
                            retry-with-backoff (see the next entry). UNEXER-
                            CISED AT SCALE either version: 3-5 scenes and 1-2
                            batches, not 4,511 and 23.
Retry-with-backoff:         VERIFIED INCIDENTALLY — a live BrokenPipeError
                            during the rehearsal was recovered automatically,
                            5/5 scenes completed. That path had never run
                            against the real service either.
Orphan cleanup:             IMPLEMENTED AND UNIT-TESTED (ADR-39, ec94e2b;
                            last-batch gap closed 7d10bf0) — swept at batch
                            start on manifest membership alone, PLUS once
                            unconditionally before the loop. 9 tests incl. the
                            survival case that bounds the risk and the
                            last-batch regression case, mutation-verified.
                            NOT exercised against a real crashed batch; every
                            rehearsal predates the last-batch fix.
Phase 3 stopping rule:      ACCEPTED 2026-08-21 (ADR-35, fe5ad97). Three
                            outcomes; minimum_testable_n(0.58, 0.01) = 231,
                            independently re-verified after the implementing
                            agent reported it. In force.
Acquisition readiness:      MEASURED 2026-08-20 (§ 4G) — peak working set
                            216.14 GiB vs 784.57 GiB free (3.6x headroom);
                            23 batches, 2.0 h each, 45-63 h total; clean start
                            confirmed (manifest and partials absent);
                            CDSE credentials live.
build_features defect:      VERIFIED FIXED — 0 rows -> 237 on a 1,200-day
                            synthetic series at 70% qualification. On the
                            pilot: 0 -> 2 rows, which is the expected result
                            (22 qualifying dates cannot fill a 28-day window).
                            Projected full-window: ~630 rows, ~339/313 split.
Lag semantics:              VERIFIED CORRECT by audit — positional shift equals
                            calendar shift because the composite is one
                            contiguous row per date. Now asserted, not assumed.
Coverage key:               VERIFIED FIXED — low_coverage_dates_all_unobserved.
                            A true interpolated count is NOT derivable from
                            anomaly_daily and was deliberately not invented.
Scene downloads/deletions:  VERIFIED ZERO — data/raw unchanged at 88 files /
                            51,305,500 KB; free space unchanged at 791 GiB.
Acquisition size:           VERIFIED (2026-08-19, live catalogue) — 4,511 unique
                            OFFL/RPRO scenes, 2,512 GiB, from 4,511 real
                            ContentLength values. Cross-checked: catalogue mean
                            598 MB/scene vs 597 MB/scene on disk over 88 files.
Disk fit:                   VERIFIED FAIL — 2,512 GiB needed, 792 GiB free,
                            shortfall ~1,671 GiB. Free space covers ~33%.
ADR-09 coverage check:      VERIFIED (2026-08-19) — the check ADR-09 asked for
                            has now actually been run. 216 observed ROI-days of
                            4,536; 50.0% clear qa 0.6 pooled; per ROI 64.8 /
                            64.8 / 44.4 / 25.9%. Zero rows interpolated.
Winter pass rate:           PARTIAL — Jan 37.5%, Feb 47.5%, Mar 65.0%. Nine
                            months have ZERO observations, so the annual rate
                            and any seasonal pattern remain UNMEASURED.
B2 (token_provider):        VERIFIED by inspection — notebook 01 cell 10 passes
                            the closure; static scope check confirms every
                            captured name is bound earlier. bulk_download's
                            re-auth path already had 4 unit tests. Notebook NOT
                            executed.
Scene downloads this run:   VERIFIED ZERO — data/raw unchanged at 88 files /
                            51,305,500 KB.
Unit tests:                 VERIFIED — 496 passed (pytest -q), Black clean.
                            Up from 488: +8 test_acquisition for
                            select_downloaded, path containment, and the
                            corrected audit log.
                            Up from 480: +8 test_acquisition for the ADR-39
                            orphan sweep.
Data-loss path:             FOUND AND FIXED (df57e1a), mutation-checked —
                            reinstating record_acquired(batch) fails 2 tests.
Path containment:           IMPLEMENTED AND UNIT-TESTED — deletions outside
                            dest_dir are skipped and warned, never raised.
Batch loop end-to-end:      STILL NOT EXERCISED. sweep_orphaned_scenes and
                            select_downloaded have no caller in src/ outside
                            the notebook, and no test executes a notebook. The
                            functions are pinned; their ORCHESTRATION is not.
                            Up from 477: +3 test_raster for the ADR-36
                            double-count defect and the partials identity.
                            Earlier, up from 433: +9 test_raster (ADR-36),
                            +11 test_acquisition (ADR-36), +7 test_model
                            (ADR-38), +3 test_config, +14 parametrized cases.
                            Earlier, up from 315: +55 test_model,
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
  `phase-1-2-implementation` at `9cadfeb`. **Pushed** — `origin` is at
  `335ca93`, matching local. **Not merged to `main`, not tagged**; `main` is
  still at `316e00e`. Merge timing and `v0.2.0` are the user's call, and
  Phase 2 has not been measured.
- **Working tree:** clean at write time (the commit carrying this file will
  make it so again immediately after).
- **Commits, 2026-08-21 (five, across two sub-sessions):** `7d10bf0`
  (`run_batch_loop` extraction, ADR-40), `12794bd` (audit fixes #2/#3),
  `fe5ad97` (ADR-35 ratification, `minimum_testable_n`), `aa49fd8` (auth
  probe), `335ca93` (rehearsal v2, § 4J). Two of the first four have a minor
  prose inaccuracy about cross-commit file membership — corrected in § 4I,
  not amended, per the standing no-amend rule.
- **Diff vs `9cadfeb`:** grown further this session; last measured checkpoint
  was 26 files / +3,802 / −116 as of `b78443c` — treat as stale, re-measure
  with `git diff 9cadfeb...HEAD --stat` if the exact figure matters.
- **Nothing was committed that `.gitignore` excludes** — no `.env`, no `data/`,
  no `outputs/`, no `.nc`, no keys.
- **Generated artifacts on disk, not in git:** `data/raw/*.nc` (87 pilot
  scenes, 51,305,500 KB — **unchanged this session**),
  `data/processed/*.parquet`. `no2_partials.parquet` and
  `acquired_scenes.parquet` do **not** exist yet: they are created by the first
  batch. Every ADR-36 test wrote to `tmp_path`. `anomaly_daily.parquet` is stale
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
| Is the acquisition ready to start? | § 4G (numbers) and § 4H (what you must do) of this file |
| Has the batch loop actually run? | § 4F of this file; `scripts/rehearse_batch_loop.py` |
| How does batched acquisition work? | `docs/architecture_decisions.md` § ADR-36; operating detail in § 4D of this file |
| Why is `data/raw/` deleted as it goes? | ADR-36; `docs/engineering_principles.md` Data Principles |
| Is there a Phase 3 stopping rule? | `docs/architecture_decisions.md` § ADR-35 — **ACCEPTED 2026-08-21, three outcomes, in force** |
| What actually happened in this session's audit? | § 4I of this file — every finding, fixed or not, and the verification-tier table |
| Has the last-batch sweep fix been proven against real data? | § 4J — yes, 2026-08-21, 30/30 checks, mutation-checked against real bytes |
| How big is the acquisition really? | § 4A of this file |
| Did the ADR-09 coverage check ever run? | § 4B of this file |
| Unfamiliar term? | `docs/glossary.md` |
| How should I work? | `docs/CLAUDE.md`, `workflow.md`, `coding_standards.md` |

---

## 9. Instructions to the Next Claude Code Instance

0. **The batch loop is rehearsed on five scenes, not at scale (§ 4F).** It is
   sound on real data; what is unproven is cumulative behaviour over 23
   batches — N10 is the known instance. Do not start the full run; that is B1
   and it is the user's decision.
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
9. **~~ADR-35 is PROPOSED~~ ADR-35 is ACCEPTED (2026-08-21, N8 resolved).**
   Three outcomes, `minimum_testable_n(0.58, 0.01) = 231` is in the ADR text.
   It is in force — cite it, act on it. Do not reopen it without repository
   evidence of a contradiction, same as any other ratified ADR.
10. **Do not lower `roi_qa_pass_rate_threshold`** on the strength of § 4B. Half
   of observed ROI-days failing 0.6 is a *finding*, deliberately left as one.
   Changing it is ADR-09's rationale to revisit and the user's call.
11. **§ 4B's month data covers January–March only.** Nine months have zero
   observations. Do not infer an annual or seasonal pass rate from it in either
   direction.
12. **`build_features` returning ~2 rows on pilot data is correct** (§ 4E). The
   fix is verified against a synthetic series at the projected qualification
   rate, not against the pilot, which has 22 qualifying dates in total.
13. **Do not "fix" the lag semantics** (§ 4E, ADR-38). A positional shift is a
   calendar shift here, deliberately. It is audited, explained, and now
   asserted.
14. **~~Finding #8~~ RESOLVED (`335ca93`, § 4J).** `scripts/rehearse_batch_loop.py`
   calls `acquisition.run_batch_loop` directly — v1's hand-rolled replica is
   deleted. Re-run it after any future change to the batch loop, partials, or
   manifest; it is the only thing that exercises them against real NetCDF, and
   its own drift once caused a real defect (finding #3, previous checkpoint).
   It downloads three scenes (~1.4 GB) and cleans up after itself.
15. **~~The last-batch sweep fix has never touched a real crashed batch~~
   RESOLVED, `335ca93`, § 4J.** It has now: one real download, crashed on
   purpose after the manifest write and before the delete, mutation-checked
   against real bytes (neutering the fix leaves the orphan; restoring it
   sweeps and logs the exact file). What remains untested is *scale* — a
   crash at batch 20 of 23, not batch 2 of 2 — and the 23-batch shape itself.
   Neither is testable within a three-scene budget; both need the real run.
16. **Do not delete anything under `data/raw/` by hand.** The deletion path is
   `acquisition.delete_batch_files`, it runs only after partials and manifest
   are written. **Correction (2026-08-20): the 87 pilot scenes ARE part of the
   corpus.** They are real 2019-2022 S5P products inside the plan window, so a
   full run will find them already present, skip re-downloading them, reduce
   them to partials, and then `delete_batch_files` will remove them — correctly,
   because by then their bytes are redundant. The sweep is not the mechanism and
   its boundary is sound; the operational fact is simply that `data/raw/` does
   not survive a full acquisition intact. Do not plan around keeping it.
