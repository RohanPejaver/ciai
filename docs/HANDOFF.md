# HANDOFF — Session State Checkpoint

> **Ephemeral.** This is a state checkpoint, not permanent project structure —
> an *index into* the authoritative docs, never a competing source of truth.
> Where it contradicts `docs/architecture_decisions.md`, the ADR wins, and the
> contradiction is a bug in this file.
>
> **Rewritten wholly on 2026-10-15**, at the end of the overnight session that
> ran Phases 3, 4 and 5 for real, for the first time. Every number below was
> produced by a command run this session against the real data. The prior
> handoff (2026-09-08, end of B1 and Phase 2) is in git history at `d5fa99b`.
> Its Phase 0–2 findings stand unchanged and are summarised in §3.

---

## §1 — Read this first

**CIAI (China Industrial Activity Index)** is a daily alternative economic
indicator derived from Sentinel-5P satellite NO₂ over four Chinese industrial
clusters, wind-corrected against ERA5 reanalysis, and validated against
China's manufacturing PMI.

**All five phases have now run end to end on real data.** The outcome:

| Phase | Verdict |
|---|---|
| 1 Acquisition | CLOSED, every item `VERIFIED` (prior session) |
| 2 Signal | 8/9 `VERIFIED`, LNY drop `PARTIAL` (5 of 7 years; prior session) |
| 3 Forecasting | **PASS** on ADR-12's gate, t+7 71.0% / t+14 71.3%, with a disclosure that matters (below) |
| 4 PMI validation | **FAIL — honest null.** NBS best r = 0.208 at lag 0, p = 0.065 |
| 5 Dashboard | Done — `outputs/figures/dashboard.html`, self-contained, visually checked |

**The single most important thing to know:** Phase 3's PASS is real under the
pre-registered gate, but a one-line rule, "predict CIAI reverts toward its
baseline", `sign(-ciai_score(t))`, scores **72.9% / 77.5%** on the same rows,
at or above XGBoost. The forecastable content is mean reversion. This is in
`MODEL_CARD.md` prominently and in ADR-42's correction note. Do not let it get
lost in a "71%, p<1e-7" headline.

**Two real defects were found and fixed in Phase 3's code** (ADR-41). Neither
could show on the unit-test fixtures. Both showed immediately at real scale,
the same pattern as D1–D4 last session:

1. The target horizon was counted in **rows**, on a frame with low-coverage
   holes, so "t+7" was a median of 17 calendar days.
2. The persistence baseline `y_true.shift(1)` **read h−1 days of the future**.

**Merged to `main` on 2026-10-15.** RohanPejaver/ciai#2 (this work) merged as
`8e9c2c6`, and RohanPejaver/ciai#3 (ADR-43, the deterministic lockfile gate)
merged as `4479e08`. Both are merge commits, so every SHA cited here and in the
ADRs still resolves on `main`. CI on `main` is green for the first time since
at least 2026-08-22. The only remaining open item is P0-1 (§4).

---

## §2 — Current repository state

```text
Branch:      main, at 4479e08 (PRs #2 and #3 merged; local main matches
             origin/main, so the old main/origin/main split is gone)
CI:          green on main, including ADR-43's lockfile gate, which now
             resolves as of exclude-newer = "2026-10-15T05:54:46Z" with uv==0.13.1
Test suite:  548 passed, 0 failed (pytest -q). 545 at session start; +4 new
             ADR-41 tests, -1 test of the old shift(1) contract
Black:       clean (src, tests, scripts)
outputs/:    exists for the first time — gitignored, except MODEL_CARD.md,
             which is force-added so the deliverable is versioned
```

**Commits this session** (oldest first):

1. `620ab69` fix(model): count the horizon in calendar days; stop persistence reading the future (ADR-41)
2. `fbad9d6` feat(model): ADR-35 re-check pass — the level at t becomes a model input (ADR-42)
3. `ce4cab6` feat(phase3): run Phase 3 for real — both horizons PASS ADR-12, with disclosures
4. `50d0adb` feat(phase4): run PMI validation for real — honest null on NBS (ADR-13)
5. `7bbff12` docs(phase3-5): MODEL_CARD, notebook 05 execution, handoff rewrite
6. `a33a681` build(deps): regenerate requirements.lock (CI's drift gate had
   been failing on upstream releases; the regeneration was verified to change
   no result)

Then merged: `8e9c2c6` (PR #2), followed by `4479e08` (PR #3: ADR-43, with
the date and uv pin reconciled to the lock above).

---

## §3 — Definition of Done, per phase

### Phases 0–2 — unchanged from the prior handoff

- **P0-1 (Colab install check)** is still `OPEN`. It has never been attempted
  and blocks nothing.
- **Phase 1** is closed, every item `VERIFIED` on the complete 4,541-scene
  acquisition.
- **Phase 2** has 8 of 9 items `VERIFIED`. "LNY drop visible in every year" is
  `PARTIAL`: clear in 2020/22/23/24/26, absent in 2021 (≈ −0.001) and 2025
  (+0.076). COVID is visible via *failure to recover*, not a deeper LNY dip.
  Both findings are now worded precisely in MODEL_CARD.md, as the prior
  handoff required.

### Phase 3 — ML Forecasting — **every item met**

| Item | Status | Evidence |
|---|---|---|
| `xgb_t7.pkl`, `xgb_t14.pkl` | `VERIFIED` | written by notebook 03 |
| SHAP HTML per horizon | `VERIFIED` | `shap_summary_t7.html`, `_t14.html`. `ciai_score` dominates (mean \|SHAP\| 0.214 / 0.261, ~4× next) |
| Accuracy ≥ 0.58, > random, > persistence | `VERIFIED` | t+7 0.710 vs persistence 0.290; t+14 0.713 vs 0.372 |
| Binomial p < 0.01 at actual scored N | `VERIFIED` | p = 9.2e-8 (n=155), 7.0e-7 (n=129) |
| MODEL_CARD.md | `VERIFIED` | every field filled, three-way table, full run history |
| Notebook runs top-to-bottom | `VERIFIED live` | nbclient, all cells, zero errors, clean PASS lines |

**How it got there: three runs, all recorded** (ADR-41, ADR-42, MODEL_CARD):

1. First run (defective code): FAIL. t+7 0.506 vs persistence 0.608, n=423;
   t+14 0.572 vs 0.635, n=416.
2. After ADR-41's defect fix: FAIL. t+7 0.516 (n=155), t+14 0.543 (n=129).
   Persistence fell to 0.290 / 0.372, so the change *reverses*.
3. ADR-35's **single** re-check pass (ADR-42). One change, decided and
   written down before the run, justified on training-only evidence
   (corr(level_t, y_h) = −0.644 / −0.704 pre-2023): the level `ciai_score`
   at t becomes a feature. Result: PASS. **The pass is spent.** No
   hyperparameter, window, target, split or bar was touched, and nothing
   further was tried.

**Corrections to the record this session:**

- **The coverage assessment's 423/416 "scored rows" were counted under the
  defective target.** The real scored n is 155/129.
- **ADR-35's sentence "below 231 the gate is unreachable at any model
  quality" is wrong.** 231 is the threshold for a model *at exactly the 0.58
  bar*. A 0.71 model clears p<0.01 at n=155. I repeated the error in ADR-42's
  first draft. Both now carry a correction note. Notebook 03 also printed a
  contradictory "UNDERPOWERED" line beside each PASS; its logic now requires
  that significance actually missed.

**Disclosure (not a gate; `scripts/phase3_disclosures.py`):** `sign(-level)`
scores 0.729/0.775, anti-persistence 0.710/0.628, revert-to-28d-mean
0.703/0.698. The model agrees with `sign(-level)` on 80%/81% of rows. A
pre-2023-only wind fit barely changes slopes or results, so the full-span
wind fit's mild look-ahead is not what drives the PASS.

### Phase 4 — Validation — **honest null, DoD met via the stopping rule**

| Item | Status | Evidence |
|---|---|---|
| `china_pmi.csv` with both series | `VERIFIED` | prior session (B4) |
| Pearson r at lags −3..+3 with p | `VERIFIED` | both series, printed tables in notebook 04 |
| `lead_lag.html` | `VERIFIED` | written |
| ≥1 lag p < 0.05 on NBS | **`NOT MET`** | best lag 0, r = 0.208, p = 0.065. Caixin best +2, r = 0.151, p = 0.188 |
| n_lags_tested + 14-correlation disclosure | `VERIFIED` | in notebook output and MODEL_CARD |
| Null documented after one re-check | `VERIFIED` | `scripts/phase4_recheck.py`: baseline and wind correction recomputed independently, match exactly (0 / ≤4.4e-16). Null shipped, iteration stopped |
| Notebook runs top-to-bottom | `VERIFIED live` | nbclient, zero errors |

Interpretive note, recorded in MODEL_CARD as a possible *pre-registered*
follow-up and **not** acted on: PMI is a month-on-month diffusion index,
while CIAI is a deviation from a multi-year same-week baseline, so a direct
comparison mixes a change measure with a level measure. Changing the
transformation now would be exactly the post-hoc iteration ADR-13 forbids.

### Phase 5 — Dashboard — **every item met**

| Item | Status | Evidence |
|---|---|---|
| ROI map, latest corrected anomaly at centroids | `VERIFIED` | 4 markers, rendered and viewed in a browser |
| CIAI vs PMI dual axis, COVID + LNY annotated | `VERIFIED` | rendered. Cosmetic: the "COVID shutdown" label overlaps "LNY 2020" |
| SHAP summary embedded | `VERIFIED` | rendered, t+7 |
| Self-contained | `VERIFIED` | 0 `<script src>`, 0 external link/img/iframe, plotly bundle inlined once |
| Notebook runs top-to-bottom | `VERIFIED live` | nbclient, zero errors. Notebook 05's SHAP matrix updated to drop only `date` (ADR-42) |

---

## §4 — Open items

- ~~**Merge**~~: done (PRs #2 and #3, above). Tagging a release is still
  open, and it is the user's call.
- **Upgrading dependencies** now means moving `exclude-newer` in
  `pyproject.toml` forward and regenerating the lock (ADR-43). It is a
  deliberate change, never a side effect.
- **P0-1 Colab install check**: open, non-blocking.
- **Dashboard label overlap** (COVID vs LNY 2020): cosmetic, in
  `viz.make_timeseries`, deliberately not touched.
- **ADR-35's held-out-validation-split alternative** was rejected for sample
  size. That still holds: training has only 191/201 rows.

## §5 — Instructions to the next instance

- Read this file, then ADR-41 and ADR-42 (end of
  `docs/architecture_decisions.md`) and `outputs/models/MODEL_CARD.md`.
- **Do not run another Phase 3 re-check pass.** ADR-35 allows one, and it was
  spent on ADR-42. **Do not re-iterate Phase 4.** ADR-13's stopping rule
  fired.
- Do not reword the mean-reversion disclosure, the Phase 4 null, or the LNY
  partial finding into a cleaner story.
- The lesson from this session generalises the prior one. **Code that is
  correct on contiguous, fully covered fixtures can be wrong on real data
  with holes.** Any new code that shifts, lags or aligns by position on a
  filtered frame should be checked against real dates, not just fixtures.
