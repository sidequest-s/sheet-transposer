"""Tests for input validation: only PNG/JPEG, size limits, re-encoding, cropping."""

from pathlib import Path

import pytest
from PIL import Image, PngImagePlugin

from sheet_transposer.image_input import (
    MAX_FILE_BYTES,
    MAX_PIXELS,
    InputImageError,
    prepare_image,
)


def make(path: Path, fmt: str, size=(200, 100), mode="RGB", **save_args) -> Path:
    Image.new(mode, size, "white").save(path, fmt, **save_args)
    return path


def test_png_is_accepted_and_reencoded(tmp_path):
    src = make(tmp_path / "in.png", "PNG")
    out = prepare_image(src, tmp_path / "work")
    assert out.parent == tmp_path / "work"
    assert out.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    with Image.open(out) as image:
        assert image.size == (200, 100)
        assert image.mode == "RGB"


def test_jpeg_is_accepted_and_converted_to_png(tmp_path):
    src = make(tmp_path / "in.jpg", "JPEG")
    out = prepare_image(src, tmp_path / "work")
    assert out.suffix == ".png"
    assert out.read_bytes().startswith(b"\x89PNG")


@pytest.mark.parametrize("fmt, name", [("TIFF", "in.tif"), ("BMP", "in.bmp"), ("GIF", "in.gif")])
def test_other_formats_are_rejected_with_a_helpful_hint(tmp_path, fmt, name):
    src = make(tmp_path / name, fmt)
    with pytest.raises(InputImageError, match="PNG"):
        prepare_image(src, tmp_path / "work")


def test_format_is_detected_by_content_not_by_extension(tmp_path):
    src = make(tmp_path / "disguised.png", "TIFF")
    with pytest.raises(InputImageError):
        prepare_image(src, tmp_path / "work")


def test_pdf_and_garbage_are_rejected(tmp_path):
    pdf = tmp_path / "in.png"
    pdf.write_bytes(b"%PDF-1.7\n%...")
    with pytest.raises(InputImageError):
        prepare_image(pdf, tmp_path / "work")
    empty = tmp_path / "empty.png"
    empty.write_bytes(b"")
    with pytest.raises(InputImageError):
        prepare_image(empty, tmp_path / "work")


def test_truncated_png_is_rejected(tmp_path):
    src = make(tmp_path / "in.png", "PNG", size=(400, 400))
    data = src.read_bytes()
    src.write_bytes(data[: len(data) // 2])
    with pytest.raises(InputImageError):
        prepare_image(src, tmp_path / "work")


def test_too_many_pixels_is_rejected_before_decoding(tmp_path):
    side = int(MAX_PIXELS**0.5) + 100
    src = make(tmp_path / "huge.png", "PNG", size=(side, side), mode="1")
    with pytest.raises(InputImageError, match="large"):
        prepare_image(src, tmp_path / "work")


def test_too_large_file_is_rejected(tmp_path, monkeypatch):
    src = make(tmp_path / "in.png", "PNG")
    monkeypatch.setattr("sheet_transposer.image_input.MAX_FILE_BYTES", 10)
    with pytest.raises(InputImageError, match="large"):
        prepare_image(src, tmp_path / "work")
    assert MAX_FILE_BYTES >= 20 * 1024 * 1024


def test_transparency_becomes_white(tmp_path):
    src = make(tmp_path / "in.png", "PNG", mode="RGBA")
    Image.new("RGBA", (10, 10), (0, 0, 0, 0)).save(src)
    out = prepare_image(src, tmp_path / "work")
    with Image.open(out) as image:
        assert image.getpixel((5, 5)) == (255, 255, 255)


def test_metadata_is_not_copied(tmp_path):
    info = PngImagePlugin.PngInfo()
    info.add_text("Author", "someone")
    src = make(tmp_path / "in.png", "PNG", pnginfo=info)
    out = prepare_image(src, tmp_path / "work")
    with Image.open(out) as image:
        assert "Author" not in image.info
    assert b"someone" not in out.read_bytes()


def test_crop(tmp_path):
    src = make(tmp_path / "in.png", "PNG", size=(200, 100))
    out = prepare_image(src, tmp_path / "work", crop=(10, 20, 110, 70))
    with Image.open(out) as image:
        assert image.size == (100, 50)


@pytest.mark.parametrize("crop", [(0, 0, 0, 10), (-1, 0, 10, 10), (0, 0, 300, 50), (50, 50, 10, 10)])
def test_invalid_crop_is_rejected(tmp_path, crop):
    src = make(tmp_path / "in.png", "PNG", size=(200, 100))
    with pytest.raises(InputImageError):
        prepare_image(src, tmp_path / "work", crop=crop)
