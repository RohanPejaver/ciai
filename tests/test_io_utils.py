"""Tests for src/io_utils.py."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from src.io_utils import write_parquet_atomic

FRAME = pd.DataFrame({"a": [1, 2], "b": ["x", "y"]})


def test_writes_a_readable_parquet(tmp_path: Path) -> None:
    path = tmp_path / "out.parquet"
    write_parquet_atomic(FRAME, path)
    pd.testing.assert_frame_equal(pd.read_parquet(path), FRAME)


def test_creates_missing_parent_directories(tmp_path: Path) -> None:
    path = tmp_path / "data" / "processed" / "out.parquet"
    write_parquet_atomic(FRAME, path)
    assert path.exists()


def test_leaves_no_temp_file_behind(tmp_path: Path) -> None:
    write_parquet_atomic(FRAME, tmp_path / "out.parquet")
    assert list(tmp_path.glob("*.tmp")) == []


def test_overwrites_an_existing_file(tmp_path: Path) -> None:
    path = tmp_path / "out.parquet"
    write_parquet_atomic(FRAME, path)
    replacement = pd.DataFrame({"a": [9], "b": ["z"]})
    write_parquet_atomic(replacement, path)
    pd.testing.assert_frame_equal(pd.read_parquet(path), replacement)


def test_temp_file_is_a_sibling_of_the_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # os.replace is only atomic within one filesystem, so the temp file must not
    # land in a system temp dir that could be on another one.
    path = tmp_path / "nested" / "out.parquet"
    seen: list[Path] = []
    original = pd.DataFrame.to_parquet

    def _spy(self: pd.DataFrame, target: Path, **kwargs: object) -> None:
        seen.append(Path(target))
        original(self, target, **kwargs)

    monkeypatch.setattr(pd.DataFrame, "to_parquet", _spy)
    write_parquet_atomic(FRAME, path)

    assert seen and seen[0].parent == path.parent


def test_failed_write_leaves_the_canonical_file_intact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "out.parquet"
    write_parquet_atomic(FRAME, path)

    def _boom(self: pd.DataFrame, target: Path, **kwargs: object) -> None:
        Path(target).write_bytes(b"half-written")
        raise OSError("disk full")

    monkeypatch.setattr(pd.DataFrame, "to_parquet", _boom)
    with pytest.raises(OSError):
        write_parquet_atomic(pd.DataFrame({"a": [0], "b": ["q"]}), path)

    pd.testing.assert_frame_equal(pd.read_parquet(path), FRAME)
    assert list(tmp_path.glob("*.tmp")) == []
