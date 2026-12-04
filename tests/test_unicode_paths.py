"""OpenCV (used inside homr) cannot open files whose path has non-ASCII characters on Windows."""

import cv2
import numpy as np
import pytest
from PIL import Image

from sheet_transposer import omr


@pytest.fixture
def picture(tmp_path):
    folder = tmp_path / "Ümläut Ärger 音楽"
    folder.mkdir()
    path = folder / "Eingabe-ö.png"
    pixels = np.random.default_rng(1).integers(0, 255, (40, 60, 3), dtype=np.uint8)
    Image.fromarray(pixels).save(path)
    return path, pixels


def test_homr_reads_images_through_the_unicode_safe_function():
    assert cv2.imread is omr.imread_unicode


def test_unicode_safe_read_returns_the_same_pixels(picture):
    path, pixels = picture
    image = omr.imread_unicode(str(path))
    assert image is not None
    assert np.array_equal(image[:, :, ::-1], pixels)  # OpenCV order is BGR


def test_unicode_safe_read_supports_flags_and_failures(picture, tmp_path):
    path, _ = picture
    grey = omr.imread_unicode(str(path), cv2.IMREAD_GRAYSCALE)
    assert grey is not None and grey.ndim == 2
    assert omr.imread_unicode(str(tmp_path / "missing-ü.png")) is None
    empty = tmp_path / "empty-ü.png"
    empty.write_bytes(b"")
    assert omr.imread_unicode(str(empty)) is None
    broken = tmp_path / "broken-ü.png"
    broken.write_bytes(b"not an image")
    assert omr.imread_unicode(str(broken)) is None


# --- the engraver's font folder -------------------------------------------------------------------------------------


def test_ascii_resource_path_is_used_as_it_is(tmp_path, monkeypatch):
    import os

    from sheet_transposer import render

    data = tmp_path / "plain" / "data"
    data.mkdir(parents=True)
    monkeypatch.setattr(render, "_verovio_data_dir", lambda: data)
    before = os.getcwd()
    if not str(data).isascii():  # pytest's temp folder itself has a non-ASCII user name
        pytest.skip("temporary folder is not ASCII")
    with render._resource_path() as resources:
        assert resources == str(data)
        assert os.getcwd() == before


def test_non_ascii_resource_path_becomes_a_relative_path(tmp_path, monkeypatch):
    """The engraver (C++) cannot open non-ASCII absolute paths on Windows; a relative one is plain ASCII."""
    import os

    from sheet_transposer import render

    data = tmp_path / "Ümläut Ärger 音楽" / "data"
    data.mkdir(parents=True)
    (data / "marker.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(render, "_verovio_data_dir", lambda: data)
    before = os.getcwd()
    with render._resource_path() as resources:
        assert resources == "data"
        assert (data.parent / resources / "marker.txt").exists()
        assert os.path.exists(os.path.join(resources, "marker.txt"))  # relative to the new working folder
    assert os.getcwd() == before  # restored


def test_engraving_works_from_a_folder_with_umlauts(tmp_path, monkeypatch):
    """The whole engraving path with the font folder in a non-ASCII location."""
    import shutil
    from pathlib import Path

    import verovio

    from sheet_transposer import render
    from sheet_transposer.musicxml_io import extract_staff, parse_musicxml, to_string, transpose_score

    copy = tmp_path / "Ümläut Ärger 音楽" / "data"
    shutil.copytree(Path(verovio.__file__).parent / "data", copy)
    monkeypatch.setattr(render, "_verovio_data_dir", lambda: copy)
    fixture = Path(__file__).parent / "fixtures" / "score_four_parts.musicxml"
    line = extract_staff(parse_musicxml(fixture.read_text(encoding="utf-8")), "P1", 1)
    svg = render.render_svg_pages(to_string(transpose_score(line, 2, 0)))[0]
    assert 'class="note"' in svg
