"""Engraving: MusicXML -> SVG (Verovio) -> PNG or PDF (Qt).

Qt's SVG renderer implements SVG Tiny 1.2, which Verovio's output slightly exceeds.
`qt_compatible_svg` rewrites the two affected constructs (a nested <svg> and text
sizes set on an inner <tspan>); the result is checked by tests/test_render.py.
"""

from __future__ import annotations

import html
import locale
import os
import re
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import verovio
from PySide6.QtCore import QByteArray, QMarginsF, QRectF
from PySide6.QtGui import (
    QColor,
    QFontDatabase,
    QImage,
    QPageLayout,
    QPageSize,
    QPainter,
    QPdfWriter,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

from .musicxml_io import parse_musicxml, to_string

LYRIC_WORD_SPACE = 4  # staff spaces between neighbouring texts above the notes
PNG_WIDTH = 1654  # pixels; A4 width at 200 dpi
PDF_DPI = 300

_BASE_OPTIONS = {
    "pageWidth": 2100,  # A4 in tenths of a millimetre
    "pageHeight": 2970,
    "pageMarginTop": 100,
    "pageMarginBottom": 100,
    "pageMarginLeft": 100,
    "pageMarginRight": 100,
    "scale": 50,
    "font": "Leland",  # the music font of MuseScore: slimmer note heads than Leipzig
    "header": "none",
    "footer": "none",
    "breaks": "auto",
    "svgViewBox": True,
}

_qt_app = None
verovio.enableLog(verovio.LOG_OFF)


def _headless_platform() -> str | None:
    """Qt platform for drawing without a window. Qt's 'offscreen' platform has no system fonts
    on Windows (all text becomes empty boxes), so Windows uses its real platform; that needs no
    visible window, only the normal desktop session of a logged-in user."""
    return None if sys.platform == "win32" else "offscreen"


def _ensure_qt() -> None:
    """Qt's painting classes need an application object; create a headless one if needed.

    A QApplication (not just QGuiApplication) so that windows still work if the GUI
    starts later in the same process.
    """
    global _qt_app
    if QApplication.instance() is None:
        platform = _headless_platform()
        if platform:
            os.environ.setdefault("QT_QPA_PLATFORM", platform)
        _qt_app = QApplication([])


_TEXT_FONTS = ("Arial", "Helvetica", "Liberation Sans", "DejaVu Sans")


def _text_font() -> str:
    """A font for note names and bar numbers that exists on this system (Windows: Arial,
    macOS: Helvetica/Arial); avoids Qt's slow lookup of generic family names."""
    _ensure_qt()
    available = set(QFontDatabase.families())
    return next((name for name in _TEXT_FONTS if name in available), "sans-serif")


@contextmanager
def _c_number_format() -> Iterator[None]:
    """Make the engraver write numbers with a decimal point.

    Qt adopts the system locale for the whole process. Under a German or French locale the
    engraver (C++) then writes `scale(0,72, 0,72)`, which Qt's SVG renderer ignores: every
    music symbol came out 1.4 times too large, so note heads looked far too fat.
    """
    previous = locale.setlocale(locale.LC_NUMERIC)
    locale.setlocale(locale.LC_NUMERIC, "C")
    try:
        yield
    finally:
        locale.setlocale(locale.LC_NUMERIC, previous)


def _verovio_data_dir() -> Path:
    return Path(verovio.__file__).parent / "data"


@contextmanager
def _resource_path() -> Iterator[str]:
    """The font folder as the engraver wants to be told about it.

    The engraver (C++) cannot open non-ASCII absolute paths on Windows, for example when the program
    was extracted to C:\\Users\\Müller\\... . A relative path is plain ASCII: for such folders the
    program works inside the font folder's parent for the duration of the engraving.
    """
    data = _verovio_data_dir()
    if str(data).isascii():
        yield str(data)
        return
    try:
        previous: str | None = os.getcwd()
    except OSError:
        previous = None
    os.chdir(data.parent)
    try:
        yield data.name
    finally:
        if previous is not None:
            os.chdir(previous)


def render_svg_pages(musicxml: str, fit_height: bool = True) -> list[str]:
    """Engrave the score; one SVG string per page. `fit_height` trims each page to its content."""
    root = parse_musicxml(musicxml)
    for name in root.iter("part-name"):
        name.text = ""
    with _c_number_format(), _resource_path() as resources:
        toolkit = verovio.toolkit(False)
        toolkit.setResourcePath(resources)
        has_breaks = any(p.get("new-system") == "yes" for p in root.iter("print"))
        breaks = "encoded" if has_breaks else "auto"  # encoded = the line breaks in the score
        header = "auto" if root.find("credit") is not None else "none"  # title and composer
        # Note names and valve numbers above the notes must not run together in dense passages.
        word_space = {"lyricWordSpace": LYRIC_WORD_SPACE} if root.find(".//lyric") is not None else {}
        toolkit.setOptions(
            {
                **_BASE_OPTIONS,
                "adjustPageHeight": fit_height,
                "breaks": breaks,
                "header": header,
                **word_space,
            }
        )
        if not toolkit.loadData(to_string(root)) or toolkit.getPageCount() == 0:
            raise ValueError("The score could not be engraved.")
        pages = [toolkit.renderToSVG(page) for page in range(1, toolkit.getPageCount() + 1)]
    if not any("class=\"note" in page for page in pages):
        raise ValueError("The score contains no notes.")
    return pages


_HEADING_TEXT = (
    r'<text[^>]*>\s*<tspan([^>]*class="rend"[^>]*)>\s*'
    r'<tspan font-size="([\d.]+px)">([^<]*)</tspan>\s*</tspan>\s*</text>'
)


PAGE_TEXT_WIDTH = 19000  # width of the area inside the page margins, in the engraver's units
HEADING_GAP = 600  # least space between title and composer
_NARROW, _WIDE = "ijlI.,;:!|' ", "WM"


def _text_width(text: str, size: float, bold: bool) -> float:
    """A cautious estimate of the width of `text` in a sans-serif font of `size`."""
    em = 0.0
    for ch in html.unescape(text):
        if ch in _NARROW:
            em += 0.3
        elif ch in _WIDE:
            em += 0.95
        elif ch.isupper():
            em += 0.72
        else:
            em += 0.58
    return em * size * (1.1 if bold else 1.0)


def _fit_heading(title: tuple[str, float] | None, composer: tuple[str, float] | None, base: float):
    """Font sizes (title, composer) at which the texts fit the page and do not touch.

    The title is centred, the composer right-aligned. Larger is preferred: the title 1.6 times
    and the composer 0.9 times the engraver's size, both scaled down together when needed.
    """
    for scale in (1.0, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3):
        for title_factor in (1.6, 1.4, 1.2, 1.0):
            size_title = base * scale * title_factor
            size_composer = base * scale * 0.9
            fits = True
            right_of_title = 0.0
            if title:
                half = _text_width(title[0], size_title, bold=True) / 2
                fits = half <= PAGE_TEXT_WIDTH / 2
                right_of_title = PAGE_TEXT_WIDTH / 2 + half
            if fits and composer:
                left_of_composer = PAGE_TEXT_WIDTH - _text_width(composer[0], size_composer, bold=False)
                fits = left_of_composer >= 0 and (not title or right_of_title + HEADING_GAP <= left_of_composer)
            if fits:
                return size_title, size_composer
    return base * 0.3 * 1.0, base * 0.3 * 0.9


def _fit_headings(svg: str) -> str:
    """Rewrite the title/composer texts for Qt: position on <text>, fitted sizes, bold title.

    Qt ignores x, y and text-anchor on a <tspan>, so they move to the <text>. The engraver
    ignores the font size of credits, so the sizes are chosen here.
    """
    matches = list(re.finditer(_HEADING_TEXT, svg))
    if not matches:
        return svg
    entries = []
    for match in matches:
        placed = {
            name: value.group(1)
            for name in ("x", "y", "text-anchor")
            if (value := re.search(rf'\b{name}="([^"]*)"', match.group(1)))
        }
        size = float(match.group(2).removesuffix("px"))
        entries.append((match, placed, size, match.group(3)))
    title = next(((text, size) for _, placed, size, text in entries if placed.get("text-anchor") == "middle"), None)
    composer = next(((text, size) for _, placed, size, text in entries if placed.get("text-anchor") != "middle"), None)
    size_title, size_composer = _fit_heading(title, composer, entries[0][2])
    out = svg
    for match, placed, _, text in reversed(entries):
        is_title = placed.get("text-anchor") == "middle"
        attributes = "".join(f' {name}="{value}"' for name, value in placed.items())
        size = size_title if is_title else size_composer
        weight = ' font-weight="bold"' if is_title else ""
        element = f'<text{attributes} font-size="{size:g}px"{weight}>{text}</text>'
        out = out[: match.start()] + element + out[match.end() :]
    return out


def qt_compatible_svg(svg: str) -> str:
    """Rewrite Verovio SVG so that Qt (SVG Tiny 1.2) renders it completely."""
    outer = re.search(r'<svg viewBox="0 0 ([\d.]+) ([\d.]+)"', svg)
    inner = re.search(r'<svg class="definition-scale"([^>]*?)viewBox="0 0 ([\d.]+) ([\d.]+)"\s*>', svg)
    if outer is None or inner is None:
        raise ValueError("unexpected SVG structure from the engraver")
    scale_x = float(outer.group(1)) / float(inner.group(2))
    scale_y = float(outer.group(2)) / float(inner.group(3))
    attributes = inner.group(1).replace('font-family="Times, serif"', f'font-family="{_text_font()}"')
    group = (
        f'<g class="definition-scale"{attributes}stroke="currentColor" '
        f'transform="scale({scale_x},{scale_y})">'
    )
    flat = svg[: inner.start()] + group + svg[inner.end() :]
    last = flat.rfind("</svg>")
    nested_end = flat.rfind("</svg>", 0, last)
    flat = flat[:nested_end] + "</g>" + flat[nested_end + len("</svg>") :]

    def text_size(match: re.Match) -> str:
        size = re.search(r'<tspan[^>]*font-size="([\d.]+px)"', match.group(0))
        if size is None:
            return match.group(0)
        return match.group(0).replace('font-size="0px"', f'font-size="{size.group(1)}"', 1)

    flat = re.sub(r'<text[^>]*font-size="0px".*?</text>', text_size, flat, flags=re.S)
    # SVG Tiny allows no <tspan> inside a <tspan>: keep only the inner one.
    flat = re.sub(
        r'<tspan[^>]*class="text"[^>]*>\s*(<tspan[^>]*>[^<]*</tspan>)\s*</tspan>', r"\1", flat
    )
    return _fit_headings(flat)


def _renderer(svg: str) -> QSvgRenderer:
    renderer = QSvgRenderer(QByteArray(qt_compatible_svg(svg).encode("utf-8")))
    if not renderer.isValid():
        raise ValueError("The engraved page could not be drawn.")
    return renderer


def render_png(musicxml: str, target: Path) -> Path:
    """All pages stacked into one PNG, PNG_WIDTH pixels wide, white background."""
    image = render_image(musicxml)
    if not image.save(str(target), "PNG"):
        raise OSError(f"could not write {target}")
    return target


def render_image(musicxml: str) -> QImage:
    """All pages stacked into one image, PNG_WIDTH pixels wide, white background."""
    _ensure_qt()
    renderers = [_renderer(svg) for svg in render_svg_pages(musicxml, fit_height=True)]
    heights = []
    for renderer in renderers:
        size = renderer.defaultSize()
        heights.append(round(PNG_WIDTH * size.height() / size.width()))
    image = QImage(PNG_WIDTH, sum(heights), QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    top = 0
    for renderer, height in zip(renderers, heights):
        renderer.render(painter, QRectF(0, top, PNG_WIDTH, height))
        top += height
    painter.end()
    return image


def render_pdf(musicxml: str, target: Path) -> Path:
    """Vector PDF, one A4 page per engraved page."""
    _ensure_qt()
    renderers = [_renderer(svg) for svg in render_svg_pages(musicxml, fit_height=False)]
    writer = QPdfWriter(str(target))
    writer.setResolution(PDF_DPI)
    writer.setPageLayout(
        QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait, QMarginsF())
    )
    writer.setCreator("sheet-transposer")
    painter = QPainter(writer)
    for index, renderer in enumerate(renderers):
        if index:
            writer.newPage()
        renderer.render(painter, QRectF(0, 0, writer.width(), writer.height()))
    painter.end()
    return target
