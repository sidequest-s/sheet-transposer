"""Tests for the desktop window, run headless (no recognition: a fixture score is injected)."""

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from sheet_transposer import app as app_module  # noqa: E402
from sheet_transposer.app import MainWindow, message_box  # noqa: E402
from sheet_transposer.musicxml_io import KeyMode, Layout  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
SCORE = (FIXTURES / "score_four_parts.musicxml").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qt_app, tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "TEXT_DELAY_MS", 0)  # redraw at once after typing
    source = tmp_path / "my screenshot.png"
    source.write_bytes((FIXTURES / "scale_d_major.png").read_bytes())
    win = MainWindow()
    win.load_image(source)
    win.apply_recognition(SCORE)
    yield win
    win.close()


def test_defaults(window, tmp_path):
    assert window.source_instrument.currentData() == 0
    assert window.target_instrument.currentData() == 2
    assert "concert pitch" in window.source_instrument.currentText()
    assert "Bb trumpet" in window.target_instrument.currentText()
    assert window.source_instrument.count() == window.target_instrument.count() == 23
    assert window.semitones() == 2
    assert window.output_folder.text() == str(tmp_path)
    assert window.names_check.isChecked() is False
    assert window.key_mode.currentData() is KeyMode.FEWER
    assert window.key_mode.count() == 6
    assert window.first_bar.value() == 1
    assert window.layout_mode.currentData() is Layout.COMPACT
    assert window.layout_mode.count() == 2


def test_staff_list_with_drums_greyed_out(window):
    items = [window.staff_list.item(i) for i in range(window.staff_list.count())]
    assert len(items) == 5
    enabled = [bool(item.flags() & Qt.ItemFlag.ItemIsEnabled) for item in items]
    assert enabled == [True, True, True, True, False]
    assert "not supported" in items[4].text()
    assert window.staff_list.currentRow() == 0
    assert not items[0].icon().isNull()


def test_preview_and_suggested_octave(window):
    assert not window.result_view.pixmap().isNull()
    checked = [b for b in window.octave_buttons.buttons() if b.isChecked()]
    assert len(checked) == 1 and "suggested" in checked[0].text()


def test_option_changes_update_the_preview(window):
    before = window.result_xml
    window.key_mode.setCurrentIndex(window.key_mode.findData(KeyMode.SHARPS))
    assert window.result_xml != before
    assert "<fifths>7</fifths>" in window.result_xml
    window.names_check.setChecked(True)
    window.names_german.setChecked(True)
    assert "<text>Ais</text>" in window.result_xml


def test_save_writes_selected_files(window, tmp_path, monkeypatch):
    out = tmp_path / "out"
    out.mkdir()
    window.set_output_folder(out)
    window.pdf_check.setChecked(True)
    window.musicxml_check.setChecked(True)
    window.save()
    names = sorted(p.name for p in out.iterdir())
    assert names == [
        "my screenshot_transposed_+2.musicxml",
        "my screenshot_transposed_+2.pdf",
        "my screenshot_transposed_+2.png",
    ]


def test_save_asks_before_overwriting(window, tmp_path, monkeypatch):
    out = tmp_path / "out"
    out.mkdir()
    window.set_output_folder(out)
    target = out / "my screenshot_transposed_+2.png"
    target.write_bytes(b"keep me")
    monkeypatch.setattr(app_module, "ask", lambda *a, **k: False)
    window.save()
    assert target.read_bytes() == b"keep me"
    monkeypatch.setattr(app_module, "ask", lambda *a, **k: True)
    window.save()
    assert target.read_bytes().startswith(b"\x89PNG")


def test_unsupported_image_shows_message(qt_app, tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(app_module, "show_message", lambda *a, **k: shown.append(a[3]))
    bad = tmp_path / "scan.bmp"
    bad.write_bytes(b"BM" + b"\0" * 64)
    win = MainWindow()
    win.load_image(bad)
    assert shown and "PNG" in shown[0]
    assert not win.recognize_button.isEnabled()
    win.close()


def test_temporary_files_are_removed_on_close(qt_app, tmp_path):
    source = tmp_path / "a.png"
    source.write_bytes((FIXTURES / "scale_d_major.png").read_bytes())
    win = MainWindow()
    win.load_image(source)
    work = Path(win.work_dir)
    assert work.exists()
    win.close()
    assert not work.exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.png"]


def test_limited_key_signature_and_first_bar_number(window):
    window.key_mode.setCurrentIndex(window.key_mode.findData(KeyMode.NONE))
    assert "<fifths>0</fifths>" in window.result_xml
    assert "<accidental>" in window.result_xml
    window.first_bar.setValue(5)
    assert '<measure number="5">' in window.result_xml


def test_message_boxes_never_use_the_native_macos_dialog(qt_app):
    # Native NSAlert crashed on a recent macOS version (CoreUI exception while drawing the icon).
    box = message_box(None, QMessageBox.Icon.Warning, "Title", "Text")
    assert box.testOption(QMessageBox.Option.DontUseNativeDialog)


def test_window_code_has_no_static_message_box_calls():
    source = Path(app_module.__file__).read_text(encoding="utf-8")
    for call in ("question(", "warning(", "critical(", "information(", "about("):
        assert f"QMessageBox.{call}" not in source


def test_line_layout_switch_changes_the_preview_and_the_saved_xml(window):
    assert "<print" not in window.result_xml
    window.layout_mode.setCurrentIndex(window.layout_mode.findData(Layout.ORIGINAL))
    assert '<print new-system="yes"' in window.result_xml
    window.layout_mode.setCurrentIndex(window.layout_mode.findData(Layout.COMPACT))
    assert "<print" not in window.result_xml


def test_failed_png_write_is_reported_not_called_saved(window, tmp_path, monkeypatch):
    out = tmp_path / "out"
    out.mkdir()
    window.set_output_folder(out)
    (out / "my screenshot_transposed_+2.png").mkdir()  # a directory: the file cannot be written
    monkeypatch.setattr(app_module, "ask", lambda *a, **k: True)
    shown = []
    monkeypatch.setattr(app_module, "show_message", lambda parent, icon, title, text: shown.append((title, text)))
    window.save()
    assert shown and shown[0][0] == "Saving failed"
    assert "my screenshot_transposed_+2.png" in shown[0][1]
    assert "Saved" not in window.statusBar().currentMessage()


def test_save_names_the_folder_in_the_question_and_in_the_status(window, tmp_path, monkeypatch):
    out = tmp_path / "out"
    out.mkdir()
    window.set_output_folder(out)
    asked = []
    monkeypatch.setattr(app_module, "ask", lambda parent, title, text, **k: asked.append(text) or True)
    window.save()  # nothing there yet: no question
    assert asked == []
    assert str(out) in window.statusBar().currentMessage()
    window.save()  # now the files exist
    assert str(out) in asked[0]


def test_overwrite_question_uses_clear_button_labels(qt_app):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMessageBox

    labels = []

    def click_overwrite():
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, QMessageBox) and widget.isVisible():
                labels.extend(b.text().replace("&", "") for b in widget.buttons())
                widget.button(QMessageBox.StandardButton.Yes).click()

    QTimer.singleShot(300, click_overwrite)
    assert app_module.ask(None, "Overwrite?", "x", yes="Overwrite", no="Cancel") is True
    assert labels == ["Overwrite", "Cancel"]


def test_source_and_target_instrument_give_the_shift(window, tmp_path):
    window.source_instrument.setCurrentIndex(window.source_instrument.findData(3))  # A clarinet
    assert window.semitones() == -1
    window.source_instrument.setCurrentIndex(window.source_instrument.findData(2))  # Bb: same as target
    assert window.semitones() == 0
    out = tmp_path / "out"
    out.mkdir()
    window.set_output_folder(out)
    window.save()
    assert [p.name for p in out.iterdir()] == ["my screenshot_transposed_+0.png"]


def test_title_and_composer_fields_end_up_in_the_result(window):
    assert "<work-title>" not in window.result_xml
    window.title_edit.setText("Banana Boat")
    window.composer_edit.setText("Trad.")
    QTest.qWait(50)
    assert "<work-title>Banana Boat</work-title>" in window.result_xml
    assert 'type="composer">Trad.</creator>' in window.result_xml
    window.title_edit.setText("")
    QTest.qWait(50)
    assert "<work-title>" not in window.result_xml


def test_range_marking_only_for_the_bb_trumpet(window):
    window.octave_buttons.buttons()[2].click()  # +1 octave: the trumpet range is exceeded
    assert 'color="' in window.result_xml
    window.target_instrument.setCurrentIndex(window.target_instrument.findData(7))  # F horn
    assert 'color="' not in window.result_xml
    assert window._octave() == 0


def test_steps_panel_lists_seven_steps_and_follows_progress(qt_app, tmp_path):
    win = MainWindow()
    assert win.steps_view.toPlainText().count("\n") + 1 == 7
    assert win.highlighted_steps() == (1,)
    source = tmp_path / "shot.png"
    source.write_bytes((FIXTURES / "scale_d_major.png").read_bytes())
    win.load_image(source)
    assert win.highlighted_steps() == (2, 3)
    win.apply_recognition(SCORE)
    assert win.highlighted_steps() == (4, 5, 6, 7)
    win.close()


def test_valve_numbers_option_only_for_the_bb_trumpet(window):
    assert window.valves_check.isEnabled() and not window.valves_check.isChecked()
    window.valves_check.setChecked(True)
    assert "<lyric" in window.result_xml
    window.target_instrument.setCurrentIndex(window.target_instrument.findData(7))  # F horn
    assert not window.valves_check.isEnabled()
    assert not window.valves_check.isChecked()
    assert "<lyric" not in window.result_xml
    window.target_instrument.setCurrentIndex(window.target_instrument.findData(2))
    assert window.valves_check.isEnabled() and not window.valves_check.isChecked()


def test_unchecking_the_valve_numbers_redraws_the_preview(window):
    window.valves_check.setChecked(True)
    assert "<lyric" in window.result_xml
    window.valves_check.setChecked(False)
    assert "<lyric" not in window.result_xml
