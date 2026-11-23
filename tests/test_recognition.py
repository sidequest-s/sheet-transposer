"""End-to-end tests with the real recognizer, run with network access blocked.

The fixtures are generated from known melodies (tools/make_fixtures.py), so the
recognized notes can be compared with the exact truth.
"""

import difflib
import socket
from pathlib import Path

import pytest

from sheet_transposer.musicxml_io import (
    NameStyle,
    extract_staff,
    list_staves,
    parse_musicxml,
    to_string,
    transpose_score,
)
from sheet_transposer.omr import recognize
from sheet_transposer.render import render_pdf, render_png
from sheet_transposer.transpose import Spelling

FIXTURES = Path(__file__).parent / "fixtures"
MELODIES = ["scale_d_major", "invented_g_major", "alle_meine_entchen"]


@pytest.fixture
def no_network(monkeypatch):
    """Any attempt to open a network connection from Python code is recorded and refused."""
    attempts = []

    def refuse(*args, **kwargs):
        attempts.append(args)
        raise OSError("network access is blocked in this test")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    yield attempts
    assert attempts == [], f"network access attempted: {attempts}"


def tokens(root):
    """(pitch or rest, note type, dotted) for every note of the first part."""
    out = []
    for note in root.find("part").iter("note"):
        if note.find("rest") is not None:
            pitch = "rest"
        else:
            p = note.find("pitch")
            pitch = f"{p.findtext('step')}{int(float(p.findtext('alter') or 0)):+d}{p.findtext('octave')}"
        out.append((pitch, note.findtext("type"), note.find("dot") is not None))
    return out


def test_recognition_matches_the_known_melodies(no_network):
    """At least 95 % of all notes correct overall, and no single image below 90 %.

    Per image a single miss weighs up to 6 % (17 notes), so the main threshold is
    measured over all fixtures together.
    """
    total = matched_total = 0
    report = []
    for name in MELODIES:
        truth = tokens(parse_musicxml((FIXTURES / f"{name}.musicxml").read_text(encoding="utf-8")))
        recognized_score = parse_musicxml(recognize(FIXTURES / f"{name}.png"))
        assert len(list_staves(recognized_score)) == 1
        recognized = tokens(extract_staff(recognized_score, "P1", 1))
        matcher = difflib.SequenceMatcher(a=truth, b=recognized, autojunk=False)
        matched = sum(block.size for block in matcher.get_matching_blocks())
        total += len(truth)
        matched_total += matched
        report.append((name, matched, len(truth)))
        assert matched / len(truth) >= 0.90, (name, list(zip(truth, recognized)))
    assert matched_total / total >= 0.95, report


def test_whole_pipeline_runs_offline(tmp_path, no_network):
    score = parse_musicxml(recognize(FIXTURES / "alle_meine_entchen.png"))
    line = extract_staff(score, "P1", 1)
    result = to_string(transpose_score(line, 2, 0, Spelling.FEWER, NameStyle.ENGLISH))
    assert render_png(result, tmp_path / "out.png").stat().st_size > 0
    assert render_pdf(result, tmp_path / "out.pdf").stat().st_size > 0
