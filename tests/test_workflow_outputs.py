from __future__ import annotations

import os
from pathlib import Path

import pytest

from tihulu_star_trail.organizer import _place_photo
from tihulu_star_trail.stacker import (
    _group_named_output,
    _group_output_target,
    _timelapse_paths,
)


def test_workspace_staging_prefix_preserves_manual_timelapse_order(tmp_path: Path) -> None:
    paths = [
        tmp_path / "000001_z.jpg",
        tmp_path / "000002_a.jpg",
        tmp_path / "000003_m.jpg",
    ]
    assert _timelapse_paths(paths, preserve_order=False) == paths


def test_custom_group_output_target_uses_parent_and_stem(tmp_path: Path) -> None:
    output_dir, stem = _group_output_target(tmp_path / "summer-night.jpg")
    assert output_dir == tmp_path
    assert stem == "summer-night"
    assert _group_named_output(output_dir, stem, "group_001", "star_trail", ".jpg", True) == tmp_path / "summer-night.jpg"
    assert _group_named_output(output_dir, stem, "group_002", "star_trail", ".jpg", False) == tmp_path / "summer-night_group_002.jpg"


def test_copy_materializes_original_file(tmp_path: Path) -> None:
    source = tmp_path / "source.jpg"
    target = tmp_path / "copy.jpg"
    source.write_bytes(b"star-trail")
    _place_photo(source, target, "copy")
    assert target.read_bytes() == b"star-trail"
    assert not target.is_symlink()


def test_hardlink_from_staged_symlink_links_original_target(tmp_path: Path) -> None:
    if os.name == "nt":
        pytest.skip("Unix staging uses symlinks; Windows staging already uses hardlinks")
    source = tmp_path / "source.jpg"
    staged = tmp_path / "000001_source.jpg"
    target = tmp_path / "hardlink.jpg"
    source.write_bytes(b"star-trail")
    staged.symlink_to(source)
    _place_photo(staged, target, "hardlink")
    assert not target.is_symlink()
    assert os.path.samefile(source, target)


def test_symlink_points_to_resolved_original(tmp_path: Path) -> None:
    source = tmp_path / "source.jpg"
    staged = tmp_path / "000001_source.jpg"
    target = tmp_path / "linked.jpg"
    source.write_bytes(b"star-trail")
    try:
        staged.symlink_to(source)
        _place_photo(staged, target, "symlink")
    except OSError as error:
        pytest.skip(f"symlink creation is unavailable on this platform: {error}")
    assert target.is_symlink()
    assert target.resolve() == source.resolve()
