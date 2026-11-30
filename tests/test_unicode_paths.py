"""OpenCV (used inside homr) cannot open files whose path has non-ASCII characters on Windows."""

import cv2
import numpy as np
import pytest
from PIL import Image

from sheet_transposer import omr


@pytest.fixture
def picture(tmp_path):
    folder = tmp_path / "Müller Ärger 音楽"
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
