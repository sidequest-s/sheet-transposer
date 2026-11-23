"""Tests for rendering MusicXML to PNG and PDF (Verovio -> SVG -> Qt)."""

import copy
import re
from pathlib import Path

import pytest
from PIL import Image

from sheet_transposer.musicxml_io import (
    NameStyle,
    extract_staff,
    parse_musicxml,
    to_string,
    transpose_score,
)
from sheet_transposer.render import qt_compatible_svg, render_pdf, render_png, render_svg_pages
from sheet_transposer.transpose import Spelling

FIXTURE = Path(__file__).parent / "fixtures" / "score_four_parts.musicxml"


@pytest.fixture
def qt_messages(tmp_path):
    """Collect Qt's warnings while a test runs."""
    from types import SimpleNamespace

    from PySide6.QtCore import qInstallMessageHandler

    collected = SimpleNamespace(items=[], tmp=tmp_path)
    previous = qInstallMessageHandler(lambda mode, context, message: collected.items.append(message))
    yield collected
    qInstallMessageHandler(previous)


def transposed(octave_shift=0, names=None, repeat=1) -> str:
    """The fixture's vocal line, +2 semitones; `repeat` > 1 makes a long piece."""
    line = extract_staff(parse_musicxml(FIXTURE.read_text(encoding="utf-8")), "P1", 1)
    part = line.find("part")
    originals = list(part)
    for _ in range(repeat - 1):
        for measure in originals:
            clone = copy.deepcopy(measure)
            for tag in ("attributes", "print"):
                for element in clone.findall(tag):
                    clone.remove(element)
            clone.set("number", str(len(part) + 1))
            part.append(clone)
    return to_string(transpose_score(line, 2, octave_shift, Spelling.SHARPS, names))


def pixels(path: Path):
    with Image.open(path) as image:
        rgb = image.convert("RGB")
        data = list(rgb.get_flattened_data())
    dark = sum(1 for r, g, b in data if r + g + b < 200)
    red = sum(1 for r, g, b in data if r > 180 and g < 80 and b < 80)
    return rgb.size, dark, red


def test_svg_is_made_qt_compatible():
    svg = render_svg_pages(transposed(names=NameStyle.ENGLISH))[0]
    fixed = qt_compatible_svg(svg)
    assert len(re.findall(r"<svg\b", svg)) == 2
    assert len(re.findall(r"<svg\b", fixed)) == 1
    assert 'font-size="0px"' not in fixed
    assert ">A#<" in fixed
    assert not re.search(r"<tspan[^>]*>\s*<tspan", fixed)  # no nested tspan (SVG Tiny)


def test_qt_reports_no_svg_problems(qt_messages):
    render_png(transposed(names=NameStyle.ENGLISH, repeat=3), Path(qt_messages.tmp) / "x.png")
    assert [m for m in qt_messages.items if "svg" in m.lower()] == []


def test_part_name_is_not_printed():
    svg = render_svg_pages(transposed())[0]
    assert "Voice" not in svg


def test_png_contains_music(tmp_path):
    out = render_png(transposed(), tmp_path / "out.png")
    (width, height), dark, red = pixels(out)
    assert width >= 1000
    assert dark > 2000
    assert red == 0


def test_out_of_range_notes_are_red_in_png(tmp_path):
    out = render_png(transposed(octave_shift=1), tmp_path / "out.png")
    _, _, red = pixels(out)
    assert red > 200


def test_note_names_add_visible_text(tmp_path):
    plain = pixels(render_png(transposed(), tmp_path / "plain.png"))[1]
    named = pixels(render_png(transposed(names=NameStyle.ENGLISH), tmp_path / "named.png"))[1]
    assert named > plain * 1.05


def test_long_piece_has_several_pages_stacked_into_one_png(tmp_path):
    long_piece = transposed(repeat=40)
    assert len(render_svg_pages(long_piece)) >= 2
    short = pixels(render_png(transposed(), tmp_path / "short.png"))[0]
    tall = pixels(render_png(long_piece, tmp_path / "long.png"))[0]
    assert tall[1] > short[1] * 3


def test_pdf_has_one_page_per_svg_page(tmp_path):
    long_piece = transposed(repeat=40)
    out = render_pdf(long_piece, tmp_path / "out.pdf")
    data = out.read_bytes()
    assert data.startswith(b"%PDF")
    pages = len(re.findall(rb"/Type\s*/Page\b", data))
    assert pages == len(render_svg_pages(long_piece))


def test_invalid_musicxml_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        render_png("<score-partwise/>", tmp_path / "x.png")
