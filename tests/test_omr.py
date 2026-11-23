"""Tests for the sandboxed recognition step (homr in a temporary folder)."""

import tempfile

import pytest
from PIL import Image

from sheet_transposer.image_input import InputImageError
from sheet_transposer.omr import RecognitionError, recognize


@pytest.fixture
def private_tempdir(tmp_path, monkeypatch):
    """Route all temporary folders into a directory the test can inspect."""
    temp_root = tmp_path / "temp"
    temp_root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp_root))
    return temp_root


def test_image_without_music_raises_and_leaves_no_traces(tmp_path, private_tempdir):
    source_dir = tmp_path / "user"
    source_dir.mkdir()
    blank = source_dir / "blank.png"
    Image.new("RGB", (800, 600), "white").save(blank)

    with pytest.raises(RecognitionError):
        recognize(blank)

    assert sorted(p.name for p in source_dir.iterdir()) == ["blank.png"]
    assert list(private_tempdir.iterdir()) == []


def test_invalid_input_is_reported_before_recognition(tmp_path, private_tempdir):
    bad = tmp_path / "scan.tif"
    Image.new("RGB", (100, 100), "white").save(bad, "TIFF")
    with pytest.raises(InputImageError):
        recognize(bad)
    assert list(private_tempdir.iterdir()) == []
