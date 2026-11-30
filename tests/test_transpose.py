"""Tests for the transposition core (pure music logic, no MusicXML)."""

import itertools

import pytest

from sheet_transposer.transpose import (
    COMFORT_HIGH,
    COMFORT_LOW,
    DEFAULT_SEMITONES,
    DEFAULT_SOURCE_OFFSET,
    DEFAULT_TARGET_OFFSET,
    RANGE_HIGH,
    RANGE_LOW,
    Pitch,
    TRUMPET_OFFSET,
    Spelling,
    trumpet_fingering,
    is_out_of_range,
    note_name,
    semitones_between,
    suggest_octave,
    transpose_key,
    transpose_pitch,
)


def p(text: str) -> Pitch:
    """Parse 'G#4', 'Bb3', 'C5', 'Fx4' (double sharp), 'Ebb4' (double flat)."""
    step, rest = text[0], text[1:]
    alter = 0
    while rest and rest[0] in "#bx":
        alter += {"#": 1, "b": -1, "x": 2}[rest[0]]
        rest = rest[1:]
    return Pitch(step, alter, int(rest))


# --- Pitch basics -----------------------------------------------------------


def test_midi_numbers():
    assert p("C4").midi == 60
    assert p("A4").midi == 69
    assert p("B#3").midi == 60
    assert p("Cb4").midi == 59
    assert p("F#3").midi == 54


# --- B1: keys ---------------------------------------------------------------


@pytest.mark.parametrize(
    "fifths, semitones, expected",
    [
        (0, 2, 2),  # C -> D
        (-1, 2, 1),  # F -> G
        (0, 0, 0),
        (2, -2, 0),  # D -> C
        (5, 2, -5),  # B major +2 -> Db (5 flats) rather than C# (7 sharps)
        (0, 6, 6),  # C +6 -> tie F#/Gb: sharps win
        (0, 1, -5),  # C +1 -> Db rather than C#
        (4, 6, -2),  # E +6 -> Bb rather than A#
    ],
)
def test_transpose_key_fewer_accidentals(fifths, semitones, expected):
    assert transpose_key(fifths, semitones, Spelling.FEWER) == expected


@pytest.mark.parametrize(
    "fifths, semitones, spelling, expected",
    [
        (5, 2, Spelling.SHARPS, 7),  # B +2 -> C#
        (5, 2, Spelling.FLATS, -5),  # B +2 -> Db
        (0, 6, Spelling.FLATS, -6),  # C +6 -> Gb
        (0, 6, Spelling.SHARPS, 6),  # C +6 -> F#
        (-1, 0, Spelling.SHARPS, -1),  # F has no sharp equivalent within 7 sharps
        (0, 2, Spelling.FLATS, 2),  # D has no flat equivalent within 7 flats
    ],
)
def test_transpose_key_with_preference(fifths, semitones, spelling, expected):
    assert transpose_key(fifths, semitones, spelling) == expected


def test_transpose_key_result_always_valid():
    for fifths, semitones, spelling in itertools.product(range(-7, 8), range(-11, 12), Spelling):
        result = transpose_key(fifths, semitones, spelling)
        assert -7 <= result <= 7
        # The new key's tonic is exactly `semitones` away (mod 12).
        assert (7 * (result - fifths)) % 12 == semitones % 12


# --- B2: notes --------------------------------------------------------------


def test_vocal_line_from_sample_one_flat_spelling():
    # B major, +2 semitones, fewer accidentals -> Db major
    to_key = transpose_key(5, 2, Spelling.FEWER)
    assert to_key == -5
    assert transpose_pitch(p("G#4"), 2, 5, to_key) == p("Bb4")
    assert transpose_pitch(p("B4"), 2, 5, to_key) == p("Db5")
    assert transpose_pitch(p("A#4"), 2, 5, to_key) == p("C5")


def test_vocal_line_from_sample_one_sharp_spelling():
    # Same, but sharps preferred -> C# major (what the trumpet player wrote by hand)
    to_key = transpose_key(5, 2, Spelling.SHARPS)
    assert to_key == 7
    assert transpose_pitch(p("G#4"), 2, 5, to_key) == p("A#4")
    assert transpose_pitch(p("B4"), 2, 5, to_key) == p("C#5")
    assert transpose_pitch(p("A#4"), 2, 5, to_key) == p("B#4")


def test_c_major_to_d_major():
    assert transpose_pitch(p("C4"), 2, 0, 2) == p("D4")
    assert transpose_pitch(p("F4"), 2, 0, 2) == p("G4")
    assert transpose_pitch(p("B4"), 2, 0, 2) == p("C#5")  # crosses the octave
    assert transpose_pitch(p("Bb4"), 2, 0, 2) == p("C5")  # accidental in source


def test_downward_transposition():
    assert transpose_pitch(p("D4"), -2, 2, 0) == p("C4")
    assert transpose_pitch(p("C4"), -1, 0, -7) == p("Cb4")  # C major -> Cb major
    assert transpose_pitch(p("C4"), -1, 0, 5) == p("B3")  # C major -> B major


def test_pitch_always_moves_by_exactly_the_requested_semitones():
    notes = [p(n) for n in ["C4", "C#4", "Eb4", "E4", "F#4", "G4", "Ab4", "B4", "Bb3", "E#4"]]
    for fifths, semitones, spelling in itertools.product(range(-7, 8), range(-11, 12), Spelling):
        to_key = transpose_key(fifths, semitones, spelling)
        for note in notes:
            result = transpose_pitch(note, semitones, fifths, to_key)
            assert result.midi - note.midi == semitones
            assert -2 <= result.alter <= 2


def test_odd_source_accidental_falls_back_instead_of_triple_sharp():
    # E# in Cb major, +1 semitone -> C major: key-true spelling would be "E###".
    result = transpose_pitch(p("E#4"), 1, -7, transpose_key(-7, 1, Spelling.FEWER))
    assert result.midi == p("F#4").midi
    assert abs(result.alter) <= 2


def test_octave_shift():
    assert p("G#4").shifted_octaves(-1) == p("G#3")
    assert p("G#4").shifted_octaves(0) == p("G#4")
    assert p("G#4").shifted_octaves(1) == p("G#5")


# --- B4: range and octave suggestion ----------------------------------------


def test_range_constants():
    assert RANGE_LOW == p("F#3").midi
    assert RANGE_HIGH == p("C6").midi
    assert COMFORT_LOW == p("C4").midi
    assert COMFORT_HIGH == p("G5").midi


@pytest.mark.parametrize(
    "note, out",
    [("F3", True), ("F#3", False), ("Gb3", False), ("C6", False), ("C#6", True), ("C4", False)],
)
def test_out_of_range_boundaries(note, out):
    assert is_out_of_range(p(note)) is out


def test_suggest_octave_prefers_comfortable_range():
    # Vocal line read in treble clef (one octave too high), already +2:
    line = [p(n) for n in ["A#4", "C#5", "C#5", "C#5", "C5", "A#4"]]
    assert suggest_octave(line) == 0  # all within C4..G5 already
    high = [p(n) for n in ["A5", "B5", "C6", "D6"]]
    assert suggest_octave(high) == -1
    low = [p(n) for n in ["A2", "B2", "C3", "D3"]]
    assert suggest_octave(low) == 1


def test_suggest_octave_tie_prefers_no_shift():
    assert suggest_octave([]) == 0
    assert suggest_octave([p("C4"), p("G5")]) == 0


# --- B5: note names ---------------------------------------------------------


@pytest.mark.parametrize(
    "note, english, german",
    [
        ("C4", "C", "C"),
        ("A#4", "A#", "Ais"),
        ("Bb4", "Bb", "B"),
        ("B4", "B", "H"),
        ("Eb4", "Eb", "Es"),
        ("Ab4", "Ab", "As"),
        ("F#4", "F#", "Fis"),
        ("Db5", "Db", "Des"),
        ("B#4", "C", "C"),  # simplest name: B# -> C
        ("E#4", "F", "F"),
        ("Cb4", "B", "H"),
        ("Fb4", "E", "E"),
        ("Fx4", "G", "G"),  # double sharp -> simplest
        ("Ebb4", "D", "D"),
    ],
)
def test_note_names(note, english, german):
    assert note_name(p(note), german=False) == english
    assert note_name(p(note), german=True) == german


# --- source and target instrument -------------------------------------------


def test_semitones_between_source_and_target_instrument():
    assert semitones_between(0, 2) == 2  # concert pitch / C instruments -> Bb trumpet
    assert semitones_between(2, 2) == 0  # same instrument: nothing to do
    assert semitones_between(3, 2) == -1  # A clarinet sheet -> Bb trumpet
    assert semitones_between(7, 2) == -5  # F horn sheet -> Bb trumpet
    assert semitones_between(-3, 9) == 12  # Eb clarinet sheet -> Eb alto sax: an octave


def test_defaults_are_concert_pitch_to_bb_trumpet():
    assert (DEFAULT_SOURCE_OFFSET, DEFAULT_TARGET_OFFSET) == (0, 2)
    assert TRUMPET_OFFSET == DEFAULT_TARGET_OFFSET == 2
    assert DEFAULT_SEMITONES == 2


def test_pitch_moves_exactly_even_when_two_instruments_are_far_apart():
    notes = [p(n) for n in ["C4", "C#4", "Eb4", "F#4", "Bb3"]]
    for fifths, semitones, spelling in itertools.product(range(-7, 8), range(-22, 23), Spelling):
        to_key = transpose_key(fifths, semitones, spelling)
        for note in notes:
            result = transpose_pitch(note, semitones, fifths, to_key)
            assert result.midi - note.midi == semitones
            assert -2 <= result.alter <= 2


# --- valve fingerings of the Bb trumpet ----------------------------------------

STANDARD_FINGERINGS = {  # written pitch -> valves (0 = open)
    "F#3": "123", "G3": "13", "G#3": "23", "A3": "12", "Bb3": "1", "B3": "2",
    "C4": "0", "C#4": "123", "D4": "13", "Eb4": "23", "E4": "12", "F4": "1", "F#4": "2",
    "G4": "0", "G#4": "23", "A4": "12", "Bb4": "1", "B4": "2",
    "C5": "0", "C#5": "12", "D5": "1", "Eb5": "2", "E5": "0", "F5": "1", "F#5": "2",
    "G5": "0", "G#5": "23", "A5": "12", "Bb5": "1", "B5": "2", "C6": "0",
}  # fmt: skip


@pytest.mark.parametrize("name, valves", STANDARD_FINGERINGS.items())
def test_standard_trumpet_fingerings(name, valves):
    assert trumpet_fingering(p(name)) == valves


def test_enharmonic_spellings_get_the_same_fingering():
    assert trumpet_fingering(p("Gb4")) == trumpet_fingering(p("F#4")) == "2"
    assert trumpet_fingering(p("Db4")) == trumpet_fingering(p("C#4")) == "123"
    assert trumpet_fingering(p("Cb5")) == trumpet_fingering(p("B4")) == "2"


@pytest.mark.parametrize("name", ["E3", "F3", "C#6", "D6", "C2"])
def test_no_fingering_outside_the_trumpet_range(name):
    assert trumpet_fingering(p(name)) is None


def test_every_fingering_follows_the_valve_rule():
    """Valve 1 lowers by 2 semitones, valve 2 by 1, valve 3 by 3; combinations add up. A note
    lies that many semitones below the next open note (C4 G4 C5 E5 G5 C6) at or above it."""
    lowering = {"1": 2, "2": 1, "3": 3}
    open_notes = [60, 67, 72, 76, 79, 84]
    for midi in range(RANGE_LOW, RANGE_HIGH + 1):
        step, alter = STEPS_FOR_MIDI[midi % 12]
        valves = trumpet_fingering(Pitch(step, alter, midi // 12 - 1))
        assert valves is not None
        expected = min(note for note in open_notes if note >= midi) - midi
        assert sum(lowering.get(v, 0) for v in valves) == expected, (midi, valves)
        assert valves == "".join(sorted(set(valves)))


STEPS_FOR_MIDI = {0: ("C", 0), 1: ("C", 1), 2: ("D", 0), 3: ("D", 1), 4: ("E", 0), 5: ("F", 0),
                  6: ("F", 1), 7: ("G", 0), 8: ("G", 1), 9: ("A", 0), 10: ("A", 1), 11: ("B", 0)}  # fmt: skip
