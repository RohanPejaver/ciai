"""Shared file-write primitives.

Exists so the three atomic parquet writers required by
``docs/architecture_decisions.md`` ADR-11 — ``raster.build_no2_daily``,
``signal.save_anomaly_daily``, and ``signal.save_ciai_daily`` — share one
implementation, without ``signal.py`` having to import from ``raster.py`` and
manufacture a dependency that does not exist in the pipeline.
"""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd


def write_parquet_atomic(df: pd.DataFrame, path: Path) -> None:
    """Write ``df`` to ``path`` atomically.

    Writes to a temp file in the *same* directory, then promotes it with
    :func:`os.replace`. Same directory matters: ``os.replace`` is only atomic
    within a filesystem, and a temp directory may be on another one. Under
    ADR-07 a Colab session can reset mid-write, so a crash here is a realistic
    failure mode rather than a hypothetical, and a half-written canonical file
    would silently break every downstream read.

    Args:
        df: Frame to persist.
        path: Canonical destination. Parent directories are created if absent.

    Raises:
        OSError: If the directory cannot be created or the file cannot be
            written. The canonical path is left untouched in that case.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.name}.tmp")
    try:
        df.to_parquet(partial, index=False)
        os.replace(partial, path)
    finally:
        # A failed to_parquet can leave a partial temp file; the canonical path
        # is untouched either way, but the debris should not accumulate.
        partial.unlink(missing_ok=True)
