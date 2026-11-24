"""Engraving: MusicXML -> SVG (Verovio) -> PNG or PDF (Qt).

Qt's SVG renderer implements SVG Tiny 1.2, which Verovio's output slightly exceeds.
`qt_compatible_svg` rewrites the two affected constructs (a nested <svg> and text
sizes set on an inner <tspan>); the result is checked by tests/test_render.py.
"""

from __future__ import annotations

import locale
import os
import re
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


def _ensure_qt() -> None:
    """Qt's painting classes need an application object; create a headless one if needed.

    A QApplication (not just QGuiApplication) so that windows still work if the GUI
    starts later in the same process.
    """
    global _qt_app
    if QApplication.instance() is None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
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


def render_svg_pages(musicxml: str, fit_height: bool = True) -> list[str]:
    """Engrave the score; one SVG string per page. `fit_height` trims each page to its content."""
    root = parse_musicxml(musicxml)
    for name in root.iter("part-name"):
        name.text = ""
    with _c_number_format():
        toolkit = verovio.toolkit(False)
        toolkit.setResourcePath(str(Path(verovio.__file__).parent / "data"))
        has_breaks = any(p.get("new-system") == "yes" for p in root.iter("print"))
        breaks = "encoded" if has_breaks else "auto"  # encoded = the line breaks in the score
        toolkit.setOptions({**_BASE_OPTIONS, "adjustPageHeight": fit_height, "breaks": breaks})
        if not toolkit.loadData(to_string(root)) or toolkit.getPageCount() == 0:
            raise ValueError("The score could not be engraved.")
        pages = [toolkit.renderToSVG(page) for page in range(1, toolkit.getPageCount() + 1)]
    if not any("class=\"note" in page for page in pages):
        raise ValueError("The score contains no notes.")
    return pages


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
    return re.sub(
        r'<tspan[^>]*class="text"[^>]*>\s*(<tspan[^>]*>[^<]*</tspan>)\s*</tspan>', r"\1", flat
    )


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
