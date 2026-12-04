"""Desktop window (PySide6).

Flow: open image -> (optionally drag a rectangle over the notes) -> Recognize ->
pick a staff -> choose transposition, octave, key spelling, note names -> Save.

The user's file is never decoded by Qt: it is validated and re-encoded by
image_input first, and only that clean copy is displayed and recognized. Temporary
files live in one folder that is removed when the window closes. No settings are
stored.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QRect, QRectF, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QIcon, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .image_input import InputImageError, prepare_image
from .models import ModelError, verify_models
from .musicxml_io import (
    KeyMode,
    Layout,
    NameStyle,
    StaffInfo,
    extract_staff,
    list_staves,
    parse_musicxml,
    suggest_octave_for,
    to_string,
    transpose_score,
)
from .omr import RecognitionError, recognize
from .render import render_image, render_pdf
from .transpose import (
    DEFAULT_SOURCE_OFFSET,
    DEFAULT_TARGET_OFFSET,
    TRANSPOSITION_LABELS,
    TRUMPET_OFFSET,
    semitones_between,
)

SOURCE_URL = "https://github.com/sidequest-s/sheet-transposer"
THUMBNAIL_SIZE = QSize(420, 70)
KEY_MODE_LABELS = {
    KeyMode.FEWER: "Transposed key – fewer accidentals (default)",
    KeyMode.SHARPS: "Transposed key – prefer ♯",
    KeyMode.FLATS: "Transposed key – prefer ♭",
    KeyMode.MAX2: "At most 2 ♯/♭ in the key signature",
    KeyMode.MAX1: "At most 1 ♯/♭ in the key signature",
    KeyMode.NONE: "No key signature (accidentals in the notes)",
}
TEXT_DELAY_MS = 500  # wait this long after typing before the preview is redrawn
STEPS = (
    "Open an image (toolbar: Open image…).",
    "Optional: drag a rectangle around the notes.",
    "Click Recognize.",
    "Pick the staff you want in the list.",
    "Choose the instrument of the sheet and the one to write for.",
    "Optional: title, composer, key, note names, valve numbers, line layout.",
    "Check the preview, then click Save.",
)
LAYOUT_LABELS = {
    Layout.COMPACT: "Compact – as many bars per line as fit (default)",
    Layout.ORIGINAL: "Keep the line breaks of the original",
}


def message_box(
    parent: QWidget | None,
    icon: QMessageBox.Icon,
    title: str,
    text: str,
    buttons: QMessageBox.StandardButton = QMessageBox.StandardButton.Ok,
) -> QMessageBox:
    """A message box drawn by Qt itself. The native macOS alert (NSAlert) crashed on
    recent macOS versions while drawing its icon, so native message boxes are never used."""
    box = QMessageBox(icon, title, text, buttons, parent)
    box.setOption(QMessageBox.Option.DontUseNativeDialog)
    return box


def show_message(parent: QWidget | None, icon: QMessageBox.Icon, title: str, text: str) -> None:
    message_box(parent, icon, title, text).exec()


def ask(parent: QWidget | None, title: str, text: str, yes: str = "Yes", no: str = "No") -> bool:
    buttons = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
    box = message_box(parent, QMessageBox.Icon.Question, title, text, buttons)
    box.button(QMessageBox.StandardButton.Yes).setText(yes)
    box.button(QMessageBox.StandardButton.No).setText(no)
    box.setDefaultButton(QMessageBox.StandardButton.No)
    return box.exec() == QMessageBox.StandardButton.Yes


class PixmapView(QGraphicsView):
    """Shows one pixmap, scaled to fit the view."""

    def __init__(self) -> None:
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self._item = QGraphicsPixmapItem()
        self.scene().addItem(self._item)
        self.setMinimumSize(300, 200)

    def set_pixmap(self, pixmap: QPixmap) -> None:
        self._item.setPixmap(pixmap)
        self.scene().setSceneRect(QRectF(pixmap.rect()))
        self._fit()

    def pixmap(self) -> QPixmap:
        return self._item.pixmap()

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        if not self._item.pixmap().isNull():
            self.fitInView(self._item, Qt.AspectRatioMode.KeepAspectRatio)


class ImageView(PixmapView):
    """The original image; dragging a rectangle selects the area to recognize."""

    def __init__(self) -> None:
        super().__init__()
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.rubberBandChanged.connect(self._on_rubber_band)
        self._frame = QGraphicsRectItem()
        self._frame.setPen(QPen(Qt.GlobalColor.blue, 0, Qt.PenStyle.DashLine))
        self.scene().addItem(self._frame)
        self._selection: QRectF | None = None

    def set_pixmap(self, pixmap: QPixmap) -> None:
        super().set_pixmap(pixmap)
        self.clear_selection()

    def clear_selection(self) -> None:
        self._selection = None
        self._frame.setRect(QRectF())

    def crop(self) -> tuple[int, int, int, int] | None:
        if self._selection is None:
            return None
        r = self._selection.toRect()
        return (r.left(), r.top(), r.right() + 1, r.bottom() + 1)

    def _on_rubber_band(self, viewport_rect: QRect, start, end) -> None:
        if viewport_rect.isNull():  # drag finished
            return
        bounds = QRectF(self.pixmap().rect())
        selection = QRectF(start, end).normalized().intersected(bounds)
        if selection.width() >= 10 and selection.height() >= 10:
            self._selection = selection
            self._frame.setRect(selection)


class RecognitionThread(QThread):
    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(self, image: Path, crop: tuple[int, int, int, int] | None) -> None:
        super().__init__()
        self.image, self.crop = image, crop

    def run(self) -> None:
        try:
            self.succeeded.emit(recognize(self.image, self.crop))
        except (InputImageError, RecognitionError) as error:
            self.failed.emit(str(error))
        except Exception:  # noqa: BLE001 - never crash the window
            self.failed.emit("Unexpected error during recognition.")


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Sheet Transposer")
        self.work_dir = tempfile.mkdtemp(prefix="sheet-transposer-")
        self.source: Path | None = None
        self.clean_image: Path | None = None
        self.crop_offset = (0, 0)
        self.score = None
        self.staves: list[StaffInfo] = []
        self.line = None
        self.result_xml = ""
        self.suggested_octave = 0
        self._thread: RecognitionThread | None = None
        self._models_ok = True
        self._build_ui()
        self._check_models()

    # --- layout -------------------------------------------------------------

    def _build_ui(self) -> None:
        open_action = QAction("Open image…", self)
        open_action.triggered.connect(self._choose_image)
        about_action = QAction("About", self)
        about_action.triggered.connect(self._about)
        toolbar = self.addToolBar("Main")
        toolbar.addAction(open_action)
        self.recognize_button = QPushButton("Recognize")
        self.recognize_button.setEnabled(False)
        self.recognize_button.clicked.connect(self._start_recognition)
        toolbar.addWidget(self.recognize_button)
        toolbar.addAction(about_action)

        self.image_view = ImageView()
        self.result_view = PixmapView()
        original = self._titled("Original — drag a rectangle over the notes (optional)", self.image_view)
        result = self._titled("Result", self.result_view)
        splitter = QSplitter()
        splitter.addWidget(original)
        splitter.addWidget(result)

        self.staff_list = QListWidget()
        self.staff_list.setIconSize(THUMBNAIL_SIZE)
        self.staff_list.setMaximumHeight(170)
        self.staff_list.currentRowChanged.connect(self._on_staff_changed)

        self.source_instrument = self._instrument_combo(DEFAULT_SOURCE_OFFSET)
        self.target_instrument = self._instrument_combo(DEFAULT_TARGET_OFFSET)
        instrument_row = QHBoxLayout()
        instrument_row.addWidget(QLabel("Sheet is for"))
        instrument_row.addWidget(self.source_instrument, stretch=1)
        instrument_row.addWidget(QLabel("→ write for"))
        instrument_row.addWidget(self.target_instrument, stretch=1)
        self.valves_check = QCheckBox("Trumpet valve numbers above the notes")
        self.valves_check.setToolTip("Standard fingerings of the Bb trumpet, e.g. 0 = open, 12 = valves 1 and 2")
        self.valves_check.toggled.connect(self._on_option_toggled)
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("optional")
        self.composer_edit = QLineEdit()
        self.composer_edit.setPlaceholderText("optional")
        self._text_timer = QTimer(self)
        self._text_timer.setSingleShot(True)
        self._text_timer.setInterval(TEXT_DELAY_MS)
        self._text_timer.timeout.connect(self._update_preview)
        for edit in (self.title_edit, self.composer_edit):
            edit.textChanged.connect(lambda _: self._text_timer.start())

        self.source_instrument.currentIndexChanged.connect(self._on_semitones_changed)
        self.target_instrument.currentIndexChanged.connect(self._on_semitones_changed)

        self.octave_buttons = QButtonGroup(self)
        octave_row = QHBoxLayout()
        for value in (-1, 0, 1):
            button = QRadioButton(f"{value:+d}" if value else "0")
            button.setProperty("octave", value)
            self.octave_buttons.addButton(button)
            octave_row.addWidget(button)
        octave_row.addStretch()
        self.octave_buttons.buttonClicked.connect(lambda _: self._update_preview())

        self.key_mode = QComboBox()
        for mode, label in KEY_MODE_LABELS.items():
            self.key_mode.addItem(label, mode)
        self.key_mode.currentIndexChanged.connect(lambda _: self._update_preview())

        self.layout_mode = QComboBox()
        for mode, label in LAYOUT_LABELS.items():
            self.layout_mode.addItem(label, mode)
        self.layout_mode.currentIndexChanged.connect(lambda _: self._update_preview())

        self.first_bar = QSpinBox()
        self.first_bar.setRange(1, 9999)
        self.first_bar.setToolTip("Bar number of the first bar in the image, as printed in the original")
        self.first_bar.valueChanged.connect(lambda _: self._update_preview())

        names_row = QHBoxLayout()
        self.names_check = QCheckBox("Note names above the notes")
        self.names_english = QRadioButton("English (B, Bb)")
        self.names_german = QRadioButton("German (H, B)")
        self.names_english.setChecked(True)
        names_group = QButtonGroup(self)
        names_row.addWidget(self.names_check)
        for button in (self.names_english, self.names_german):
            names_group.addButton(button)
            names_row.addWidget(button)
            button.toggled.connect(self._on_option_toggled)
        self.names_check.toggled.connect(self._on_option_toggled)
        names_row.addStretch()

        save_row = QHBoxLayout()
        self.pdf_check = QCheckBox("Also save PDF")
        self.musicxml_check = QCheckBox("Also save MusicXML")
        self.save_button = QPushButton("Save")
        self.save_button.setEnabled(False)
        self.save_button.clicked.connect(self.save)
        save_row.addWidget(self.pdf_check)
        save_row.addWidget(self.musicxml_check)
        save_row.addStretch()
        save_row.addWidget(self.save_button)

        folder_row = QHBoxLayout()
        self.output_folder = QLineEdit()
        self.output_folder.setReadOnly(True)
        change = QPushButton("Change…")
        change.clicked.connect(self._choose_folder)
        folder_row.addWidget(self.output_folder)
        folder_row.addWidget(change)

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.addRow("Staff:", self.staff_list)
        form.addRow("Instruments:", instrument_row)
        form.addRow("Title:", self.title_edit)
        form.addRow("Composer:", self.composer_edit)
        form.addRow("Octave:", octave_row)
        form.addRow("Key signature:", self.key_mode)
        form.addRow("", names_row)
        form.addRow("", self.valves_check)
        form.addRow("Line layout:", self.layout_mode)
        form.addRow("First bar number:", self.first_bar)
        form.addRow("Output folder:", folder_row)
        form.addRow("", save_row)
        controls = QWidget()
        controls.setLayout(form)

        self.steps_view = QTextEdit()
        self.steps_view.setReadOnly(True)
        self.steps_view.setFixedWidth(230)
        self._highlight: tuple[int, ...] = ()
        self._set_steps((1,))

        main = QWidget()
        main_layout = QVBoxLayout(main)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addWidget(splitter, stretch=1)
        main_layout.addWidget(controls)
        central = QWidget()
        layout = QHBoxLayout(central)
        layout.addWidget(main, stretch=1)
        layout.addWidget(self._titled("How it works", self.steps_view))
        self.setCentralWidget(central)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setMaximumWidth(160)
        self.progress.hide()
        self.statusBar().addPermanentWidget(self.progress)
        self.resize(1200, 860)

    @staticmethod
    def _instrument_combo(default: int) -> QComboBox:
        """-11..+11: written minus sounding pitch of the instrument, with typical instruments named."""
        combo = QComboBox()
        for value in range(-11, 12):
            text = f"{value:+d}" if value else "0"
            label = TRANSPOSITION_LABELS.get(value)
            if label:
                text += f"  ({label})"
            combo.addItem(text, value)
        combo.setCurrentIndex(combo.findData(default))
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(14)
        return combo

    def semitones(self) -> int:
        """The shift from the sheet's instrument to the target instrument."""
        return semitones_between(self.source_instrument.currentData(), self.target_instrument.currentData())

    def _is_trumpet(self) -> bool:
        return self.target_instrument.currentData() == TRUMPET_OFFSET

    def highlighted_steps(self) -> tuple[int, ...]:
        return self._highlight

    def _set_steps(self, current: tuple[int, ...]) -> None:
        self._highlight = current
        lines = [
            f"<b>{number}. {text}</b>" if number in current else f"{number}. {text}"
            for number, text in enumerate(STEPS, start=1)
        ]
        self.steps_view.setHtml("".join(f"<p style='margin:0 0 8px 0'>{line}</p>" for line in lines))

    @staticmethod
    def _titled(title: str, widget: QWidget) -> QWidget:
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel(title))
        layout.addWidget(widget)
        return box

    # --- actions --------------------------------------------------------------

    def _check_models(self) -> None:
        try:
            verify_models()
        except ModelError as error:
            self._models_ok = False
            show_message(
                self,
                QMessageBox.Icon.Critical,
                "Recognition unavailable",
                f"{error}\n\nPlease download the program again from the official release page.",
            )

    def _choose_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open image", "", "Images (*.png *.jpg *.jpeg)")
        if path:
            self.load_image(Path(path))

    def load_image(self, path: Path) -> None:
        display_dir = Path(self.work_dir) / "display"
        try:
            clean = prepare_image(path, display_dir)
        except InputImageError as error:
            show_message(self, QMessageBox.Icon.Warning, "Cannot open image", str(error))
            return
        self.source, self.clean_image = path, clean
        self.image_view.set_pixmap(QPixmap(str(clean)))
        self.set_output_folder(path.parent)
        self._reset_result()
        self._set_steps((2, 3))
        self.recognize_button.setEnabled(self._models_ok)
        self.statusBar().showMessage("Optional: drag a rectangle over the notes, then click Recognize.")

    def set_output_folder(self, folder: Path) -> None:
        self.output_folder.setText(str(folder))

    def _choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Output folder", self.output_folder.text())
        if folder:
            self.set_output_folder(Path(folder))

    def _start_recognition(self) -> None:
        if self.clean_image is None or self._thread is not None:
            return
        crop = self.image_view.crop()
        self.crop_offset = (crop[0], crop[1]) if crop else (0, 0)
        self._thread = RecognitionThread(self.clean_image, crop)
        self._thread.succeeded.connect(self.apply_recognition)
        self._thread.failed.connect(self._recognition_failed)
        self._thread.finished.connect(self._recognition_done)
        self.recognize_button.setEnabled(False)
        self.progress.show()
        self.statusBar().showMessage("Recognizing notes…")
        self._thread.start()

    def _recognition_done(self) -> None:
        self.progress.hide()
        self.recognize_button.setEnabled(self._models_ok)
        self._thread = None

    def _recognition_failed(self, message: str) -> None:
        self.statusBar().clearMessage()
        show_message(self, QMessageBox.Icon.Warning, "Recognition failed", message)

    def apply_recognition(self, musicxml: str) -> None:
        self.score = parse_musicxml(musicxml)
        self.staves = list_staves(self.score)
        self.staff_list.blockSignals(True)
        self.staff_list.clear()
        first_usable = None
        for staff in self.staves:
            text = f"{staff.index}: {staff.name or 'Staff'}  ({staff.note_count} notes)"
            item = QListWidgetItem(self._thumbnail(staff), text)
            if staff.suspected_drums:
                item.setText(text + "  — drums, not supported")
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled & ~Qt.ItemFlag.ItemIsSelectable)
            elif first_usable is None:
                first_usable = staff.index - 1
            self.staff_list.addItem(item)
        self.staff_list.blockSignals(False)
        if first_usable is None:
            self.statusBar().showMessage("No usable staff was recognized.")
            return
        self.staff_list.setCurrentRow(first_usable)
        self._on_staff_changed(first_usable)
        self._set_steps((4, 5, 6, 7))
        self.statusBar().showMessage("Recognized. Check the result before saving.")

    def _thumbnail(self, staff: StaffInfo) -> QIcon:
        pixmap = self.image_view.pixmap()
        if staff.box is None or pixmap.isNull():
            return QIcon()
        left, top, right, bottom = staff.box
        top += self.crop_offset[1]
        bottom += self.crop_offset[1]
        margin = max(20, (bottom - top) // 2)
        area = QRect(0, max(0, top - margin), pixmap.width(), bottom - top + 2 * margin)
        return QIcon(pixmap.copy(area.intersected(pixmap.rect())))

    def _on_staff_changed(self, row: int) -> None:
        if row < 0 or row >= len(self.staves) or self.score is None:
            return
        staff = self.staves[row]
        self.line = extract_staff(self.score, staff.part_id, staff.staff)
        self._apply_suggested_octave()
        self._update_preview()

    def _on_semitones_changed(self) -> None:
        self.valves_check.setEnabled(self._is_trumpet())
        if not self._is_trumpet():
            self.valves_check.setChecked(False)  # valve numbers exist for the Bb trumpet only
        if self.line is not None:
            self._apply_suggested_octave()
            self._update_preview()

    def _on_option_toggled(self, checked: bool = True) -> None:
        if checked or self.sender() in (self.names_check, self.valves_check):
            self._update_preview()

    def _apply_suggested_octave(self) -> None:
        mode: KeyMode = self.key_mode.currentData()
        self.suggested_octave = (
            suggest_octave_for(self.line, self.semitones(), mode.spelling) if self._is_trumpet() else 0
        )
        for button in self.octave_buttons.buttons():
            value = button.property("octave")
            base = f"{value:+d}" if value else "0"
            button.setText(base + (" (suggested)" if value == self.suggested_octave else ""))
            button.setChecked(value == self.suggested_octave)

    def _octave(self) -> int:
        checked = self.octave_buttons.checkedButton()
        return checked.property("octave") if checked else self.suggested_octave

    def _update_preview(self) -> None:
        if self.line is None:
            return
        names = None
        if self.names_check.isChecked():
            names = NameStyle.GERMAN if self.names_german.isChecked() else NameStyle.ENGLISH
        transposed = transpose_score(
            self.line,
            self.semitones(),
            self._octave(),
            self.key_mode.currentData(),
            names,
            first_measure=self.first_bar.value(),
            layout=self.layout_mode.currentData(),
            title=self.title_edit.text(),
            composer=self.composer_edit.text(),
            mark_range=self._is_trumpet(),
            fingerings=self.valves_check.isChecked(),
        )
        self.result_xml = to_string(transposed)
        try:
            self.result_view.set_pixmap(QPixmap.fromImage(render_image(self.result_xml)))
        except ValueError as error:
            self.statusBar().showMessage(str(error))
            return
        self.save_button.setEnabled(True)

    def _reset_result(self) -> None:
        self.score, self.staves, self.line, self.result_xml = None, [], None, ""
        self.staff_list.clear()
        self.result_view.set_pixmap(QPixmap())
        self.save_button.setEnabled(False)

    def save(self) -> None:
        if not self.result_xml or self.source is None:
            return
        folder = Path(self.output_folder.text())
        stem = f"{self.source.stem}_transposed_{self.semitones():+d}"
        targets = [folder / f"{stem}.png"]
        if self.pdf_check.isChecked():
            targets.append(folder / f"{stem}.pdf")
        if self.musicxml_check.isChecked():
            targets.append(folder / f"{stem}.musicxml")
        existing = [t.name for t in targets if t.exists()]
        if existing:
            question = (
                f"These files already exist in\n{folder}\n\n" + "\n".join(existing) + "\n\nOverwrite them?"
            )
            if not ask(self, "Overwrite?", question, yes="Overwrite", no="Cancel"):
                return
        try:
            for target in targets:
                if target.suffix == ".png":
                    if not self.result_view.pixmap().save(str(target), "PNG"):
                        raise OSError(f"could not write {target}")
                elif target.suffix == ".pdf":
                    render_pdf(self.result_xml, target)
                else:
                    target.write_text(self.result_xml, encoding="utf-8")
        except OSError as error:
            show_message(self, QMessageBox.Icon.Warning, "Saving failed", str(error))
            return
        self.statusBar().showMessage(f"Saved to {folder}: " + ", ".join(t.name for t in targets))

    def _about(self) -> None:
        show_message(
            self,
            QMessageBox.Icon.Information,
            "About Sheet Transposer",
            f"Sheet Transposer {__version__}<br>"
            "Works offline. No data leaves this computer.<br><br>"
            "Free software under the GNU AGPL v3. Source code: "
            f'<a href="{SOURCE_URL}">{SOURCE_URL}</a><br>'
            "Note recognition by homr; engraving by Verovio.",
        )

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        if self._thread is not None:
            self._thread.wait()
        shutil.rmtree(self.work_dir, ignore_errors=True)
        super().closeEvent(event)


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return app.exec()
