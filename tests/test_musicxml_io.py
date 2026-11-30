"""Tests for safe MusicXML reading, staff listing, staff extraction and transposition."""

from pathlib import Path

import pytest

from sheet_transposer.musicxml_io import (
    Layout,
    MusicXmlError,
    NameStyle,
    extract_staff,
    list_staves,
    parse_musicxml,
    suggest_octave_for,
    to_string,
    transpose_score,
    written_pitches,
)
from sheet_transposer.transpose import Pitch, Spelling

FIXTURE = Path(__file__).parent / "fixtures" / "score_four_parts.musicxml"


@pytest.fixture
def score():
    return parse_musicxml(FIXTURE.read_text(encoding="utf-8"))


def notes_of(root):
    return root.findall("./part/measure/note")


def pitch_strings(root):
    out = []
    for note in notes_of(root):
        if note.find("rest") is not None:
            out.append("r")
            continue
        pitch = note.find("pitch")
        alter = int(pitch.findtext("alter") or 0)
        acc = {-2: "bb", -1: "b", 0: "", 1: "#", 2: "x"}[alter]
        out.append(f"{pitch.findtext('step')}{acc}{pitch.findtext('octave')}")
    return out


# --- C1: safe reading -------------------------------------------------------


def test_rejects_external_entity():
    evil = (
        '<?xml version="1.0"?>'
        '<!DOCTYPE score-partwise [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
        "<score-partwise>&x;</score-partwise>"
    )
    with pytest.raises(MusicXmlError):
        parse_musicxml(evil)


def test_rejects_entity_expansion_bomb():
    bomb = (
        '<?xml version="1.0"?>'
        '<!DOCTYPE lolz [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]>'
        "<score-partwise>&b;</score-partwise>"
    )
    with pytest.raises(MusicXmlError):
        parse_musicxml(bomb)


def test_rejects_non_musicxml():
    with pytest.raises(MusicXmlError):
        parse_musicxml("<html><body/></html>")
    with pytest.raises(MusicXmlError):
        parse_musicxml("not xml at all")


# --- C2: listing staves -----------------------------------------------------


def test_lists_every_staff_including_both_piano_staves(score):
    staves = list_staves(score)
    assert [(s.part_id, s.staff) for s in staves] == [
        ("P1", 1),
        ("P2", 1),
        ("P2", 2),
        ("P3", 1),
        ("P4", 1),
    ]
    assert [s.clef for s in staves] == ["G2", "G2", "F4", "F4", "C3"]
    assert [s.note_count for s in staves] == [6, 4, 1, 1, 2]


def test_marks_drum_staff(score):
    staves = list_staves(score)
    assert [s.suspected_drums for s in staves] == [False, False, False, False, True]


def test_staff_image_box_covers_only_the_first_system(score):
    # Measure 2 starts a new system lower on the page; the preview box must not
    # stretch across the staves in between.
    first = list_staves(score)[0]
    assert first.box == (100, 38, 260, 44)  # (left, top, right, bottom)


# --- C3: extract one staff, transpose, write ----------------------------------


def test_extract_vocal_line(score):
    line = extract_staff(score, "P1", 1)
    assert [p.get("id") for p in line.findall("part")] == ["P1"]
    assert pitch_strings(line) == ["r", "G#4", "B4", "B4", "A#4", "F#5", "C#5"]


def test_extract_piano_right_hand_keeps_top_note_of_chords(score):
    line = extract_staff(score, "P2", 1)
    assert pitch_strings(line) == ["B4", "E5"]
    assert line.find(".//backup") is None
    assert line.find(".//direction") is None
    assert line.find(".//staves") is None


def test_extract_piano_left_hand(score):
    assert pitch_strings(extract_staff(score, "P2", 2)) == ["B2", "r"]


def test_extracted_staff_has_its_own_clef_and_key(score):
    line = extract_staff(score, "P2", 2)
    clefs = line.findall(".//clef")
    assert len(clefs) == 1
    assert clefs[0].findtext("sign") == "F"
    assert line.findtext(".//key/fifths") == "5"


def test_transpose_vocal_line_for_bb_trumpet_flats(score):
    line = extract_staff(score, "P1", 1)
    out = transpose_score(line, semitones=2, octave_shift=0, key=Spelling.FEWER)
    assert out.findtext(".//key/fifths") == "-5"
    assert pitch_strings(out) == ["r", "Bb4", "Db5", "Db5", "C5", "Ab5", "Eb5"]


def test_transpose_vocal_line_for_bb_trumpet_sharps(score):
    line = extract_staff(score, "P1", 1)
    out = transpose_score(line, semitones=2, octave_shift=0, key=Spelling.SHARPS)
    assert out.findtext(".//key/fifths") == "7"
    assert pitch_strings(out) == ["r", "A#4", "C#5", "C#5", "B#4", "G#5", "D#5"]


def test_transposed_output_is_treble_clef_without_octave_mark(score):
    line = extract_staff(score, "P3", 1)  # bass clef source
    out = transpose_score(line, semitones=2, octave_shift=0, key=Spelling.FEWER)
    clef = out.find(".//clef")
    assert (clef.findtext("sign"), clef.findtext("line")) == ("G", "2")
    assert clef.find("clef-octave-change") is None


def test_octave_clef_in_source_is_respected():
    # A treble-8 clef sounds an octave lower than written; output is plain treble.
    text = FIXTURE.read_text(encoding="utf-8").replace(
        '<clef number="1"><sign>G</sign><line>2</line></clef><key><fifths>5</fifths>',
        '<clef number="1"><sign>G</sign><line>2</line><clef-octave-change>-1</clef-octave-change>'
        "</clef><key><fifths>5</fifths>",
        1,
    )
    line = extract_staff(parse_musicxml(text), "P1", 1)
    out = transpose_score(line, semitones=2, octave_shift=0, key=Spelling.FEWER)
    assert pitch_strings(out)[1] == "Bb3"


def test_octave_shift_and_ties_kept(score):
    line = extract_staff(score, "P1", 1)
    out = transpose_score(line, semitones=2, octave_shift=-1, key=Spelling.FEWER)
    assert pitch_strings(out)[1] == "Bb3"
    ties = [t.get("type") for t in out.iter("tied")]
    assert ties == ["start", "stop"]


def test_out_of_range_notes_are_red(score):
    line = extract_staff(score, "P1", 1)
    out = transpose_score(line, semitones=2, octave_shift=1, key=Spelling.FEWER)
    colors = [n.get("color") for n in notes_of(out) if n.find("rest") is None]
    # +1 octave: Bb5 Db6 Db6 C6 Ab6 Eb6 -> C6 is the highest playable note
    assert colors == ["#FF0000" if c else None for c in [False, True, True, False, True, True]]


def test_note_names_above_notes(score):
    line = extract_staff(score, "P1", 1)
    out = transpose_score(
        line, semitones=2, octave_shift=0, key=Spelling.SHARPS, names=NameStyle.GERMAN
    )
    names = [n.findtext("lyric/text") for n in notes_of(out)]
    assert names == [None, "Ais", "Cis", None, "C", "Gis", "Dis"]  # tied note not repeated
    lyric = notes_of(out)[1].find("lyric")
    assert lyric.get("placement") == "above"


def test_written_pitches_and_octave_suggestion(score):
    line = extract_staff(score, "P1", 1)
    assert written_pitches(line)[0] == Pitch("G", 1, 4)
    assert suggest_octave_for(line, semitones=2, spelling=Spelling.FEWER) == 0
    bass = extract_staff(score, "P3", 1)
    assert suggest_octave_for(bass, semitones=2, spelling=Spelling.FEWER) == 1


def test_round_trip_output_reads_back_with_standard_pitch_order(score):
    line = extract_staff(score, "P1", 1)
    out = transpose_score(line, semitones=2, octave_shift=0, key=Spelling.FEWER)
    text = to_string(out)
    again = parse_musicxml(text)
    assert pitch_strings(again) == pitch_strings(out)
    first_pitch = again.find(".//pitch")
    assert [c.tag for c in first_pitch] == ["step", "alter", "octave"]
    assert "imgpos" not in text  # no image coordinates in exported files


# --- line layout (original line breaks or compact) ---------------------------


def system_breaks(root):
    return [m.get("number") for m in root.findall("./part/measure") if m.find("print") is not None]


def test_extracted_line_keeps_the_original_system_breaks(score):
    line = extract_staff(score, "P1", 1)
    assert system_breaks(line) == ["2"]
    assert line.find("./part/measure[2]/print").get("new-system") == "yes"
    assert list(line.find("./part/measure[2]"))[0].tag == "print"  # schema: print comes first


def test_original_layout_keeps_the_breaks(score):
    line = extract_staff(score, "P1", 1)
    result = transpose_score(line, 2, 0, layout=Layout.ORIGINAL)
    assert system_breaks(result) == ["2"]


def test_compact_layout_is_the_default_and_drops_the_breaks(score):
    line = extract_staff(score, "P1", 1)
    assert system_breaks(transpose_score(line, 2, 0)) == []
    assert system_breaks(transpose_score(line, 2, 0, layout=Layout.COMPACT)) == []


def test_layout_values_are_the_cli_words():
    assert [layout.value for layout in Layout] == ["compact", "original"]


# --- repeat signs and endings as homr writes them ----------------------------

TWO_BARS = """<score-partwise version="4.0"><part-list><score-part id="P1"><part-name/></score-part></part-list>
<part id="P1">
<measure number="1"><attributes><divisions>1</divisions><key><fifths>0</fifths></key>
<time><beats>4</beats><beat-type>4</beat-type></time><clef><sign>G</sign><line>2</line></clef></attributes>
{first}<note><pitch><step>C</step><octave>5</octave></pitch><duration>4</duration><type>whole</type><voice>1</voice><staff>1</staff></note>{first_end}</measure>
<measure number="2">{second}<note><pitch><step>D</step><octave>5</octave></pitch><duration>4</duration><type>whole</type><voice>1</voice><staff>1</staff></note>{second_end}</measure>
</part></score-partwise>"""


def two_bars(first="", first_end="", second="", second_end=""):
    return parse_musicxml(TWO_BARS.format(first=first, first_end=first_end, second=second, second_end=second_end))


def barlines(line):
    return [
        (m.get("number"), b.get("location"), [c.tag + ":" + (c.get("direction") or c.get("type") or "") for c in b])
        for m in line.findall("./part/measure")
        for b in m.findall("barline")
    ]


def test_forward_repeat_written_on_the_right_is_moved_to_the_left():
    # homr puts the start-of-repeat sign on the right barline of the bar after it
    root = two_bars(second='<barline location="right"><repeat direction="forward"/></barline>')
    line = extract_staff(root, "P1", 1)
    assert barlines(line) == [("2", "left", ["repeat:forward"])]


def test_backward_repeat_stays_on_the_right_and_a_left_one_moves_right():
    root = two_bars(second_end='<barline location="right"><repeat direction="backward"/></barline>')
    assert barlines(extract_staff(root, "P1", 1)) == [("2", "right", ["repeat:backward"])]
    root = two_bars(first='<barline location="left"><repeat direction="backward"/></barline>')
    assert barlines(extract_staff(root, "P1", 1)) == [("1", "right", ["repeat:backward"])]


def test_ending_that_is_never_closed_is_dropped():
    root = two_bars(first='<barline location="left"><ending type="start" number="1"/></barline>')
    assert barlines(extract_staff(root, "P1", 1)) == []


def test_closed_ending_is_kept():
    root = two_bars(
        first='<barline location="left"><ending type="start" number="1"/></barline>',
        second_end='<barline location="right"><ending type="stop" number="1"/></barline>',
    )
    kinds = [b[2][0] for b in barlines(extract_staff(root, "P1", 1))]
    assert kinds == ["ending:start", "ending:stop"]


# --- title and composer ------------------------------------------------------


def credit_texts(root):
    return {
        c.findtext("credit-type"): c.findtext("credit-words")
        for c in root.findall("credit")
    }


def test_title_and_composer_become_work_title_creator_and_credits(score):
    line = extract_staff(score, "P1", 1)
    out = transpose_score(line, 2, 0, title="Banana Boat", composer="Trad.")
    assert out.findtext("work/work-title") == "Banana Boat"
    assert out.find("identification/creator").get("type") == "composer"
    assert out.findtext("identification/creator") == "Trad."
    assert credit_texts(out) == {"title": "Banana Boat", "composer": "Trad."}
    assert [c.tag for c in out][:5] == ["work", "identification", "credit", "credit", "part-list"]


def test_no_title_and_no_composer_adds_nothing(score):
    out = transpose_score(extract_staff(score, "P1", 1), 2, 0, title="  ", composer="")
    assert out.find("work") is None and out.find("identification") is None
    assert out.findall("credit") == []


def test_only_one_of_the_two_is_fine(score):
    out = transpose_score(extract_staff(score, "P1", 1), 2, 0, composer="J. Doe")
    assert credit_texts(out) == {"composer": "J. Doe"}
    assert out.find("work") is None


def test_title_text_is_trimmed_limited_and_escaped(score):
    line = extract_staff(score, "P1", 1)
    out = transpose_score(line, 2, 0, title="  <Tom & Jerry>  ")
    assert out.findtext("work/work-title") == "<Tom & Jerry>"
    assert "&lt;Tom &amp; Jerry&gt;" in to_string(out)
    long_title = transpose_score(line, 2, 0, title="x" * 500).findtext("work/work-title")
    assert len(long_title) == 150
    assert "\n" not in transpose_score(line, 2, 0, title="a\nb").findtext("work/work-title")


def test_out_of_range_marking_can_be_switched_off(score):
    bass = extract_staff(score, "P1", 1)
    marked = transpose_score(bass, 2, 1)  # up an octave: top notes leave the trumpet range
    plain = transpose_score(bass, 2, 1, mark_range=False)
    assert any(n.get("color") for n in marked.iter("note"))
    assert not any(n.get("color") for n in plain.iter("note"))


# --- valve numbers above the notes -------------------------------------------


def lyric_texts(root):
    """Per pitched note: {lyric number: text}."""
    return [
        {ly.get("number"): ly.findtext("text") for ly in note.findall("lyric")}
        for note in root.iter("note")
        if note.find("pitch") is not None
    ]


def test_fingerings_are_written_above_the_notes(score):
    line = extract_staff(score, "P1", 1)
    out = transpose_score(line, 2, 0, fingerings=True)
    texts = lyric_texts(out)
    assert texts and all(set(t) <= {"1"} for t in texts)
    from sheet_transposer.transpose import trumpet_fingering

    for note in (n for n in out.iter("note") if n.find("pitch") is not None):
        if any(x.get("type") == "stop" for x in list(note.iter("tie")) + list(note.iter("tied"))):
            continue  # tied continuations carry no text
        shown = {ly.get("number"): ly.findtext("text") for ly in note.findall("lyric")}
        pitch = Pitch(
            note.findtext("pitch/step"),
            int(note.findtext("pitch/alter") or 0),
            int(note.findtext("pitch/octave")),
        )
        assert shown.get("1") == trumpet_fingering(pitch)


def test_no_fingerings_by_default(score):
    out = transpose_score(extract_staff(score, "P1", 1), 2, 0)
    assert all(not t for t in lyric_texts(out))


def test_fingerings_above_names_when_both_are_on(score):
    out = transpose_score(extract_staff(score, "P1", 1), 2, 0, names=NameStyle.ENGLISH, fingerings=True)
    first = next(t for t in lyric_texts(out) if t)
    assert set(first) == {"1", "2"}  # 1 = top line = valves, 2 = below it = the note name
    assert first["2"] in {"A", "A#", "Bb", "B", "C", "C#", "D", "D#", "Eb", "E", "F", "F#", "G", "G#"}
    assert first["1"] in {"0", "1", "2", "12", "13", "23", "123"}


def test_tied_continuations_and_rests_get_no_fingering(score):
    line = extract_staff(score, "P1", 1)
    out = transpose_score(line, 2, 0, fingerings=True)
    for note in out.iter("note"):
        tied_stop = any(x.get("type") == "stop" for x in list(note.iter("tie")) + list(note.iter("tied")))
        if note.find("rest") is not None or tied_stop:
            assert note.find("lyric") is None


def test_out_of_range_notes_get_no_fingering(score):
    line = extract_staff(score, "P1", 1)
    out = transpose_score(line, 2, 1, fingerings=True)  # an octave up: the top notes leave the range
    assert any(n.get("color") for n in out.iter("note"))
    for note in out.iter("note"):
        if note.get("color"):
            assert note.find("lyric") is None
