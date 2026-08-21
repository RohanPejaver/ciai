"""Bounded live rehearsal of ADR-36's batch loop. Requires real credentials.

Deliberately NOT a pytest test: it needs live credentials, network access, and
several gigabytes of transfer, so it must never run in CI. Everything in
``tests/`` runs against synthetic NetCDF fixtures written by the test author;
this script exists to confirm those fixtures still describe what the satellite
actually produces.

ADR-36 restructured acquisition into batches that end in a deletion, and the
next thing to run it is a ~46-hour unattended job across ~23 batches. Three
claims cannot be checked against fixtures:

1. **Partials match the unbatched path on real data.** The fixture equivalence
   test uses pixel counts and QA masks a test author invented. This repeats it
   against whatever the satellite produced.
2. **The manifest survives a crash at the worst moment** — after the partials
   are written and before the deletion — without losing or double-counting an
   observation.
3. **Free-space accounting matches reality**, and the guard that stands between
   a 46-hour run and a full volume actually fires.

**Scope, and it is narrow.** Exactly five scenes are downloaded, into
``data/rehearsal/``, which is deleted at the end. ``data/raw/`` and
``data/processed/`` are never written to. This does **not** authorize the full
acquisition (B1); it removes the last technical reason to hesitate about it.

Run from the repo root, with a populated ``.env``::

    python scripts/rehearse_batch_loop.py

One deliberate deviation from the brief that commissioned this script: it
overrides ``acquisition_batch_scenes`` to **3**, not 5. Five scenes in one batch
of five never straddles a batch boundary, and the straddle is the single thing
batching threatens. 3 yields batches of 3 and 2, which is the split the proofs
actually require.
"""

from __future__ import annotations

import logging
import os
import shutil
import sys
import tempfile
from dataclasses import fields
from pathlib import Path
from types import MappingProxyType

import pandas as pd
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.acquisition import (  # noqa: E402
    batch_bytes,
    bulk_download,
    delete_batch_files,
    load_manifest,
    plan_batches,
    query_scenes,
    record_acquired,
    require_free_space,
    select_downloaded,
    sweep_orphaned_scenes,
    unacquired,
)
from src.auth import get_cdse_token, load_env  # noqa: E402
from src.config import ModelParams, load_model_params, load_rois  # noqa: E402
from src.raster import (  # noqa: E402
    append_partials,
    build_no2_daily,
    build_scene_partials,
    collapse_partials,
)

REHEARSAL_DIR = REPO_ROOT / "data" / "rehearsal"
RAW_DIR = REHEARSAL_DIR / "raw"

# Scene-selection windows. The RPRO era supplies the same-date pairs that
# exercise the pixel-count-weighted merge; the OFFL window contributes one
# scene so both processing modes ADR-16 requires are put through the reducer.
RPRO_WINDOW = ("2019-03-01", "2019-03-04")
OFFL_WINDOW = ("2024-06-04", "2024-06-05")

# Batches of 3 and 2 — see the module docstring.
REHEARSAL_BATCH_SCENES = 3
SCENE_COUNT = 5

# Two different tolerances, because two different things are being measured.
#
# BYTE_TOLERANCE covers accounting this script controls exactly — bytes written
# against the catalogue's ContentLength sum, and bytes deleted against bytes
# that were on disk. Both come out exact in practice; the allowance is for
# filesystem block rounding, not for slop.
BYTE_TOLERANCE = 1024 * 1024

# VOLUME_TOLERANCE covers whole-volume free space, which this script does NOT
# control. Measured on the host: free space drifts ~1.5 MB in 30 idle seconds
# and 14.3 MB between two readings minutes apart with no rehearsal activity at
# all — macOS snapshots, caches, and logs. A 1 MB bound measured the operating
# system rather than the rehearsal. 512 MB is ~36x the observed drift and still
# comfortably below one scene (~598 MB), so it would still catch a scene that
# failed to delete, which is the failure this check exists to detect.
VOLUME_TOLERANCE = 512 * 1024 * 1024

LOGGER = logging.getLogger(__name__)

_results: list[tuple[bool, str]] = []
_findings: list[str] = []


def _check(passed: bool, message: str) -> None:
    """Record and print one verification outcome."""
    _results.append((passed, message))
    print(f"  [{'PASS' if passed else 'FAIL'}] {message}")


def _skip(message: str) -> None:
    """Record something observed but not asserted on.

    Distinguished from a failure on purpose: an orphaned-file question is a
    finding for the handoff and a decision for the user, not a broken contract.
    """
    _findings.append(message)
    print(f"  [NOTE] {message}")


def _banner(text: str) -> None:
    print(f"\n{'=' * 72}\n{text}\n{'=' * 72}")


def _free_bytes() -> int:
    return int(shutil.disk_usage(REPO_ROOT).free)


def _rehearsal_params(tmp_dir: Path) -> ModelParams:
    """Load config with ``acquisition_batch_scenes`` overridden, via a temp file.

    ``config/model_params.yaml`` is never edited. The values are round-tripped
    through :class:`ModelParams` rather than by re-reading the YAML directly, so
    ``config.py`` stays the only module that parses config (ADR-14), and the
    ``path`` override is the one ``load_model_params`` already documents for
    exactly this use.
    """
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
    """Choose five scenes that exercise the hard cases, not the easy ones.

    Priorities, in the order the brief sets them: at least two scenes over the
    same ROI on the same UTC date (the weighted merge), a date that straddles
    the 3/2 batch boundary (what batching threatens), and both RPRO and OFFL
    processing modes (ADR-16).

    Returns:
        Exactly ``SCENE_COUNT`` scenes in ``(date, name)`` order — the order
        ``plan_batches`` will split.

    Raises:
        SystemExit: If no same-date pair exists in the search windows. The
            rehearsal is not worth running without one.
    """
    _banner("SCENE SELECTION")
    probe = rois["BTH"].as_dict()

    rpro = query_scenes(probe, *RPRO_WINDOW, token)
    by_date: dict[str, list[dict]] = {}
    for scene in rpro:
        by_date.setdefault(scene["date"], []).append(scene)
    pairs = [scenes for scenes in by_date.values() if len(scenes) >= 2]

    if len(pairs) < 2:
        print(
            f"  Only {len(pairs)} same-date pair(s) found over BTH in "
            f"{RPRO_WINDOW[0]}..{RPRO_WINDOW[1]}. Two are needed: one inside a "
            "batch and one straddling the boundary."
        )
        raise SystemExit(
            "STOPPING: no suitable same-date scene pair. The weighted-merge and "
            "straddle proofs cannot run, and the rehearsal is not worth running "
            "without them."
        )

    # Index 0,1 = a pair wholly inside batch 1. Index 2,3 = a pair split across
    # the 3/2 boundary, which is the straddle. Index 4 = the OFFL scene.
    first_pair = sorted(pairs[0], key=lambda s: s["name"])[:2]
    second_pair = sorted(pairs[1], key=lambda s: s["name"])[:2]
    offl = query_scenes(probe, *OFFL_WINDOW, token)
    if not offl:
        raise SystemExit(
            f"STOPPING: no OFFL scene found in {OFFL_WINDOW[0]}..{OFFL_WINDOW[1]}."
        )

    chosen = [*first_pair, *second_pair, offl[0]]
    if len(chosen) != SCENE_COUNT:
        raise SystemExit(f"STOPPING: selected {len(chosen)} scenes, expected 5.")

    print(f"  {SCENE_COUNT} scenes selected, in the order plan_batches will split:\n")
    print(f"  {'#':<3}{'date':<12}{'mode':<6}{'MB':>7}  name")
    for index, scene in enumerate(chosen):
        mode = scene["name"].split("_")[1]
        print(
            f"  {index:<3}{scene['date']:<12}{mode:<6}"
            f"{scene['content_length'] / 1e6:>7.0f}  {scene['name']}"
        )
    batches = plan_batches(chosen, REHEARSAL_BATCH_SCENES)
    print(f"\n  batch sizes: {[len(b) for b in batches]}")

    straddling = {s["date"] for s in batches[0]} & {s["date"] for s in batches[1]}
    _check(
        len(pairs) >= 1 and len(first_pair) == 2,
        f"a same-date pair over one ROI is present ({first_pair[0]['date']}) — "
        "the pixel-count-weighted merge is exercised",
    )
    _check(
        bool(straddling),
        f"a UTC date straddles the batch boundary ({', '.join(sorted(straddling))}) "
        "— batching's hardest case is exercised",
    )
    modes = {s["name"].split("_")[1] for s in chosen}
    _check(
        modes == {"RPRO", "OFFL"},
        f"both processing modes present ({', '.join(sorted(modes))}) — ADR-16",
    )
    print(f"\n  total to download: {batch_bytes(chosen) / 1e9:.2f} GB")
    return chosen


def prove_guard_fires(scenes: list[dict]) -> None:
    """§4.3c — the free-space guard aborts rather than proceeding."""
    _banner("PROOF 3a — the free-space guard fires")
    free = _free_bytes()
    impossible = free + (1 << 40)
    try:
        require_free_space(scenes, RAW_DIR, margin_bytes=impossible)
    except OSError as exc:
        message = str(exc)
        _check(True, "guard raised OSError rather than proceeding")
        _check(
            "will not fit" in message and "GiB" in message,
            f"the message names the shortfall: {message.splitlines()[0][:96]}...",
        )
    else:
        _check(False, "guard did NOT fire on an impossible requirement")

    # And it must not fire when the batch genuinely fits.
    try:
        require_free_space(scenes, RAW_DIR, margin_bytes=0)
        _check(True, "guard permits a batch that genuinely fits")
    except OSError as exc:
        _check(False, f"guard wrongly blocked a batch that fits: {exc}")


def download_scenes(scenes: list[dict], token: str, params: ModelParams) -> list[Path]:
    """Download the five scenes and check the bytes consumed (§4.3a)."""
    _banner("DOWNLOAD — five scenes, into data/rehearsal/raw/")
    env = load_env()
    before = _free_bytes()
    print(f"  free before: {before / 1024**3:.2f} GiB")

    saved = bulk_download(
        scenes,
        RAW_DIR,
        token,
        rate_limit_per_hour=params.cdse_rate_limit_per_hour,
        token_provider=lambda: get_cdse_token(
            env["CDSE_USERNAME"], env["CDSE_PASSWORD"]
        ),
    )
    after = _free_bytes()
    on_disk = sum(p.stat().st_size for p in saved)
    expected = batch_bytes(scenes)

    print(f"  free after : {after / 1024**3:.2f} GiB")
    print(f"  catalogue ContentLength sum: {expected:,} bytes")
    print(f"  bytes actually on disk     : {on_disk:,} bytes")

    _check(len(saved) == SCENE_COUNT, f"{len(saved)}/{SCENE_COUNT} scenes downloaded")
    _check(
        abs(on_disk - expected) <= BYTE_TOLERANCE,
        f"downloaded bytes match ContentLength within {BYTE_TOLERANCE:,} "
        f"(delta {on_disk - expected:+,})",
    )
    return saved


def prove_partials_match(saved: list[Path], rois: dict, params: ModelParams) -> None:
    """§4.1 — partials-then-collapse equals the unbatched path, on real data."""
    _banner("PROOF 1 — batched partials match the unbatched path (real NetCDF)")
    work = REHEARSAL_DIR / "proof1"
    work.mkdir(parents=True, exist_ok=True)

    unbatched = build_no2_daily(
        saved,
        rois,
        max_gap_interpolation_days=params.max_gap_interpolation_days,
        dest=work / "unbatched.parquet",
    )
    groups = [saved[:REHEARSAL_BATCH_SCENES], saved[REHEARSAL_BATCH_SCENES:]]
    accumulated = pd.concat(
        [build_scene_partials(group, rois) for group in groups], ignore_index=True
    )
    batched = collapse_partials(
        accumulated,
        max_gap_interpolation_days=params.max_gap_interpolation_days,
        dest=work / "batched.parquet",
    )

    print(f"  unbatched: {len(unbatched)} rows | batched: {len(batched)} rows")
    merged = (
        accumulated.groupby(["date", "roi_id"]).size().rename("scene_contributions")
    )
    multi = merged[merged > 1]
    _check(
        not multi.empty,
        f"{len(multi)} (date, roi_id) key(s) received contributions from more "
        "than one batch — the weighted merge really was exercised",
    )
    try:
        pd.testing.assert_frame_equal(unbatched, batched, rtol=1e-12)
        _check(True, "batched and unbatched frames match within rtol=1e-12")
    except AssertionError as exc:
        _check(False, f"FRAMES DIVERGE — the design is wrong on real data: {exc}")


def _private_scene_dir(saved: list[Path], dest: Path) -> dict[str, Path]:
    """Give one run of the loop its own view of the downloaded scenes.

    ``run_loop`` sweeps now, and a sweep deletes files. The clean run, the
    crashed run, and the resume all replay the same five downloads, so each
    needs a directory it may delete from without destroying the inputs of the
    runs that follow it. Hard links cost no additional bytes and address the
    same inode, so the reducer reads exactly what was downloaded; a filesystem
    that refuses them falls back to a copy.

    Args:
        saved: The downloaded scene files in ``data/rehearsal/raw/``.
        dest: The run's private directory, created if absent.

    Returns:
        Filename to path inside ``dest`` — the mapping ``run_loop`` resolves
        scene names through.

    Raises:
        ValueError: If ``dest`` resolves to a directory the source scenes
            already live in. The caller ``rmtree``s ``dest`` once the proof is
            done, so that case would delete the downloads themselves — the
            scenes every later proof still reads.
    """
    sources = {path.resolve().parent for path in saved}
    if dest.resolve() in sources:
        raise ValueError(
            f"Refusing to build a private scene directory at {dest}: it is a "
            "directory the source scenes already live in, and this directory "
            "is deleted outright when the proof finishes, which would destroy "
            "the downloads themselves."
        )

    dest.mkdir(parents=True, exist_ok=True)
    linked: dict[str, Path] = {}
    copied_bytes = 0
    copies = 0
    for path in saved:
        target = dest / path.name
        if not target.exists():
            try:
                os.link(path, target)
            except OSError:
                shutil.copy2(path, target)
                copied_bytes += target.stat().st_size
                copies += 1
        linked[path.name] = target
    if copies:
        # The fallback is correct but not free, and free disk is this whole
        # script's subject: spending several GB of it silently would corrupt
        # the very measurements the rehearsal exists to produce.
        LOGGER.warning(
            "Hard links unavailable here: copied %d scene file(s) into %s, "
            "duplicating %s bytes (%.2f GB) of disk that this rehearsal's own "
            "free-space measurements now carry",
            copies,
            dest,
            f"{copied_bytes:,}",
            copied_bytes / 1e9,
        )
    return linked


def prove_crash_resume(
    scenes: list[dict], saved: list[Path], rois: dict, params: ModelParams
) -> None:
    """§4.2 — a crash between the partial write and the deletion loses nothing.

    The kill is an injected exception rather than a real signal, so the script
    stays deterministic. It is placed in the genuinely dangerous window: after
    ``append_partials`` and before ``record_acquired``.
    """
    _banner("PROOF 2 — the manifest survives a crash at the worst moment")
    work = REHEARSAL_DIR / "proof2"
    work.mkdir(parents=True, exist_ok=True)

    def run_loop(
        partials_path: Path,
        manifest_path: Path,
        scene_dir: Path,
        by_name: dict[str, Path],
        *,
        crash_after_batch: int | None,
    ) -> None:
        """The ADR-36 loop, optionally aborting inside the dangerous window."""
        pending = unacquired(scenes, load_manifest(manifest_path))
        for index, batch in enumerate(plan_batches(pending, REHEARSAL_BATCH_SCENES)):
            # 0. Reclaim what an earlier crash left behind (ADR-39), at the top
            #    of every batch — where the production loop puts it.
            sweep_orphaned_scenes(scene_dir, load_manifest(manifest_path))
            # The real select_downloaded(), not a stand-in: this replay's
            # "download" step is the pre-existing hard-linked files in
            # scene_dir, so the production function can run against them
            # exactly as it would against a fresh bulk_download() result —
            # no network needed, and no divergence from the shipped code for
            # the one step this rehearsal is able to exercise for real.
            saved_paths = [by_name[s["name"]] for s in batch if s["name"] in by_name]
            processed = select_downloaded(batch, saved_paths, scene_dir)
            paths = [by_name[s["name"]] for s in processed]
            append_partials(build_scene_partials(paths, rois), partials_path)
            if crash_after_batch is not None and index == crash_after_batch:
                # Partials are on disk; the manifest has NOT recorded them.
                raise RuntimeError("simulated crash")
            record_acquired(processed, manifest_path)

    # --- the clean reference run ---
    clean_p, clean_m = work / "clean_partials.parquet", work / "clean_manifest.parquet"
    clean_dir = work / "clean_scenes"
    run_loop(
        clean_p,
        clean_m,
        clean_dir,
        _private_scene_dir(saved, clean_dir),
        crash_after_batch=None,
    )
    clean = collapse_partials(
        pd.read_parquet(clean_p),
        max_gap_interpolation_days=params.max_gap_interpolation_days,
        dest=work / "clean_daily.parquet",
    )
    print(f"  clean run: {len(load_manifest(clean_m))} scenes recorded")

    # --- the crashed run, then resume ---
    crash_p, crash_m = work / "crash_partials.parquet", work / "crash_manifest.parquet"
    crash_dir = work / "crash_scenes"
    crash_names = _private_scene_dir(saved, crash_dir)
    try:
        run_loop(crash_p, crash_m, crash_dir, crash_names, crash_after_batch=0)
    except RuntimeError:
        pass
    after_crash = load_manifest(crash_m)
    print(
        f"  after crash: {len(after_crash)} scenes in manifest, "
        f"{len(pd.read_parquet(crash_p))} partial rows on disk"
    )
    _check(
        len(after_crash) == 0,
        "the crashed batch is NOT in the manifest — it will be retried, which "
        "is the safe direction",
    )

    run_loop(crash_p, crash_m, crash_dir, crash_names, crash_after_batch=None)
    resumed_manifest = load_manifest(crash_m)
    resumed = collapse_partials(
        pd.read_parquet(crash_p),
        max_gap_interpolation_days=params.max_gap_interpolation_days,
        dest=work / "resumed_daily.parquet",
    )
    print(f"  after resume: {len(resumed_manifest)} scenes recorded")

    _check(
        len(resumed_manifest) == SCENE_COUNT,
        f"resume recorded all {SCENE_COUNT} scenes (under-skip check: no "
        "observation was silently dropped)",
    )
    _check(
        sorted(resumed_manifest["scene_id"]) == sorted(s["id"] for s in scenes),
        "the resumed manifest holds exactly the five scene ids (over-skip check)",
    )
    try:
        pd.testing.assert_frame_equal(clean, resumed, rtol=1e-12)
        _check(
            True,
            "the resumed collapse equals the clean collapse — nothing was "
            "double-counted",
        )
    except AssertionError as exc:
        first = str(exc).strip().splitlines()[0]
        _check(False, f"RESUMED RESULT DIFFERS FROM CLEAN RUN: {first}")
        for column in ("no2_pixel_count", "no2_mean", "qa_pass_rate"):
            if column in clean.columns:
                same = clean[column].equals(resumed[column])
                print(f"      {column}: {'identical' if same else 'DIFFERS'}")

    # --- the orphan question, closed by ADR-39 ---
    remaining = sorted(p.name for p in crash_dir.glob("*.nc"))
    _skip(
        f"after the crash and resume, {len(remaining)} of {SCENE_COUNT} scene "
        "file(s) remain in the run's directory. The orphan question this script "
        "once left open is closed: sweep_orphaned_scenes runs at the start of "
        "every batch and reclaims every file the manifest already records, so a "
        "crash's orphans are freed by the next batch instead of accumulating "
        "across the ~23-batch run (ADR-39). What is left is the final batch's "
        "files, which no later batch follows; the production loop deletes those "
        "at step 6, which this loop omits so the scenes stay readable to the "
        "checks that run after it."
    )

    # Hard links keep an inode alive, and PROOF 3b measures whole-volume free
    # space across a deletion. Drop this proof's links before it does.
    shutil.rmtree(clean_dir, ignore_errors=True)
    shutil.rmtree(crash_dir, ignore_errors=True)


def prove_deletion_returns_bytes(scenes: list[dict], params: ModelParams) -> None:
    """§4.3b — deletion returns the volume to its pre-batch value."""
    _banner("PROOF 3b — deletion returns the bytes it should")
    before = _free_bytes()
    on_disk = sum(
        (RAW_DIR / s["name"]).stat().st_size
        for s in scenes
        if (RAW_DIR / s["name"]).exists()
    )
    freed = delete_batch_files(scenes, RAW_DIR)
    after = _free_bytes()

    print(f"  free before deletion: {before / 1024**3:.3f} GiB")
    print(f"  reported freed      : {freed:,} bytes")
    print(f"  free after deletion : {after / 1024**3:.3f} GiB")
    print(f"  observed delta      : {after - before:,} bytes")

    _check(
        freed == on_disk,
        f"delete_batch_files reported exactly the bytes that were on disk "
        f"({freed:,})",
    )
    _check(
        abs((after - before) - freed) <= VOLUME_TOLERANCE,
        f"the volume corroborates the reclaim within {VOLUME_TOLERANCE:,} "
        f"(delta {(after - before) - freed:+,}; the exact claim is the check "
        "above, this one only rules out a scene left behind)",
    )
    _check(
        not list(RAW_DIR.glob("*.nc")),
        "no .nc file remains in the batch directory after deletion",
    )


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
                f"{params.acquisition_batch_scenes} "
                "(config/model_params.yaml untouched)"
            )
            RAW_DIR.mkdir(parents=True, exist_ok=True)

            scenes = select_scenes(token, rois)
            prove_guard_fires(scenes)
            saved = download_scenes(scenes, token, params)
            prove_partials_match(saved, rois, params)
            prove_crash_resume(scenes, saved, rois, params)
            prove_deletion_returns_bytes(scenes, params)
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
        "rehearsal; data/rehearsal/ is gone and data/raw/ is unchanged)",
    )

    residual = final_free - baseline_free
    _skip(
        f"whole-volume free space ended {residual:+,} bytes from baseline. "
        "data/rehearsal/ is removed and data/raw/ is byte-identical, so this is "
        "host background activity over the run, not rehearsal residue."
    )

    failures = [message for passed, message in _results if not passed]
    _banner(
        f"{len(_results) - len(failures)}/{len(_results)} checks passed"
        + ("  — ADR-36's batch loop is sound on real data." if not failures else "")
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
