"""Bounded live rehearsal of ``acquisition.run_batch_loop``. Requires real
credentials.

Deliberately NOT a pytest test: it needs live credentials, network access, and
a few megabytes of real transfer, so it must never run in CI. Everything in
``tests/`` runs against synthetic NetCDF fixtures written by the test author
and, since the sequencing extraction, against monkeypatched collaborators of
``run_batch_loop`` itself; this script is the only thing that has ever run
that exact function against a real download.

**v2, replacing v1's hand-rolled loop.** v1 (2026-08-19) proved partials
equivalence, crash/resume, and free-space accounting — but against a
hand-written replica of the batch sequence, not the function that ships.
``run_batch_loop`` did not exist yet. It does now (ADR-40), and a hand-rolled
replica can drift from it exactly the way v1's own crash/resume proof once
drifted from ``select_downloaded`` (found and fixed 2026-08-21). This script
calls ``acquisition.run_batch_loop`` directly — there is no second copy of the
sequencing here at all.

**The reason this version exists**, not just a refactor of v1: a crash between
recording the manifest and deleting the *final* batch left ``pending`` empty on
resume, so the loop body — where the orphan sweep lived — never ran again.
Files from that batch (~117 GiB at full scale) would have orphaned
*permanently*. Fixed 2026-08-21 by sweeping once, unconditionally, before the
per-batch loop even checks what is pending. That fix has never touched a real
crashed batch. This script is what does that.

**Scope, and it is exactly three scenes.** Downloaded once, for real, into
``data/rehearsal/``, which is deleted entirely when this script exits — success
or failure. ``data/raw/`` and ``data/processed/`` are never written to. This
does **not** authorize the full acquisition (B1); it is the last technical
question about the batch loop answered against real data.

**How three scenes stretch to cover eight proofs without a second download.**
The one real network fetch happens inside a *crash-injected* live call to
``run_batch_loop`` — the crash IS the point, so there is no "clean" live run to
waste separately. Every downloaded byte is captured into a pristine cache the
instant it lands (before anything can delete or orphan it), and every other
scenario in this script — the clean reference collapse, the interior crash
points v1 already proved, the partials-vs-unbatched check — replays from that
cache through a network-free stand-in for ``bulk_download``. Only the crash
injections change; the collaborator being replaced never does, so the same
`run_batch_loop` call graph is exercised in every scenario.

**How the crash is injected**, per this session's authorization: by
monkeypatching a collaborator ``run_batch_loop`` calls (``bulk_download``,
``delete_batch_files``, ``record_acquired``), the same technique
``tests/test_acquisition.py``'s sequencing harness already uses. No test-only
branch, flag, or environment variable exists inside ``src/acquisition.py`` for
this. If a crash point had turned out to be uninjectable this way, that would
itself be a finding about where the function's seams are — it was not.

**The mutation check does not edit `src/acquisition.py`.** With nothing
pending on resume (every scene already manifested), ``run_batch_loop`` calls
``sweep_orphaned_scenes`` exactly once — the unconditional pre-loop call; the
in-loop call site is dead code for that specific invocation, since the
``for`` body never executes. Monkeypatching the whole function to a no-op is
therefore behaviourally identical, for this one resume call, to the pre-fix
code that lacked the pre-loop sweep — without touching any file.

Run from the repo root, with a populated ``.env``::

    python scripts/rehearse_batch_loop.py
"""

from __future__ import annotations

import logging
import shutil
import sys
import tempfile
from dataclasses import fields
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable

import pandas as pd
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import src.acquisition as acquisition  # noqa: E402
import src.raster as raster  # noqa: E402
from src.auth import get_cdse_token, load_env  # noqa: E402
from src.config import ModelParams, load_model_params, load_rois  # noqa: E402

REHEARSAL_DIR = REPO_ROOT / "data" / "rehearsal"
LIVE_DIR = REHEARSAL_DIR / "live"
PRISTINE_DIR = REHEARSAL_DIR / "pristine"
CLEAN_DIR = REHEARSAL_DIR / "clean"
CRASH_DOWNLOAD_DIR = REHEARSAL_DIR / "crash_download"
CRASH_MANIFEST_DIR = REHEARSAL_DIR / "crash_manifest"

# The catalogue window this searches for the combined same-date-pair +
# straddle shape described in the module docstring: one scene on an earlier
# date, two scenes (same ROI) on the next date. See select_scenes().
SEARCH_WINDOW = ("2019-03-01", "2019-03-06")

SCENE_COUNT = 3
REHEARSAL_BATCH_SCENES = 2  # 3 scenes -> batches of [2, 1]; batch 2 is LAST.

# Two different tolerances, because two different things are being measured
# (unchanged reasoning from v1, re-measured on this host below).
BYTE_TOLERANCE = 1024 * 1024
VOLUME_TOLERANCE = 512 * 1024 * 1024

LOGGER = logging.getLogger(__name__)

_results: list[tuple[bool, str]] = []
_findings: list[str] = []


def _check(passed: bool, message: str) -> None:
    """Record and print one verification outcome."""
    _results.append((passed, message))
    print(f"  [{'PASS' if passed else 'FAIL'}] {message}")


def _skip(message: str) -> None:
    """Record something observed but not asserted on."""
    _findings.append(message)
    print(f"  [NOTE] {message}")


def _banner(text: str) -> None:
    print(f"\n{'=' * 72}\n{text}\n{'=' * 72}")


def _free_bytes() -> int:
    return int(shutil.disk_usage(REPO_ROOT).free)


def _rehearsal_params(tmp_dir: Path) -> ModelParams:
    """Load config with ``acquisition_batch_scenes`` overridden, via a temp
    file. ``config/model_params.yaml`` is never edited (ADR-14's ``path``
    override, same as v1)."""
    shipped = load_model_params()
    raw: dict = {}
    for field in fields(ModelParams):
        value = getattr(shipped, field.name)
        if isinstance(value, tuple):
            value = list(value)
        elif isinstance(value, MappingProxyType):
            value = dict(value)
        raw[field.name] = value
    raw["acquisition_batch_scenes"] = REHEARSAL_BATCH_SCENES

    path = tmp_dir / "rehearsal_params.yaml"
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return load_model_params(path)


def select_scenes(token: str, rois: dict) -> list[dict]:
    """Choose three scenes giving BOTH v1's hard cases in one shape.

    One scene on an earlier date, then two same-ROI scenes on the very next
    date. Sorted into ``(date, name)`` order and split at
    ``REHEARSAL_BATCH_SCENES = 2``, that is:

        batch 1 = [day-1 scene, day-2 scene A]
        batch 2 = [day-2 scene B]

    day-2 scene A and day-2 scene B are the same-date pair (Task 2 priority
    1); they also straddle the batch boundary (Task 2 priority 2), since one
    lands in batch 1 and the other in batch 2. Both priorities are satisfied
    simultaneously rather than traded off.

    Raises:
        SystemExit: If no such arrangement exists in :data:`SEARCH_WINDOW`.
    """
    _banner("SCENE SELECTION")
    probe = rois["BTH"].as_dict()
    scenes = acquisition.query_scenes(probe, *SEARCH_WINDOW, token)

    by_date: dict[str, list[dict]] = {}
    for scene in scenes:
        by_date.setdefault(scene["date"], []).append(scene)

    dates = sorted(by_date)
    chosen: list[dict] | None = None
    for i in range(len(dates) - 1):
        earlier, later = dates[i], dates[i + 1]
        pair = sorted(by_date[later], key=lambda s: s["name"])
        if len(by_date[earlier]) >= 1 and len(pair) >= 2:
            chosen = [
                sorted(by_date[earlier], key=lambda s: s["name"])[0],
                pair[0],
                pair[1],
            ]
            break

    if chosen is None:
        print(
            f"  No day-then-pair arrangement found over BTH in "
            f"{SEARCH_WINDOW[0]}..{SEARCH_WINDOW[1]}. Dates queried: {dates}"
        )
        raise SystemExit(
            "STOPPING: no straddling arrangement exists in this window. Per "
            "the task's stop condition, reporting rather than downloading "
            "an unrepresentative set."
        )

    print(f"  {SCENE_COUNT} scenes selected, in the order plan_batches will split:\n")
    print(f"  {'#':<3}{'date':<12}{'mode':<6}{'MB':>7}  name")
    for index, scene in enumerate(chosen):
        mode = scene["name"].split("_")[1]
        print(
            f"  {index:<3}{scene['date']:<12}{mode:<6}"
            f"{scene['content_length'] / 1e6:>7.0f}  {scene['name']}"
        )
    batches = acquisition.plan_batches(chosen, REHEARSAL_BATCH_SCENES)
    print(f"\n  batch sizes: {[len(b) for b in batches]}")
    straddling = {s["date"] for s in batches[0]} & {s["date"] for s in batches[1]}
    _check(
        bool(straddling),
        f"a UTC date straddles the batch boundary ({', '.join(sorted(straddling))}) "
        "— the multi-batch contribution path is exercised",
    )
    _check(
        (
            len(straddling) == 1
            and len(by_date[dates[dates.index(list(straddling)[0])]]) >= 2
            if straddling
            else False
        ),
        "the straddling date also carries >=2 scenes over the same ROI — the "
        "pixel-count-weighted merge is exercised too, not traded off",
    )
    print(f"\n  total to download: {acquisition.batch_bytes(chosen) / 1e6:.1f} MB")
    return chosen


def prove_guard(dest_dir: Path) -> None:
    """§5.2c (part) — the free-space guard, independent of any scene."""
    _banner("PROOF — the free-space guard fires, and permits what fits")
    probe = [{"name": "x", "content_length": 10 * 1024**3}]  # a fake 10 GiB "batch"
    free = _free_bytes()
    try:
        acquisition.require_free_space(probe, dest_dir, margin_bytes=free)
        _check(False, "guard did NOT fire on an impossible requirement")
    except OSError as exc:
        _check(True, "guard raised OSError rather than proceeding")
        _check("will not fit" in str(exc), "message names the shortfall")
    try:
        acquisition.require_free_space(probe, dest_dir, margin_bytes=0)
        _check(True, "guard permits a batch that genuinely fits")
    except OSError as exc:
        _check(False, f"guard wrongly blocked a batch that fits: {exc}")


class _InjectedCrash(Exception):
    """A crash planted at one collaborator ``run_batch_loop`` calls."""


def _copy_into(scene: dict, source: Path, dest_dir: Path) -> Path:
    target = acquisition.scene_path(scene, dest_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    return target


def _pristine_path(scene: dict) -> Path:
    return PRISTINE_DIR / scene["name"]


def run_live_crash_on_last_batch(
    scenes: list[dict], rois: dict, env: dict, params: ModelParams
) -> tuple[dict, dict]:
    """The reason this rehearsal exists: a REAL download, crashed on batch 2.

    ``bulk_download`` is wrapped, not replaced: it calls the real one (a
    genuine network fetch) and, for every byte it returns, copies it into the
    pristine cache before anything downstream can touch it — so the cache is
    populated regardless of what the crash does afterward. ``delete_batch_files``
    is wrapped to behave normally on every call except the second, which is
    batch 2 for this scene/batch-size shape (3 scenes at batch_scenes=2 is
    always exactly two batches) — there it raises instead of deleting,
    simulating a crash after the manifest write and before the delete.

    Returns:
        ``(manifest_before_resume, orphan_sizes)`` — the second is
        ``{scene_name: bytes}`` for whatever the crash left on disk, read
        BEFORE any cleanup, for later comparison.
    """
    _banner("LIVE RUN — real download, crashed on the LAST batch")
    manifest_path = LIVE_DIR / "manifest.parquet"
    partials_path = LIVE_DIR / "partials.parquet"
    raw_dir = LIVE_DIR / "raw"

    real_bulk_download = acquisition.bulk_download
    real_delete_batch_files = acquisition.delete_batch_files
    delete_calls = {"n": 0}
    downloaded_bytes = {"total": 0}

    def wrapped_bulk_download(
        batch: list[dict],
        dest_dir: Path,
        token: str,
        *,
        rate_limit_per_hour: int,
        token_provider: Callable[[], str] | None = None,
    ) -> list[Path]:
        saved = real_bulk_download(
            batch,
            dest_dir,
            token,
            rate_limit_per_hour=rate_limit_per_hour,
            token_provider=token_provider,
        )
        by_path = {acquisition.scene_path(s, dest_dir): s for s in batch}
        for path in saved:
            downloaded_bytes["total"] += path.stat().st_size
            scene = by_path[path]
            cached = _pristine_path(scene)
            if not cached.exists():
                PRISTINE_DIR.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, cached)
        return saved

    def wrapped_delete_batch_files(batch_scenes_arg: list[dict], dest_dir: Path) -> int:
        delete_calls["n"] += 1
        if delete_calls["n"] == 2:
            raise _InjectedCrash(
                "simulated crash: manifest written, deletion never happens"
            )
        return real_delete_batch_files(batch_scenes_arg, dest_dir)

    acquisition.bulk_download = wrapped_bulk_download
    acquisition.delete_batch_files = wrapped_delete_batch_files
    try:
        env_local = env
        try:
            acquisition.run_batch_loop(
                scenes,
                raw_dir,
                token_provider=lambda: get_cdse_token(
                    env_local["CDSE_USERNAME"], env_local["CDSE_PASSWORD"]
                ),
                manifest_path=manifest_path,
                partials_path=partials_path,
                rois=rois,
                batch_scenes=REHEARSAL_BATCH_SCENES,
                free_space_margin_gib=0,
                rate_limit_per_hour=params.cdse_rate_limit_per_hour,
            )
            _check(False, "the live run did NOT crash — the injected fault never fired")
        except _InjectedCrash:
            _check(True, "the live run crashed as injected, after the manifest write")
    finally:
        acquisition.bulk_download = real_bulk_download
        acquisition.delete_batch_files = real_delete_batch_files

    manifest = acquisition.load_manifest(manifest_path)
    pending = acquisition.unacquired(scenes, manifest)
    _check(
        len(pending) == 0,
        f"pending is empty on resume ({len(pending)} left) — every scene is "
        "manifested, which is the bug's precondition",
    )

    orphans = sorted(raw_dir.glob("*.nc")) if raw_dir.is_dir() else []
    orphan_sizes = {p.name: p.stat().st_size for p in orphans}
    _check(
        len(orphans) == 1,
        f"exactly one orphaned file remains on disk after the crash "
        f"({len(orphans)} found: {[p.name for p in orphans]})",
    )
    for name, size in orphan_sizes.items():
        print(f"  orphaned: {name} ({size / 1e6:.1f} MB)")

    expected = acquisition.batch_bytes(scenes)
    _check(
        abs(downloaded_bytes["total"] - expected) <= BYTE_TOLERANCE,
        f"downloaded bytes ({downloaded_bytes['total']:,}) match the catalogue "
        f"ContentLength sum ({expected:,}) within {BYTE_TOLERANCE:,}",
    )
    return {"manifest_path": manifest_path, "raw_dir": raw_dir}, orphan_sizes


def mutation_check(
    manifest_path: Path, raw_dir: Path, orphan_sizes: dict[str, int]
) -> None:
    """Prove the fix matters: neuter the presweep, confirm the orphan survives.

    See the module docstring for why monkeypatching the whole function is
    equivalent to removing just the pre-loop call, for this specific resume
    (nothing is pending, so the in-loop call site never executes anyway).
    """
    _banner("MUTATION CHECK — reverting the fix must break this rehearsal")
    real_sweep = acquisition.sweep_orphaned_scenes
    acquisition.sweep_orphaned_scenes = lambda dest_dir, manifest: 0
    try:
        acquisition.run_batch_loop(
            [],  # irrelevant: pending is already empty; batches == [] either way
            raw_dir,
            token_provider=lambda: "unused",
            manifest_path=manifest_path,
            partials_path=LIVE_DIR / "partials.parquet",
            rois={},
            batch_scenes=REHEARSAL_BATCH_SCENES,
            free_space_margin_gib=0,
            rate_limit_per_hour=100,
        )
    finally:
        acquisition.sweep_orphaned_scenes = real_sweep

    still_there = {p.name: p.stat().st_size for p in raw_dir.glob("*.nc")}
    _check(
        still_there == orphan_sizes,
        "WITHOUT the pre-loop sweep, the orphaned file(s) survive resume — "
        "reverting the fix reproduces the original bug, so this rehearsal "
        "would have failed against the pre-fix code",
    )


def real_resume_and_sweep(
    manifest_path: Path, raw_dir: Path, orphan_sizes: dict[str, int]
) -> None:
    """The fix restored: resume again and confirm the sweep actually reclaims."""
    _banner("REAL RESUME — the fix restored")
    handler_records: list[str] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            handler_records.append(record.getMessage())

    capture = _Capture()
    logging.getLogger("src.acquisition").addHandler(capture)
    logging.getLogger("src.acquisition").setLevel(logging.INFO)
    try:
        summary = acquisition.run_batch_loop(
            [],
            raw_dir,
            token_provider=lambda: "unused",
            manifest_path=manifest_path,
            partials_path=LIVE_DIR / "partials.parquet",
            rois={},
            batch_scenes=REHEARSAL_BATCH_SCENES,
            free_space_margin_gib=0,
            rate_limit_per_hour=100,
        )
    finally:
        logging.getLogger("src.acquisition").removeHandler(capture)

    remaining = list(raw_dir.glob("*.nc"))
    _check(not remaining, f"the orphaned file(s) are gone after resume ({remaining})")
    expected_swept = sum(orphan_sizes.values())
    _check(
        abs(summary["bytes_swept"] - expected_swept) <= BYTE_TOLERANCE,
        f"bytes_swept ({summary['bytes_swept']:,}) matches the orphan's real "
        f"size ({expected_swept:,}) within {BYTE_TOLERANCE:,}",
    )
    for name in orphan_sizes:
        named = any(name in message for message in handler_records)
        _check(named, f"the sweep's audit log names the file it removed ({name})")


def build_clean_reference(
    scenes: list[dict], rois: dict, params: ModelParams
) -> pd.DataFrame:
    """Replay from the pristine cache through the REAL loop, uncrashed.

    ``bulk_download`` is fully replaced (not wrapped) with a network-free
    stand-in that copies pristine bytes into place — every other collaborator
    is the genuine article, so this exercises all seven steps of the real
    function for both batches, without a second network fetch.
    """
    _banner("CLEAN REFERENCE — replayed from cache, uncrashed")
    manifest_path = CLEAN_DIR / "manifest.parquet"
    partials_path = CLEAN_DIR / "partials.parquet"
    raw_dir = CLEAN_DIR / "raw"

    def replay_bulk_download(
        batch: list[dict],
        dest_dir: Path,
        token: str,
        *,
        rate_limit_per_hour: int,
        token_provider: Callable[[], str] | None = None,
    ) -> list[Path]:
        del token, rate_limit_per_hour, token_provider
        return [_copy_into(s, _pristine_path(s), dest_dir) for s in batch]

    real_bulk_download = acquisition.bulk_download
    acquisition.bulk_download = replay_bulk_download
    try:
        summary = acquisition.run_batch_loop(
            scenes,
            raw_dir,
            token_provider=lambda: "unused",
            manifest_path=manifest_path,
            partials_path=partials_path,
            rois=rois,
            batch_scenes=REHEARSAL_BATCH_SCENES,
            free_space_margin_gib=0,
            rate_limit_per_hour=params.cdse_rate_limit_per_hour,
        )
    finally:
        acquisition.bulk_download = real_bulk_download

    _check(summary["batches_processed"] == 2, "clean replay processed both batches")
    _check(summary["scenes_deferred"] == 0, "clean replay deferred nothing")
    freed_ok = (
        abs(summary["bytes_freed"] - acquisition.batch_bytes(scenes)) <= BYTE_TOLERANCE
    )
    _check(
        freed_ok,
        f"deletion returns the bytes it should ({summary['bytes_freed']:,} vs "
        f"{acquisition.batch_bytes(scenes):,} within {BYTE_TOLERANCE:,})",
    )

    return raster.collapse_partials(
        pd.read_parquet(partials_path),
        max_gap_interpolation_days=params.max_gap_interpolation_days,
        dest=CLEAN_DIR / "daily.parquet",
    )


def prove_partials_match_unbatched(
    scenes: list[dict], rois: dict, params: ModelParams, clean: pd.DataFrame
) -> None:
    """§5.2a — partials vs the unbatched path, on the real pristine NetCDF."""
    _banner("PROOF — partials match the unbatched path on real NetCDF")
    unbatched_dir = REHEARSAL_DIR / "unbatched"
    pristine_paths = [_pristine_path(s) for s in scenes]
    unbatched = raster.build_no2_daily(
        pristine_paths,
        rois,
        max_gap_interpolation_days=params.max_gap_interpolation_days,
        dest=unbatched_dir / "daily.parquet",
    )
    try:
        pd.testing.assert_frame_equal(unbatched, clean, rtol=1e-12)
        _check(
            True, "unbatched and batched-clean-replay frames match within rtol=1e-12"
        )
    except AssertionError as exc:
        _check(False, f"FRAMES DIVERGE: {exc}")


def prove_crash_during_download(
    scenes: list[dict], rois: dict, params: ModelParams, clean: pd.DataFrame
) -> None:
    """§5.2b (1/2) — a crash mid-download of batch 1 (2 scenes), then resume."""
    _banner("PROOF — crash during download, then resume")
    manifest_path = CRASH_DOWNLOAD_DIR / "manifest.parquet"
    partials_path = CRASH_DOWNLOAD_DIR / "partials.parquet"
    raw_dir = CRASH_DOWNLOAD_DIR / "raw"
    fired = {"once": False}

    def crashing_bulk_download(
        batch: list[dict],
        dest_dir: Path,
        token: str,
        *,
        rate_limit_per_hour: int,
        token_provider: Callable[[], str] | None = None,
    ) -> list[Path]:
        del token, rate_limit_per_hour, token_provider
        if not fired["once"] and len(batch) == 2:
            fired["once"] = True
            _copy_into(batch[0], _pristine_path(batch[0]), dest_dir)
            raise _InjectedCrash("crash mid-batch: one scene landed, one did not")
        return [_copy_into(s, _pristine_path(s), dest_dir) for s in batch]

    real_bulk_download = acquisition.bulk_download
    acquisition.bulk_download = crashing_bulk_download
    try:
        try:
            acquisition.run_batch_loop(
                scenes,
                raw_dir,
                token_provider=lambda: "unused",
                manifest_path=manifest_path,
                partials_path=partials_path,
                rois=rois,
                batch_scenes=REHEARSAL_BATCH_SCENES,
                free_space_margin_gib=0,
                rate_limit_per_hour=params.cdse_rate_limit_per_hour,
            )
            _check(False, "download crash did not fire")
        except _InjectedCrash:
            _check(True, "crashed mid-download as injected")

        manifest = acquisition.load_manifest(manifest_path)
        _check(
            manifest.empty, "nothing manifested — the crashed batch recorded nothing"
        )
        partials_df = (
            pd.read_parquet(partials_path) if partials_path.exists() else pd.DataFrame()
        )
        _check(partials_df.empty, "nothing appended to partials — no partial credit")

        summary = acquisition.run_batch_loop(
            scenes,
            raw_dir,
            token_provider=lambda: "unused",
            manifest_path=manifest_path,
            partials_path=partials_path,
            rois=rois,
            batch_scenes=REHEARSAL_BATCH_SCENES,
            free_space_margin_gib=0,
            rate_limit_per_hour=params.cdse_rate_limit_per_hour,
        )
        _check(
            summary["scenes_already_acquired"] == 0,
            "resume found nothing pre-acquired (the crashed batch left no trace "
            "to under-skip)",
        )
    finally:
        acquisition.bulk_download = real_bulk_download

    resumed = raster.collapse_partials(
        pd.read_parquet(partials_path),
        max_gap_interpolation_days=params.max_gap_interpolation_days,
        dest=CRASH_DOWNLOAD_DIR / "daily.parquet",
    )
    try:
        pd.testing.assert_frame_equal(resumed, clean, rtol=1e-12)
        _check(True, "resumed collapse matches the clean reference within rtol=1e-12")
    except AssertionError as exc:
        _check(False, f"RESUMED RESULT DIFFERS: {exc}")


def prove_crash_between_partials_and_manifest(
    scenes: list[dict], rois: dict, params: ModelParams, clean: pd.DataFrame
) -> None:
    """§5.2b (2/2) — the 8bb4cf2 double-count scenario, replayed for real."""
    _banner("PROOF — crash between partials append and manifest write")
    manifest_path = CRASH_MANIFEST_DIR / "manifest.parquet"
    partials_path = CRASH_MANIFEST_DIR / "partials.parquet"
    raw_dir = CRASH_MANIFEST_DIR / "raw"
    calls = {"n": 0}
    real_record_acquired = acquisition.record_acquired

    def crashing_record_acquired(
        recorded: list[dict], path: Path | None = None
    ) -> Path:
        calls["n"] += 1
        if calls["n"] == 1:
            raise _InjectedCrash("crash: partials on disk, manifest not written")
        return real_record_acquired(recorded, path)

    def replay_bulk_download(
        batch: list[dict],
        dest_dir: Path,
        token: str,
        *,
        rate_limit_per_hour: int,
        token_provider: Callable[[], str] | None = None,
    ) -> list[Path]:
        del token, rate_limit_per_hour, token_provider
        return [_copy_into(s, _pristine_path(s), dest_dir) for s in batch]

    real_bulk_download = acquisition.bulk_download
    acquisition.bulk_download = replay_bulk_download
    acquisition.record_acquired = crashing_record_acquired
    try:
        try:
            acquisition.run_batch_loop(
                scenes,
                raw_dir,
                token_provider=lambda: "unused",
                manifest_path=manifest_path,
                partials_path=partials_path,
                rois=rois,
                batch_scenes=REHEARSAL_BATCH_SCENES,
                free_space_margin_gib=0,
                rate_limit_per_hour=params.cdse_rate_limit_per_hour,
            )
            _check(False, "manifest-write crash did not fire")
        except _InjectedCrash:
            _check(True, "crashed between partials and manifest as injected")

        manifest = acquisition.load_manifest(manifest_path)
        _check(manifest.empty, "the manifest write never landed")
        partials_df = pd.read_parquet(partials_path)
        _check(not partials_df.empty, "but the partials WERE appended before the crash")
    finally:
        acquisition.bulk_download = real_bulk_download
        acquisition.record_acquired = real_record_acquired

    acquisition.bulk_download = replay_bulk_download
    try:
        acquisition.run_batch_loop(
            scenes,
            raw_dir,
            token_provider=lambda: "unused",
            manifest_path=manifest_path,
            partials_path=partials_path,
            rois=rois,
            batch_scenes=REHEARSAL_BATCH_SCENES,
            free_space_margin_gib=0,
            rate_limit_per_hour=params.cdse_rate_limit_per_hour,
        )
    finally:
        acquisition.bulk_download = real_bulk_download

    resumed = raster.collapse_partials(
        pd.read_parquet(partials_path),
        max_gap_interpolation_days=params.max_gap_interpolation_days,
        dest=CRASH_MANIFEST_DIR / "daily.parquet",
    )
    try:
        pd.testing.assert_frame_equal(resumed, clean, rtol=1e-12)
        _check(
            True,
            "resumed collapse matches the clean reference within rtol=1e-12 — "
            "no double-count from the re-processed batch's partials being "
            "appended twice (append_partials' scene_name dedup absorbs it)",
        )
    except AssertionError as exc:
        _check(False, f"DOUBLE-COUNT REPRODUCED: {exc}")


def main() -> None:
    baseline_free = _free_bytes()
    raw_before = sorted(p.name for p in (REPO_ROOT / "data" / "raw").iterdir())
    processed_before = {
        p.name: p.stat().st_mtime for p in (REPO_ROOT / "data" / "processed").iterdir()
    }
    print(
        f"Baseline free space: {baseline_free:,} bytes "
        f"({baseline_free / 1024**3:.2f} GiB)"
    )
    print(f"data/raw/ holds {len(raw_before)} entries — must be identical at exit")

    env = load_env()
    token = get_cdse_token(env["CDSE_USERNAME"], env["CDSE_PASSWORD"])
    print(f"Authenticated with CDSE (token: {len(token)} chars, not shown)")
    rois = load_rois()

    try:
        with tempfile.TemporaryDirectory() as tmp:
            params = _rehearsal_params(Path(tmp))
            print(
                f"Config loaded via path override: acquisition_batch_scenes="
                f"{params.acquisition_batch_scenes} (config/model_params.yaml "
                "untouched)"
            )
            REHEARSAL_DIR.mkdir(parents=True, exist_ok=True)

            scenes = select_scenes(token, rois)
            prove_guard(LIVE_DIR / "raw")

            state, orphan_sizes = run_live_crash_on_last_batch(
                scenes, rois, env, params
            )
            mutation_check(state["manifest_path"], state["raw_dir"], orphan_sizes)
            real_resume_and_sweep(
                state["manifest_path"], state["raw_dir"], orphan_sizes
            )

            clean = build_clean_reference(scenes, rois, params)
            prove_partials_match_unbatched(scenes, rois, params, clean)
            prove_crash_during_download(scenes, rois, params, clean)
            prove_crash_between_partials_and_manifest(scenes, rois, params, clean)
    finally:
        if REHEARSAL_DIR.exists():
            shutil.rmtree(REHEARSAL_DIR)
        print(f"\nRemoved {REHEARSAL_DIR} entirely.")

    _banner("CLEANUP AND AUTHORIZATION AUDIT")
    raw_after = sorted(p.name for p in (REPO_ROOT / "data" / "raw").iterdir())
    processed_after = {
        p.name: p.stat().st_mtime for p in (REPO_ROOT / "data" / "processed").iterdir()
    }
    final_free = _free_bytes()

    _check(raw_after == raw_before, f"data/raw/ unchanged ({len(raw_after)} entries)")
    _check(
        processed_after == processed_before,
        "data/processed/ untouched (same files, same mtimes)",
    )
    _check(not REHEARSAL_DIR.exists(), "data/rehearsal/ removed")
    _check(
        abs(final_free - baseline_free) <= VOLUME_TOLERANCE,
        f"free space returned to baseline within {VOLUME_TOLERANCE:,} "
        f"(delta {final_free - baseline_free:+,} bytes — host drift, not the "
        "rehearsal)",
    )

    failures = [message for passed, message in _results if not passed]
    _banner(
        f"{len(_results) - len(failures)}/{len(_results)} checks passed"
        + (
            "  — run_batch_loop is sound on real data, crashed on the last batch."
            if not failures
            else ""
        )
    )
    if _findings:
        print("Findings for the handoff (observed, not asserted on):")
        for message in _findings:
            print(f"  - {message}")
    if failures:
        print("\nFailing checks:")
        for message in failures:
            print(f"  - {message}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
