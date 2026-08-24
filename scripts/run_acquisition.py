"""Runs the real Phase 1 acquisition (B1, authorized 2026-08-22).

Mirrors notebooks/01_data_acquisition.ipynb sections 1-4 exactly (config,
auth, catalogue query, run_batch_loop) -- no logic lives here that isn't a
direct call into src/. Meant to run detached, across many hours, resumable at
batch boundaries via the manifest (ADR-36). Section 5 (collapse_partials) is
notebook-only and deliberately not duplicated here -- it only runs once the
full acquisition is done (roadmap S4).

Run from the repo root, with a populated .env::

    python scripts/run_acquisition.py
"""

from __future__ import annotations

import logging
import sys
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    force=True,
)
log = logging.getLogger("run_acquisition")

from src.acquisition import (  # noqa: E402
    DEFAULT_MANIFEST_PATH,
    query_scenes,
    run_batch_loop,
)
from src.auth import get_cdse_token, load_env  # noqa: E402
from src.config import load_model_params, load_rois  # noqa: E402
from src.raster import DEFAULT_PARTIALS_PATH  # noqa: E402


def main() -> None:
    params = load_model_params()
    rois = load_rois()

    date_start = params.acquisition_start_date
    date_end = date.today().isoformat()
    raw_dir = REPO_ROOT / "data" / "raw"

    log.info("ROIs: %s", ", ".join(rois))
    log.info("Window: %s to %s (inclusive)", date_start, date_end)

    env = load_env()

    def refresh_token() -> str:
        return get_cdse_token(env["CDSE_USERNAME"], env["CDSE_PASSWORD"])

    token = refresh_token()
    log.info("CDSE token acquired (%d chars)", len(token))

    scenes_by_id: dict[str, dict] = {}
    for roi_id, roi in rois.items():
        found = query_scenes(
            roi.as_dict(),
            date_start,
            date_end,
            token,
            token_provider=refresh_token,
        )
        scenes_by_id.update({scene["id"]: scene for scene in found})
    scenes = sorted(scenes_by_id.values(), key=lambda s: (s["date"], s["name"]))
    log.info("%d unique OFFL scenes to acquire", len(scenes))

    summary = run_batch_loop(
        scenes,
        raw_dir,
        token_provider=refresh_token,
        manifest_path=DEFAULT_MANIFEST_PATH,
        partials_path=DEFAULT_PARTIALS_PATH,
        rois=rois,
        batch_scenes=params.acquisition_batch_scenes,
        free_space_margin_gib=params.acquisition_free_space_margin_gib,
        rate_limit_per_hour=params.cdse_rate_limit_per_hour,
    )

    log.info("=== run_batch_loop summary ===")
    for key, value in summary.items():
        log.info("%s: %s", key, value)


if __name__ == "__main__":
    main()
