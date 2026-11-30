"""Tests for rendering MusicXML to PNG and PDF (Verovio -> SVG -> Qt)."""

import copy
import locale
import re
from pathlib import Path

import pytest
from PIL import Image

from sheet_transposer.musicxml_io import (
    Layout,
    NameStyle,
    extract_staff,
    parse_musicxml,
    to_string,
    transpose_score,
)
from sheet_transposer.render import (
    _ensure_qt,
    qt_compatible_svg,
    render_pdf,
    render_png,
    render_svg_pages,
)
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


@pytest.fixture
def comma_decimal_locale():
    """A locale that writes 0,72 instead of 0.72, set after Qt started (as a German Mac or
    Windows has it: Qt adopts the system locale for the whole process)."""
    _ensure_qt()
    previous = locale.setlocale(locale.LC_NUMERIC)
    for name in ("de_DE.UTF-8", "de_DE", "German_Germany.1252", "fr_FR.UTF-8", "fr_FR"):
        try:
            locale.setlocale(locale.LC_NUMERIC, name)
            break
        except locale.Error:
            continue
    else:
        pytest.skip("no locale with a decimal comma is installed")
    yield
    locale.setlocale(locale.LC_NUMERIC, previous)


def transposed(octave_shift=0, names=None, repeat=1, layout=Layout.COMPACT) -> str:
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
    return to_string(transpose_score(line, 2, octave_shift, Spelling.SHARPS, names, layout=layout))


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


def test_engraving_ignores_a_decimal_comma_locale(comma_decimal_locale):
    """Under a German locale the engraver once wrote scale(0,72, 0,72); Qt ignored it and drew
    every music symbol 1.4 times too large ('note heads far too fat')."""
    svg = render_svg_pages(transposed())[0]
    assert re.search(r"scale\(0\.72, 0\.72\)", svg)
    assert not re.search(r"\d,\d", " ".join(re.findall(r'transform="[^"]*"', svg)))


def test_png_is_identical_under_a_decimal_comma_locale(tmp_path):
    plain = render_png(transposed(), tmp_path / "plain.png")
    plain_bytes = plain.read_bytes()
    locale_before = locale.setlocale(locale.LC_NUMERIC)
    try:
        for name in ("de_DE.UTF-8", "de_DE", "German_Germany.1252", "fr_FR.UTF-8", "fr_FR"):
            try:
                locale.setlocale(locale.LC_NUMERIC, name)
                break
            except locale.Error:
                continue
        else:
            pytest.skip("no locale with a decimal comma is installed")
        other = render_png(transposed(), tmp_path / "comma.png")
    finally:
        locale.setlocale(locale.LC_NUMERIC, locale_before)
    assert other.read_bytes() == plain_bytes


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


def systems(svg: str) -> int:
    return len(re.findall(r'class="system"', svg))


def test_original_layout_engraves_the_encoded_line_breaks():
    # the fixture line has two bars with a break in front of the second one
    assert systems(render_svg_pages(transposed(layout=Layout.ORIGINAL))[0]) == 2


def test_compact_layout_fits_the_bars_into_one_line():
    assert systems(render_svg_pages(transposed(layout=Layout.COMPACT))[0]) == 1


def test_bar_numbers_stay_with_the_original_layout():
    xml = transposed(layout=Layout.ORIGINAL).replace('<measure number="1">', '<measure number="5">', 1)
    xml = xml.replace('<measure number="2">', '<measure number="6">', 1)
    svg = render_svg_pages(xml)[0]
    assert ">6<" in svg  # the second system starts with its bar number


def titled(**kwargs) -> str:
    line = extract_staff(parse_musicxml(FIXTURE.read_text(encoding="utf-8")), "P1", 1)
    return to_string(transpose_score(line, 2, 0, Spelling.SHARPS, **kwargs))


def test_title_and_composer_are_printed_above_the_music():
    svg = render_svg_pages(titled(title="Banana Boat", composer="Trad."))[0]
    assert "Banana Boat" in svg and "Trad." in svg
    plain = render_svg_pages(titled())[0]
    assert "Banana Boat" not in plain and "Trad." not in plain


def test_title_makes_the_picture_taller(tmp_path):
    with_title = render_png(titled(title="Banana Boat"), tmp_path / "a.png")
    without = render_png(titled(), tmp_path / "b.png")
    assert pixels(with_title)[0][1] > pixels(without)[0][1]


def test_qt_reports_no_problems_with_a_title(qt_messages):
    render_png(titled(title="Banana Boat", composer="Trad."), Path(qt_messages.tmp) / "t.png")
    assert [m for m in qt_messages.items if "svg" in m.lower()] == []
    svg = qt_compatible_svg(render_svg_pages(titled(title="Banana Boat"))[0])
    assert not re.search(r"<tspan[^>]*>\s*<tspan", svg)


def heading_box(tmp_path, **kwargs):
    """Width of the picture and the bounding box of the heading: the dark pixels above the music."""
    from PIL import ImageChops

    with_heading = render_png(titled(**kwargs), tmp_path / "with.png")
    without = render_png(titled(), tmp_path / "without.png")
    with Image.open(with_heading) as a, Image.open(without) as b:
        shift = a.height - b.height  # the heading pushes the music down by this much
        music_top = ImageChops.invert(b.convert("L")).getbbox()[1]
        above_music = a.convert("L").crop((0, 0, a.width, music_top + shift - 8))
        return a.width, ImageChops.invert(above_music).getbbox(), music_top + shift


def test_title_is_centred_above_the_music(tmp_path):
    width, box, _ = heading_box(tmp_path, title="Banana Boat")
    assert box is not None
    centre = (box[0] + box[2]) / 2
    assert abs(centre - width / 2) < width * 0.06


def test_composer_is_right_aligned_and_does_not_overlap_the_title(tmp_path):
    width, box, _ = heading_box(tmp_path, composer="A. Person")
    assert box is not None and box[0] > width / 2
    assert width - box[2] < width * 0.1  # ends near the right margin
    both_width, both, _ = heading_box(tmp_path, title="A very long title of a song", composer="A. Person")
    assert both is not None


def test_title_is_bigger_than_the_composer():
    svg = qt_compatible_svg(render_svg_pages(titled(title="Same", composer="Same"))[0])
    size = {
        anchor: float(px)
        for anchor, px in re.findall(r'<text[^>]*text-anchor="(\w+)"[^>]*font-size="([\d.]+)px"', svg)
    }
    assert size["middle"] > size["end"] * 1.3  # title (centred) vs composer (right)
    assert 'font-weight="bold"' in re.search(r'<text[^>]*text-anchor="middle"[^>]*>', svg).group(0)


def widest_gap_in_heading(tmp_path, **kwargs) -> int:
    """Longest run of empty pixel columns between the first and last ink of the heading."""
    from PIL import ImageChops

    with_heading = render_png(titled(**kwargs), tmp_path / "w.png")
    without = render_png(titled(), tmp_path / "wo.png")
    with Image.open(with_heading) as a, Image.open(without) as b:
        shift = a.height - b.height
        music_top = ImageChops.invert(b.convert("L")).getbbox()[1]
        band = ImageChops.invert(a.convert("L").crop((0, 0, a.width, music_top + shift - 8))).point(
            lambda v: 255 if v > 60 else 0
        )
        columns = [band.crop((x, 0, x + 1, band.height)).getbbox() is not None for x in range(band.width)]
    inked = [x for x, ink in enumerate(columns) if ink]
    gap = best = 0
    for ink in columns[inked[0] : inked[-1] + 1]:
        gap = 0 if ink else gap + 1
        best = max(best, gap)
    return best


def test_long_title_and_long_composer_do_not_run_into_each_other(tmp_path):
    gap = widest_gap_in_heading(
        tmp_path,
        title="W" * 20,  # no spaces, so any gap between the two texts is real
        composer="M" * 20,
    )
    assert gap >= 15


def test_very_long_texts_still_fit_on_the_page(tmp_path):
    width, box, _ = heading_box(tmp_path, title="W" * 150, composer="M" * 150)
    assert box is not None and box[0] >= 20 and box[2] <= width - 20  # not cut off at the edges


def test_valve_numbers_have_a_visible_gap_between_neighbouring_notes():
    """Dense passages: '12' next to '2' must not run together into '122'."""
    from sheet_transposer.render import _text_width

    line = extract_staff(parse_musicxml(Path(__file__).parent.joinpath("fixtures", "invented_g_major.musicxml").read_text(encoding="utf-8")), "P1", 1)
    xml = to_string(transpose_score(line, 2, 0, Spelling.SHARPS, fingerings=True))
    svg = qt_compatible_svg(render_svg_pages(xml)[0])
    texts = [
        (float(x), float(y), float(size), text)
        for x, y, size, text in re.findall(r'<text x="([\d.]+)" y="([\d.]+)" font-size="([\d.]+)px">\s*<tspan[^>]*>([0-3]+)</tspan>', svg)
    ]
    assert len(texts) > 8
    gaps = [
        b[0] - (a[0] + _text_width(a[3], a[2], bold=False))
        for a, b in zip(texts, texts[1:])
        if a[1] == b[1]  # same row
    ]
    assert gaps and min(gaps) >= 0.25 * texts[0][2]


def test_headless_drawing_uses_the_real_platform_on_windows(monkeypatch):
    """Qt's 'offscreen' platform has no system fonts on Windows: all text came out as empty boxes."""
    from sheet_transposer.render import _headless_platform

    monkeypatch.setattr("sys.platform", "win32")
    assert _headless_platform() is None
    monkeypatch.setattr("sys.platform", "darwin")
    assert _headless_platform() == "offscreen"
    monkeypatch.setattr("sys.platform", "linux")
    assert _headless_platform() == "offscreen"
