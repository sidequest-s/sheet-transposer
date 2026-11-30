"""Tests for the command line interface (also used for the smoke test of built apps)."""

from pathlib import Path

import pytest

from sheet_transposer import cli
from sheet_transposer.models import ModelError
from sheet_transposer.musicxml_io import parse_musicxml
from sheet_transposer.transpose import TRANSPOSITION_LABELS

FIXTURES = Path(__file__).parent / "fixtures"
SCALE = FIXTURES / "scale_d_major.png"


def test_labels_cover_the_default_and_are_in_range():
    assert TRANSPOSITION_LABELS[2].startswith("Bb trumpet")
    assert all(-11 <= k <= 11 for k in TRANSPOSITION_LABELS)


def test_transposes_to_png_pdf_and_musicxml(tmp_path, capsys):
    out = tmp_path / "result.png"
    code = cli.main([str(SCALE), str(out), "--pdf", "--musicxml", "--names", "de"])
    assert code == 0
    assert out.read_bytes().startswith(b"\x89PNG")
    assert (tmp_path / "result.pdf").read_bytes().startswith(b"%PDF")
    score = parse_musicxml((tmp_path / "result.musicxml").read_text(encoding="utf-8"))
    assert score.findtext(".//key/fifths") == "4"  # D major +2 -> E major
    assert score.find(".//lyric/text").text == "E"
    assert "saved" in capsys.readouterr().out


def test_default_is_plus_two_and_suggested_octave(tmp_path, capsys):
    out = tmp_path / "result.png"
    assert cli.main([str(SCALE), str(out), "--musicxml"]) == 0
    text = capsys.readouterr().out
    assert "+2 semitones" in text and "octave" in text


def test_list_staves(capsys):
    assert cli.main([str(SCALE), "--list-staves"]) == 0
    assert "1:" in capsys.readouterr().out


def test_refuses_to_overwrite_without_force(tmp_path, capsys):
    out = tmp_path / "result.png"
    out.write_bytes(b"existing")
    assert cli.main([str(SCALE), str(out)]) == 1
    assert out.read_bytes() == b"existing"
    assert cli.main([str(SCALE), str(out), "--force"]) == 0


def test_unsupported_input_gives_hint(tmp_path, capsys):
    bad = tmp_path / "scan.bmp"
    bad.write_bytes(b"BM" + b"\0" * 64)
    assert cli.main([str(bad), str(tmp_path / "out.png")]) == 2
    assert "PNG" in capsys.readouterr().err


def test_invalid_staff_number(tmp_path, capsys):
    assert cli.main([str(SCALE), str(tmp_path / "out.png"), "--staff", "7"]) == 1
    assert "staff" in capsys.readouterr().err


def test_model_problem_stops_before_anything_else(tmp_path, monkeypatch, capsys):
    def broken(*args, **kwargs):
        raise ModelError("Recognition models failed verification: x.onnx: missing")

    monkeypatch.setattr(cli, "verify_models", broken)
    assert cli.main([str(SCALE), str(tmp_path / "out.png")]) == 4
    assert "models" in capsys.readouterr().err
    assert not (tmp_path / "out.png").exists()


@pytest.mark.parametrize("option", ["--source", "--target"])
@pytest.mark.parametrize("value", ["12", "-12", "x"])
def test_instrument_offsets_out_of_range_rejected(option, value):
    with pytest.raises(SystemExit):
        cli.main([str(SCALE), "out.png", option, value])


def test_key_mode_and_first_bar(tmp_path):
    out = tmp_path / "result.png"
    assert cli.main([str(SCALE), str(out), "--musicxml", "--key", "none", "--first-bar", "9"]) == 0
    score = parse_musicxml((tmp_path / "result.musicxml").read_text(encoding="utf-8"))
    assert score.findtext(".//key/fifths") == "0"
    assert score.find(".//measure").get("number") == "9"
    assert score.find(".//accidental") is not None


def test_layout_original_keeps_the_system_breaks(tmp_path):
    out = tmp_path / "result.png"
    assert cli.main([str(SCALE), str(out), "--musicxml", "--layout", "original", "--force"]) == 0
    score = parse_musicxml((tmp_path / "result.musicxml").read_text(encoding="utf-8"))
    assert score.find(".//print") is None or score.find(".//print").get("new-system") == "yes"
    assert cli.main([str(SCALE), str(out), "--musicxml", "--layout", "compact", "--force"]) == 0
    score = parse_musicxml((tmp_path / "result.musicxml").read_text(encoding="utf-8"))
    assert score.find(".//print") is None


def test_unknown_layout_is_rejected(tmp_path):
    with pytest.raises(SystemExit):
        cli.main([str(SCALE), str(tmp_path / "x.png"), "--layout", "wide"])


def test_source_and_target_instrument_set_the_shift(tmp_path, capsys):
    out = tmp_path / "result.png"
    assert cli.main([str(SCALE), str(out), "--source", "3", "--target", "2"]) == 0  # A clarinet -> Bb
    assert "-1 semitones" in capsys.readouterr().out
    assert cli.main([str(SCALE), str(out), "--source", "2", "--target", "2", "--force"]) == 0
    assert "+0 semitones" in capsys.readouterr().out


def test_title_and_composer_options(tmp_path):
    out = tmp_path / "result.png"
    args = [str(SCALE), str(out), "--musicxml", "--title", "My Song", "--composer", "A. Person"]
    assert cli.main(args) == 0
    score = parse_musicxml((tmp_path / "result.musicxml").read_text(encoding="utf-8"))
    assert score.findtext("work/work-title") == "My Song"
    assert score.findtext("identification/creator") == "A. Person"


def test_range_marking_and_auto_octave_only_for_the_bb_trumpet(tmp_path, capsys):
    out = tmp_path / "result.png"
    assert cli.main([str(SCALE), str(out), "--musicxml", "--target", "7"]) == 0  # F horn
    assert "octave +0" in capsys.readouterr().out
    score = parse_musicxml((tmp_path / "result.musicxml").read_text(encoding="utf-8"))
    assert not any(n.get("color") for n in score.iter("note"))


def test_valves_option_writes_the_fingerings(tmp_path):
    out = tmp_path / "result.png"
    assert cli.main([str(SCALE), str(out), "--musicxml", "--valves"]) == 0
    score = parse_musicxml((tmp_path / "result.musicxml").read_text(encoding="utf-8"))
    texts = {t.text for t in score.iter("text") if t.text}
    assert texts and texts <= {"0", "1", "2", "12", "13", "23", "123"}


def test_valves_option_is_refused_for_other_instruments(tmp_path, capsys):
    assert cli.main([str(SCALE), str(tmp_path / "x.png"), "--valves", "--target", "7"]) == 1
    assert "trumpet" in capsys.readouterr().err
    assert not (tmp_path / "x.png").exists()
