"""Transposition core: keys, pitches, octave choice, trumpet range and note names.

Pure music logic without any MusicXML handling. Keys are given as the number of
fifths of the key signature (MusicXML <fifths>): 0 = C, 2 = D, -1 = F, 5 = B, ...
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

STEPS = "CDEFGAB"
STEP_PITCH_CLASS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
# Tonic letter of the major key with n fifths is FIFTHS_LETTERS[(n + 1) % 7].
FIFTHS_LETTERS = "FCGDAEB"

# Written range of a Bb trumpet. Sources: https://andrewhugill.com/OrchestraManual/trumpet_range.html and
# https://timbreandorchestration.org/isfee/extreme-orchestration/brass/trumpet (F#3 to C6).
RANGE_LOW = 54  # F#3
RANGE_HIGH = 84  # C6
# Comfortable written range, used to suggest an octave.
COMFORT_LOW = 60  # C4
COMFORT_HIGH = 79  # G5

OCTAVE_CHOICES = (-1, 0, 1)

# An instrument's offset: its written pitch minus the sounding (concert) pitch, in semitones.
# Concert pitch / C instruments have 0, the Bb trumpet +2.
DEFAULT_SOURCE_OFFSET = 0
TRUMPET_OFFSET = 2
DEFAULT_TARGET_OFFSET = TRUMPET_OFFSET
DEFAULT_SEMITONES = DEFAULT_TARGET_OFFSET - DEFAULT_SOURCE_OFFSET

# Written pitch relative to concert pitch for common transposing instruments
# (sources: Wikipedia "Transposing instrument"; intmus.github.io "Instrumental
# Transpositions and Ranges"). Only intervals within -11..+11 are labelled.
TRANSPOSITION_LABELS = {
    0: "concert pitch, C instruments",
    2: "Bb trumpet, Bb clarinet",
    3: "A clarinet",
    7: "F horn",
    9: "Eb alto sax",
    -3: "Eb clarinet",
}


def semitones_between(source_offset: int, target_offset: int) -> int:
    """Shift that turns a sheet written for the source instrument into one for the target.

    The sounding pitch is written pitch - source offset, and the target writes it as
    sounding pitch + target offset.
    """
    return target_offset - source_offset


class Spelling(Enum):
    """How to spell the target key when two spellings are possible."""

    FEWER = "fewer"  # fewer accidentals; tie (6 sharps / 6 flats) -> sharps
    SHARPS = "sharps"
    FLATS = "flats"


@dataclass(frozen=True)
class Pitch:
    step: str  # "C".."B"
    alter: int  # -2..2
    octave: int  # scientific pitch notation, C4 = middle C

    @property
    def midi(self) -> int:
        return 12 * (self.octave + 1) + STEP_PITCH_CLASS[self.step] + self.alter

    def shifted_octaves(self, octaves: int) -> Pitch:
        return Pitch(self.step, self.alter, self.octave + octaves)


def transpose_key(fifths: int, semitones: int, spelling: Spelling = Spelling.FEWER) -> int:
    """Key signature (in fifths) after transposing by `semitones`."""
    # One semitone up = seven fifths up; reduce to 0..11, then list valid spellings.
    base = (fifths + 7 * semitones) % 12
    candidates = [k for k in (base, base - 12) if -7 <= k <= 7]
    if spelling is Spelling.SHARPS:
        return max(candidates)
    if spelling is Spelling.FLATS:
        return min(candidates)
    # Fewer accidentals; on a tie (+6 / -6) the sharp key wins.
    return min(candidates, key=lambda k: (abs(k), -k))


def limit_key(fifths: int, maximum: int) -> int:
    """The key signature with at most `maximum` sharps or flats closest to `fifths`."""
    return max(-maximum, min(maximum, fifths))


def simplest_spelling(pitch: Pitch, prefer_sharps: bool) -> Pitch:
    """Same sounding pitch, written as a natural or with one sharp/flat (B# -> C, Fx -> G)."""
    pitch_class, octave = pitch.midi % 12, pitch.midi // 12 - 1
    if pitch_class in _WHITE_NAMES:
        return Pitch(_WHITE_NAMES[pitch_class], 0, octave)
    if prefer_sharps:
        return Pitch(_WHITE_NAMES[pitch_class - 1], 1, octave)
    return Pitch(_WHITE_NAMES[pitch_class + 1], -1, octave)


def _tonic_step_index(fifths: int) -> int:
    return STEPS.index(FIFTHS_LETTERS[(fifths + 1) % 7])


def transpose_pitch(pitch: Pitch, semitones: int, from_fifths: int, to_fifths: int) -> Pitch:
    """Move `pitch` by exactly `semitones`, spelled to fit the target key.

    The letter moves by the same number of steps as the key's tonic letter; the
    accidental is then whatever makes the pitch exact.
    """
    letter_shift = (_tonic_step_index(to_fifths) - _tonic_step_index(from_fifths)) % 7
    step = STEPS[(STEPS.index(pitch.step) + letter_shift) % 7]
    target = pitch.midi + semitones
    spelled = _spell(target, step)
    if abs(spelled.alter) <= 2:
        return spelled
    # Rare: an already odd source accidental (e.g. E# in Cb major) would need a
    # triple accidental. Fall back to the spelling with the fewest accidentals.
    return min((_spell(target, s) for s in STEPS), key=lambda x: abs(x.alter))


def _spell(midi: int, step: str) -> Pitch:
    """`midi` written with letter `step`, in the octave that needs the smallest accidental."""
    octave = min(range(-1, 10), key=lambda o: abs(midi - Pitch(step, 0, o).midi))
    return Pitch(step, midi - Pitch(step, 0, octave).midi, octave)


# Standard valve fingerings of the Bb trumpet by written pitch (MIDI number): "0" = open, otherwise
# the valves pressed. Valve 1 lowers by 2 semitones, valve 2 by 1, valve 3 by 3; a note lies that
# many semitones below the next open note (C4 G4 C5 E5 G5 C6). tests/test_transpose.py checks every
# entry against this rule. Where alternatives exist (e.g. 12 or 3 for a minor third below an open
# note) the usual first choice is listed. Sources: Wikiversity "Trumpet" (valve rule and the
# chromatic table C4-C5), Wikipedia/Commons "Special-T trumpet overtone series" (F#3 = 1-2-3, G3 = 1-3).
_TRUMPET_FINGERINGS = {
    54: "123", 55: "13", 56: "23", 57: "12", 58: "1", 59: "2",
    60: "0", 61: "123", 62: "13", 63: "23", 64: "12", 65: "1", 66: "2",
    67: "0", 68: "23", 69: "12", 70: "1", 71: "2",
    72: "0", 73: "12", 74: "1", 75: "2", 76: "0", 77: "1", 78: "2",
    79: "0", 80: "23", 81: "12", 82: "1", 83: "2", 84: "0",
}  # fmt: skip


def trumpet_fingering(pitch: Pitch) -> str | None:
    """Valve numbers for a written pitch ("0" open, "12", "123" ...); None outside F#3..C6."""
    return _TRUMPET_FINGERINGS.get(pitch.midi)


def is_out_of_range(pitch: Pitch) -> bool:
    """True if the written pitch lies outside the Bb trumpet range F#3..C6."""
    return not RANGE_LOW <= pitch.midi <= RANGE_HIGH


def suggest_octave(pitches: list[Pitch]) -> int:
    """Octave shift (-1, 0 or +1) that puts the most notes into the comfortable range.

    Ties: fewer notes out of range wins, then no shift, then downwards.
    """

    def score(octaves: int) -> tuple[int, int, int, int]:
        shifted = [x.midi + 12 * octaves for x in pitches]
        comfortable = sum(COMFORT_LOW <= m <= COMFORT_HIGH for m in shifted)
        playable = sum(RANGE_LOW <= m <= RANGE_HIGH for m in shifted)
        return (comfortable, playable, -abs(octaves), -octaves)

    return max(OCTAVE_CHOICES, key=score)


_SHARP_NAMES = {1: "C#", 3: "D#", 6: "F#", 8: "G#", 10: "A#"}
_FLAT_NAMES = {1: "Db", 3: "Eb", 6: "Gb", 8: "Ab", 10: "Bb"}
_WHITE_NAMES = {0: "C", 2: "D", 4: "E", 5: "F", 7: "G", 9: "A", 11: "B"}
_GERMAN = {
    "B": "H",
    "C#": "Cis", "D#": "Dis", "F#": "Fis", "G#": "Gis", "A#": "Ais",
    "Db": "Des", "Eb": "Es", "Gb": "Ges", "Ab": "As", "Bb": "B",
}  # fmt: skip


def note_name(pitch: Pitch, german: bool = False) -> str:
    """Simplest name of the sounding key: B# -> C, Fx -> G; sharp/flat kept as written."""
    pitch_class = pitch.midi % 12
    if pitch_class in _WHITE_NAMES:
        name = _WHITE_NAMES[pitch_class]
    elif pitch.alter > 0:
        name = _SHARP_NAMES[pitch_class]
    else:
        name = _FLAT_NAMES[pitch_class]
    return _GERMAN.get(name, name) if german else name
