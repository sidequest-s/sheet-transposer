"""Tests for notation rules applied to the transposed score: accidentals, limited key
signatures, beams, bar numbers and MusicXML element order."""

import pytest

from sheet_transposer.musicxml_io import KeyMode, parse_musicxml, to_string, transpose_score
from sheet_transposer.transpose import Pitch, limit_key, simplest_spelling


def score(fifths: int, measures: list[str], beats=4, beat_type=4, divisions=4) -> str:
    body = []
    for number, notes in enumerate(measures, start=1):
        attributes = ""
        if number == 1:
            attributes = (
                f"<attributes><divisions>{divisions}</divisions><key><fifths>{fifths}</fifths></key>"
                f"<time><beats>{beats}</beats><beat-type>{beat_type}</beat-type></time>"
                "<clef><sign>G</sign><line>2</line></clef></attributes>"
            )
        body.append(f'<measure number="{number}">{attributes}{notes}</measure>')
    return (
        '<score-partwise version="4.0"><part-list><score-part id="P1"><part-name/></score-part>'
        f'</part-list><part id="P1">{"".join(body)}</part></score-partwise>'
    )


def n(step, octave, alter=0, duration=4, type_="quarter", extra="", rest=False):
    pitch = "<rest/>" if rest else (
        f"<pitch><step>{step}</step>{f'<alter>{alter}</alter>' if alter else ''}<octave>{octave}</octave></pitch>"
    )
    return f"<note>{pitch}<duration>{duration}</duration><voice>1</voice><type>{type_}</type>{extra}</note>"


def run(xml, semitones=0, key=KeyMode.FEWER, first_measure=1):
    return transpose_score(parse_musicxml(xml), semitones, 0, key, first_measure=first_measure)


def accidentals(root):
    return [note.findtext("accidental") for note in root.iter("note") if note.find("rest") is None]


# --- accidentals in front of notes --------------------------------------------


def test_accidentals_follow_measure_rules():
    xml = score(0, [n("F", 4, 1) + n("F", 4, 1) + n("F", 4) + n("F", 4, 1), n("F", 4, 1)])
    assert accidentals(run(xml)) == ["sharp", None, "natural", "sharp", "sharp"]


def test_no_accidental_for_notes_in_the_key_signature():
    xml = score(2, [n("F", 4, 1) + n("C", 5, 1) + n("C", 5) + n("D", 5)])
    assert accidentals(run(xml)) == [None, None, "natural", None]


def test_accidental_is_per_octave():
    xml = score(0, [n("F", 4, 1) + n("F", 5, 1) + n("F", 4, 1) + n("F", 5)])
    assert accidentals(run(xml)) == ["sharp", "sharp", None, "natural"]


def test_tied_note_over_the_barline_has_no_accidental():
    tie_start = '<notations><tied type="start"/></notations>'
    tie_stop = '<notations><tied type="stop"/></notations>'
    xml = score(0, [n("C", 5) * 3 + n("F", 4, 1, extra=tie_start), n("F", 4, 1, extra=tie_stop) + n("F", 4, 1) + n("E", 4) * 2])
    assert accidentals(run(xml)) == [None, None, None, "sharp", None, "sharp", None, None]


def test_double_accidentals():
    xml = score(0, [n("F", 4, 2) + n("B", 4, -2) + n("E", 4) * 2])
    assert accidentals(run(xml))[:2] == ["double-sharp", "flat-flat"]


def test_transposed_chromatic_note_keeps_its_accidental():
    # G major melody with a chromatic C#; +2 -> A major, C# becomes D#
    xml = score(1, [n("G", 4) + n("C", 5, 1) + n("D", 5) + n("B", 4)])
    out = run(xml, semitones=2)
    assert out.findtext(".//key/fifths") == "3"
    assert accidentals(out) == [None, "sharp", None, None]


# --- limited key signatures ----------------------------------------------------


@pytest.mark.parametrize(
    "fifths, maximum, expected",
    [(7, 2, 2), (-5, 2, -2), (1, 2, 1), (-1, 1, -1), (4, 1, 1), (3, 0, 0), (-6, 0, 0), (0, 2, 0)],
)
def test_limit_key(fifths, maximum, expected):
    assert limit_key(fifths, maximum) == expected


@pytest.mark.parametrize(
    "pitch, sharps, expected",
    [
        (Pitch("E", 1, 4), True, Pitch("F", 0, 4)),
        (Pitch("B", 1, 4), True, Pitch("C", 0, 5)),
        (Pitch("C", -1, 5), False, Pitch("B", 0, 4)),
        (Pitch("A", 1, 4), False, Pitch("B", -1, 4)),
        (Pitch("B", -1, 4), True, Pitch("A", 1, 4)),
        (Pitch("F", 2, 4), True, Pitch("G", 0, 4)),
        (Pitch("D", 0, 4), True, Pitch("D", 0, 4)),
    ],
)
def test_simplest_spelling(pitch, sharps, expected):
    result = simplest_spelling(pitch, prefer_sharps=sharps)
    assert result == expected and result.midi == pitch.midi


def test_at_most_two_accidentals_in_key_signature():
    # B major +2 -> C#/Db major; "at most 2" from the sharp side gives D major (2 sharps)
    xml = score(5, [n("G", 4, 1) + n("B", 4) + n("A", 4, 1) + n("E", 4, 1)])
    out = run(xml, semitones=2, key=KeyMode.MAX2)
    assert out.findtext(".//key/fifths") in ("2", "-2")
    pitches = [(p.findtext("step"), int(p.findtext("alter") or 0)) for p in out.iter("pitch")]
    assert all(step + str(alter) not in ("E1", "B1", "C-1", "F-1") for step, alter in pitches)
    assert len([a for a in accidentals(out) if a]) >= 1


def test_no_key_signature_writes_every_accidental():
    xml = score(2, [n("F", 4, 1) + n("C", 5, 1) + n("G", 4) + n("F", 4, 1)])
    out = run(xml, semitones=0, key=KeyMode.NONE)
    assert out.findtext(".//key/fifths") == "0"
    assert accidentals(out) == ["sharp", "sharp", None, None]


def test_limited_mode_uses_the_side_with_fewer_accidentals():
    # C#/Db major: Db with a 1-flat signature needs fewer accidentals than C# with 1 sharp
    xml = score(5, [n("G", 4, 1) + n("B", 4) + n("A", 4, 1) + n("C", 5, 1)])
    out = run(xml, semitones=2, key=KeyMode.MAX1)
    assert out.findtext(".//key/fifths") == "-1"
    steps = [(p.findtext("step"), p.findtext("alter")) for p in out.iter("pitch")]
    assert steps[0] == ("B", "-1")  # G#+2 = Bb on the flat side


# --- beams -----------------------------------------------------------------------


def beams(root):
    return [note.findtext("beam") for note in root.iter("note")]


def test_eighths_are_beamed_per_beat():
    eighth = dict(duration=2, type_="eighth")
    xml = score(0, [n("C", 5, **eighth) * 4 + n("D", 5) + n("E", 5, **eighth) + n("F", 5, **eighth)])
    assert beams(run(xml)) == ["begin", "end", "begin", "end", None, "begin", "end"]


def test_rests_and_quarters_break_beams():
    eighth = dict(duration=2, type_="eighth")
    xml = score(0, [n("C", 5, **eighth) + n("", 0, rest=True, **eighth) + n("D", 5) * 3])
    assert beams(run(xml)) == [None, None, None, None, None]


def test_dotted_eighth_and_sixteenth_share_a_beam():
    xml = score(0, [n("C", 5, duration=3, type_="eighth", extra="<dot/>") + n("D", 5, duration=1, type_="16th") + n("E", 5) * 3])
    assert beams(run(xml))[:2] == ["begin", "end"]


def test_triplet_eighths_are_beamed_together():
    triplet = dict(duration=2, type_="eighth", extra="<time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>")
    xml = score(0, [n("C", 5, **triplet) * 3 + n("D", 5, duration=6) * 3], divisions=6)
    assert beams(run(xml))[:3] == ["begin", "continue", "end"]


def test_compound_time_beams_three_eighths():
    eighth = dict(duration=2, type_="eighth")
    xml = score(0, [n("C", 5, **eighth) * 6], beats=6, beat_type=8)
    assert beams(run(xml)) == ["begin", "continue", "end"] * 2


# --- bar numbers and element order -------------------------------------------------


def test_first_bar_number():
    xml = score(0, [n("C", 5) * 4, n("D", 5) * 4, n("E", 5) * 4])
    out = run(xml, first_measure=5)
    assert [m.get("number") for m in out.iter("measure")] == ["5", "6", "7"]


def test_note_children_are_in_musicxml_schema_order():
    # homr writes <voice> after <type>; the schema wants voice before type
    xml = score(0, ['<note><pitch><step>F</step><alter>1</alter><octave>4</octave></pitch><duration>2</duration>'
                    "<type>eighth</type><voice>1</voice><staff>1</staff><notations/></note>"
                    + n("G", 4, duration=2, type_="eighth") + n("A", 4) * 3])
    out = run(xml)
    first = next(out.iter("note"))
    tags = [child.tag for child in first]
    assert tags == ["pitch", "duration", "voice", "type", "accidental", "staff", "beam", "notations"]
    assert "<accidental>sharp</accidental>" in to_string(out)
