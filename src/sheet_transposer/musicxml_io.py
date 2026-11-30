"""MusicXML handling: safe parsing, listing staves, extracting and transposing one staff.

Input is the MusicXML produced by the recognizer (homr). Only partwise scores are
supported. Parsing never resolves DTDs or entities (defusedxml).
"""

from __future__ import annotations

import copy
import re
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from enum import Enum

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import DefusedXMLParser

from .transpose import (
    Pitch,
    Spelling,
    is_out_of_range,
    limit_key,
    note_name,
    simplest_spelling,
    suggest_octave,
    transpose_key,
    transpose_pitch,
    trumpet_fingering,
)

OUT_OF_RANGE_COLOR = "#FF0000"
_IMGPOS = re.compile(r"imgpos:\s*(-?\d+)\s*,\s*(-?\d+)")
_SHARP_ORDER = "FCGDAEB"
_ACCIDENTAL_NAMES = {-2: "flat-flat", -1: "flat", 0: "natural", 1: "sharp", 2: "double-sharp"}
_BEAMABLE = {"eighth", "16th", "32nd", "64th"}
# Child order of <note> required by the MusicXML schema.
_NOTE_ORDER = [
    "grace", "chord", "pitch", "unpitched", "rest", "cue", "duration", "tie", "instrument",
    "voice", "type", "dot", "accidental", "time-modification", "stem", "notehead",
    "notehead-text", "staff", "beam", "notations", "lyric", "play", "listen",
]  # fmt: skip


class MusicXmlError(ValueError):
    """The text is not a MusicXML score we can (safely) read."""


class NameStyle(Enum):
    ENGLISH = "en"
    GERMAN = "de"


class KeyMode(Enum):
    """How the key signature of the result is chosen."""

    FEWER = "fewer"  # transposed key, fewer accidentals
    SHARPS = "sharps"  # transposed key, sharps preferred
    FLATS = "flats"  # transposed key, flats preferred
    MAX2 = "max2"  # at most 2 sharps/flats in the key signature
    MAX1 = "max1"  # at most 1
    NONE = "none"  # no key signature, accidentals in front of the notes

    @property
    def spelling(self) -> Spelling:
        return {KeyMode.SHARPS: Spelling.SHARPS, KeyMode.FLATS: Spelling.FLATS}.get(self, Spelling.FEWER)

    @property
    def max_signature(self) -> int | None:
        return {KeyMode.MAX2: 2, KeyMode.MAX1: 1, KeyMode.NONE: 0}.get(self)


class Layout(Enum):
    """How the bars of the result are distributed over lines."""

    COMPACT = "compact"  # as many bars per line as fit the page
    ORIGINAL = "original"  # the line breaks of the source image


@dataclass(frozen=True)
class StaffInfo:
    index: int  # 1-based position in the score, top to bottom
    part_id: str
    staff: int  # staff number inside the part (piano: 1 = right hand, 2 = left hand)
    name: str
    clef: str  # e.g. "G2", "F4", "C3"
    fifths: int
    note_count: int  # pitched notes, chord tones included
    box: tuple[int, int, int, int] | None  # (left, top, right, bottom) in image pixels
    suspected_drums: bool


# --- reading / writing ------------------------------------------------------


def parse_musicxml(text: str) -> ET.Element:
    """Parse MusicXML text; comments are kept (they carry note image positions)."""
    try:
        parser = DefusedXMLParser(
            target=ET.TreeBuilder(insert_comments=True),
            forbid_dtd=True,
            forbid_entities=True,
            forbid_external=True,
        )
        parser.feed(text)
        root = parser.close()
    except (ET.ParseError, DefusedXmlException) as error:
        raise MusicXmlError(f"not a readable MusicXML file: {error}") from error
    if root.tag != "score-partwise":
        raise MusicXmlError(f"unsupported MusicXML root element <{root.tag}>")
    return root


def to_string(root: ET.Element) -> str:
    """Serialize without comments (no image coordinates in exported files)."""
    clean = copy.deepcopy(root)
    _strip_comments(clean)
    ET.indent(clean)
    return ET.tostring(clean, encoding="unicode", xml_declaration=True)


def _strip_comments(element: ET.Element) -> None:
    for child in list(element):
        if child.tag is ET.Comment:
            element.remove(child)
        else:
            _strip_comments(child)


# --- small helpers ----------------------------------------------------------


def _staff_of(element: ET.Element) -> int:
    return int(element.findtext("staff") or 1)


def _clef_number(clef: ET.Element) -> int:
    return int(clef.get("number") or 1)


def _read_pitch(note: ET.Element) -> Pitch | None:
    pitch = note.find("pitch")
    if pitch is None:
        return None
    return Pitch(
        pitch.findtext("step"),
        int(float(pitch.findtext("alter") or 0)),
        int(pitch.findtext("octave")),
    )


def _write_pitch(note: ET.Element, value: Pitch) -> None:
    """Replace the pitch, children in schema order (step, alter, octave)."""
    pitch = note.find("pitch")
    for child in list(pitch):
        pitch.remove(child)
    ET.SubElement(pitch, "step").text = value.step
    if value.alter:
        ET.SubElement(pitch, "alter").text = str(value.alter)
    ET.SubElement(pitch, "octave").text = str(value.octave)


def _image_position(note: ET.Element) -> tuple[int, int] | None:
    for child in note:
        if child.tag is ET.Comment:
            match = _IMGPOS.search(child.text or "")
            if match:
                return int(match.group(1)), int(match.group(2))
    return None


def _is_tie_continuation(note: ET.Element) -> bool:
    return any(t.get("type") == "stop" for t in note.iter("tie")) or any(
        t.get("type") == "stop" for t in note.iter("tied")
    )


# --- C2: list staves --------------------------------------------------------


def list_staves(root: ET.Element) -> list[StaffInfo]:
    names = {
        sp.get("id"): (sp.findtext("part-name") or "").strip()
        for sp in root.iter("score-part")
    }
    staves: list[StaffInfo] = []
    for part in root.findall("part"):
        part_id = part.get("id")
        count = max([int(s.text) for s in part.iter("staves")] or [1])
        fifths = int(part.findtext("measure/attributes/key/fifths") or 0)
        for staff in range(1, count + 1):
            clef = next((c for c in part.iter("clef") if _clef_number(c) == staff), None)
            clef_text = f"{clef.findtext('sign')}{clef.findtext('line') or ''}" if clef is not None else "G2"
            notes = [n for n in part.iter("note") if _staff_of(n) == staff]
            positions = [
                pos
                for n in _first_system_notes(part)
                if _staff_of(n) == staff and (pos := _image_position(n))
            ]
            box = None
            if positions:
                xs, ys = zip(*positions)
                box = (min(xs), min(ys), max(xs), max(ys))
            staves.append(
                StaffInfo(
                    index=len(staves) + 1,
                    part_id=part_id,
                    staff=staff,
                    name=names.get(part_id, ""),
                    clef=clef_text,
                    fifths=fifths,
                    note_count=sum(n.find("pitch") is not None for n in notes),
                    box=box,
                    suspected_drums=False,
                )
            )
    return [_with_drum_flag(s, staves) for s in staves]


def _first_system_notes(part: ET.Element) -> list[ET.Element]:
    """Notes up to the first system break (<print new-system="yes">)."""
    notes: list[ET.Element] = []
    for index, measure in enumerate(part.findall("measure")):
        if index > 0 and any(p.get("new-system") == "yes" for p in measure.findall("print")):
            break
        notes.extend(measure.iter("note"))
    return notes


def _with_drum_flag(info: StaffInfo, all_staves: list[StaffInfo]) -> StaffInfo:
    """Drum staves: percussion clef, or (as homr reports them) a C clef whose key
    signature differs from the key most other staves agree on."""
    others = [s.fifths for s in all_staves if s is not info]
    usual_key = Counter(others).most_common(1)[0][0] if others else info.fifths
    suspected = info.clef.startswith("percussion") or (
        info.clef.startswith("C") and info.fifths != usual_key
    )
    return StaffInfo(**{**info.__dict__, "suspected_drums": suspected})


# --- C3: extract one staff --------------------------------------------------


def extract_staff(root: ET.Element, part_id: str, staff: int) -> ET.Element:
    """A new single-staff score with one voice; chords reduced to their top note."""
    part = next((p for p in root.findall("part") if p.get("id") == part_id), None)
    if part is None:
        raise MusicXmlError(f"no part {part_id}")
    name = next(
        (sp.findtext("part-name") or "" for sp in root.iter("score-part") if sp.get("id") == part_id),
        "",
    )

    out = ET.Element("score-partwise", version="4.0")
    part_list = ET.SubElement(out, "part-list")
    score_part = ET.SubElement(part_list, "score-part", id="P1")
    ET.SubElement(score_part, "part-name").text = name
    new_part = ET.SubElement(out, "part", id="P1")

    for measure in part.findall("measure"):
        new_measure = ET.SubElement(new_part, "measure", number=measure.get("number", ""))
        voice = None
        groups: list[list[ET.Element]] = []
        for child in measure:
            if child.tag == "attributes":
                attributes = _attributes_for_staff(child, staff)
                if len(attributes):
                    _flush(new_measure, groups)
                    new_measure.append(attributes)
            elif child.tag == "note" and _staff_of(child) == staff:
                note_voice = child.findtext("voice") or "1"
                voice = voice or note_voice
                if note_voice != voice:
                    continue
                if child.find("chord") is not None and groups:
                    groups[-1].append(child)
                else:
                    groups.append([child])
            elif child.tag == "print":
                if child.get("new-system") == "yes":  # the source's line break; layout decides later
                    new_measure.append(ET.Element("print", {"new-system": "yes"}))
            elif child.tag == "barline":
                _flush(new_measure, groups)
                new_measure.append(copy.deepcopy(child))
        _flush(new_measure, groups)
    _normalise_barlines(new_part)
    return out


def _normalise_barlines(part: ET.Element) -> None:
    """Repair what the recogniser gets wrong about repeat signs and endings.

    homr writes a start-of-repeat sign on the *right* barline of the bar after it; it belongs
    on the left. An end-of-repeat sign belongs on the right. Volta brackets (endings) that are
    never closed are dropped. Left barlines go in front of the bar's content, right ones at its end.
    """
    for measure in part.findall("measure"):
        for barline in measure.findall("barline"):
            repeat = barline.find("repeat")
            if repeat is not None:
                barline.set("location", "left" if repeat.get("direction") == "forward" else "right")
    open_endings: dict[str, ET.Element] = {}
    for measure in part.findall("measure"):
        for barline in measure.findall("barline"):
            for ending in barline.findall("ending"):
                number = ending.get("number", "1")
                if ending.get("type") == "start":
                    open_endings[number] = barline
                else:
                    open_endings.pop(number, None)
    for number, barline in open_endings.items():
        for ending in barline.findall("ending"):
            if ending.get("number", "1") == number and ending.get("type") == "start":
                barline.remove(ending)
    for measure in part.findall("measure"):
        for barline in measure.findall("barline"):
            if len(barline) == 0:
                measure.remove(barline)
                continue
            measure.remove(barline)
            if barline.get("location") == "left":
                position = 1 if measure.find("print") is not None else 0
                measure.insert(position, barline)
            else:
                measure.append(barline)


def _flush(measure: ET.Element, groups: list[list[ET.Element]]) -> None:
    for group in groups:
        pitched = [n for n in group if n.find("pitch") is not None]
        top = max(pitched, key=lambda n: _read_pitch(n).midi) if pitched else group[0]
        note = copy.deepcopy(top)
        for tag in ("chord", "staff"):
            for element in note.findall(tag):
                note.remove(element)
        voice = note.find("voice")
        if voice is not None:
            voice.text = "1"
        measure.append(note)
    groups.clear()


def _attributes_for_staff(attributes: ET.Element, staff: int) -> ET.Element:
    """Copy of the attributes relevant to one staff, in MusicXML schema order."""
    out = ET.Element("attributes")
    for tag in ("divisions", "key", "time"):
        for element in attributes.findall(tag):
            number = element.get("number")
            if number is None or int(number) == staff:
                copied = copy.deepcopy(element)
                copied.attrib.pop("number", None)
                out.append(copied)
    for clef in attributes.findall("clef"):
        if _clef_number(clef) == staff:
            copied = copy.deepcopy(clef)
            copied.attrib.pop("number", None)
            out.append(copied)
    return out


# --- transposition ----------------------------------------------------------


def transpose_score(
    line: ET.Element,
    semitones: int,
    octave_shift: int,
    key: KeyMode | Spelling = KeyMode.FEWER,
    names: NameStyle | None = None,
    first_measure: int = 1,
    layout: Layout = Layout.COMPACT,
    title: str = "",
    composer: str = "",
    mark_range: bool = True,
    fingerings: bool = False,
) -> ET.Element:
    """Transpose an extracted single-staff score; result is in treble clef.

    The key signature follows `key` (transposed key, or a limited number of
    accidentals). Accidentals in front of notes and beams are (re)written, notes
    outside the Bb trumpet range are colored red, and with `names` each note (except
    tie continuations) gets its name above it. Bars are numbered from `first_measure`.
    With `layout` ORIGINAL the line breaks of the source are kept, otherwise dropped.
    A non-empty `title` / `composer` is written as the heading of the sheet. `mark_range`
    switches the Bb trumpet range colouring off (for other target instruments). With `fingerings`
    the Bb trumpet valve numbers are written above the notes (above the note names, if both).
    """
    mode = KeyMode(key.value) if isinstance(key, Spelling) else key
    out = copy.deepcopy(line)
    from_fifths, clef_octaves = 0, 0
    real_fifths = transpose_key(0, semitones, mode.spelling)
    shown_fifths = _shown_key(real_fifths, mode)
    divisions, beats, beat_type = 1, 4, 4
    for number, measure in enumerate(out.iter("measure"), start=first_measure):
        measure.set("number", str(number))
        if layout is Layout.COMPACT:
            for print_element in measure.findall("print"):
                measure.remove(print_element)
        written: dict[tuple[str, int], int] = {}  # accidentals in force in this measure
        for child in list(measure):
            if child.tag == "attributes":
                divisions = int(child.findtext("divisions") or divisions)
                beats = int(child.findtext("time/beats") or beats)
                beat_type = int(child.findtext("time/beat-type") or beat_type)
                key_element = child.find("key/fifths")
                if key_element is not None:
                    from_fifths = int(key_element.text)
                    real_fifths = transpose_key(from_fifths, semitones, mode.spelling)
                    shown_fifths = _shown_key(real_fifths, mode)
                    key_element.text = str(shown_fifths)
                clef = child.find("clef")
                if clef is not None:
                    clef_octaves = int(clef.findtext("clef-octave-change") or 0)
                    for element in list(clef):
                        clef.remove(element)
                    ET.SubElement(clef, "sign").text = "G"
                    ET.SubElement(clef, "line").text = "2"
            elif child.tag == "note":
                for element in child.findall("accidental") + child.findall("beam"):
                    child.remove(element)
                source = _read_pitch(child)
                if source is None:
                    continue
                result = transpose_pitch(
                    source.shifted_octaves(clef_octaves), semitones, from_fifths, real_fifths
                ).shifted_octaves(octave_shift)
                if mode.max_signature is not None:
                    prefer_sharps = shown_fifths > 0 or (shown_fifths == 0 and real_fifths >= 0)
                    result = simplest_spelling(result, prefer_sharps)
                _write_pitch(child, result)
                _write_accidental(child, result, shown_fifths, written)
                if mark_range and is_out_of_range(result):
                    child.set("color", OUT_OF_RANGE_COLOR)
                if not _is_tie_continuation(child):
                    texts = []  # top line first: valves, then the note name
                    valves = trumpet_fingering(result) if fingerings else None
                    if valves:
                        texts.append(valves)
                    if names is not None:
                        texts.append(note_name(result, german=names is NameStyle.GERMAN))
                    for number, text in enumerate(texts, start=1):
                        lyric = ET.SubElement(child, "lyric", number=str(number), placement="above")
                        ET.SubElement(lyric, "syllabic").text = "single"
                        ET.SubElement(lyric, "text").text = text
        _add_beams(measure, _beat_length(divisions, beats, beat_type))
        for note in measure.findall("note"):
            _sort_note_children(note)
    _add_heading(out, title, composer)
    return out


MAX_HEADING_LENGTH = 150


def _clean_heading(text: str) -> str:
    """One line, trimmed, no control characters, at most MAX_HEADING_LENGTH characters."""
    printable = "".join(ch if ch.isprintable() else " " for ch in text)
    return " ".join(printable.split())[:MAX_HEADING_LENGTH]


def _add_heading(score: ET.Element, title: str, composer: str) -> None:
    """Title (centred) and composer (right) as the heading of the first page, plus metadata."""
    title, composer = _clean_heading(title), _clean_heading(composer)
    front: list[ET.Element] = []
    if title:
        work = ET.Element("work")
        ET.SubElement(work, "work-title").text = title
        front.append(work)
    if composer:
        identification = ET.Element("identification")
        ET.SubElement(identification, "creator", type="composer").text = composer
        front.append(identification)
    for kind, text, justify, size in (
        ("title", title, "center", "24"),
        ("composer", composer, "right", "12"),
    ):
        if text:
            credit = ET.Element("credit", page="1")
            ET.SubElement(credit, "credit-type").text = kind
            words = ET.SubElement(
                credit,
                "credit-words",
                {"justify": justify, "valign": "top", "font-size": size},
            )
            words.text = text
            front.append(credit)
    for position, element in enumerate(front):
        score.insert(position, element)


def _shown_key(real_fifths: int, mode: KeyMode) -> int:
    if mode.max_signature is None:
        return real_fifths
    return limit_key(real_fifths, mode.max_signature)


def _key_alter(step: str, fifths: int) -> int:
    """Alteration the key signature gives to `step`."""
    if fifths > 0:
        return 1 if step in _SHARP_ORDER[:fifths] else 0
    if fifths < 0:
        return -1 if step in _SHARP_ORDER[::-1][:-fifths] else 0
    return 0


def _write_accidental(
    note: ET.Element, pitch: Pitch, fifths: int, written: dict[tuple[str, int], int]
) -> None:
    """Add <accidental> where the pitch differs from what the key and earlier
    accidentals in this measure imply. Tie continuations never get one."""
    if _is_tie_continuation(note):
        return
    expected = written.get((pitch.step, pitch.octave), _key_alter(pitch.step, fifths))
    if pitch.alter != expected:
        ET.SubElement(note, "accidental").text = _ACCIDENTAL_NAMES[pitch.alter]
        written[(pitch.step, pitch.octave)] = pitch.alter


def _beat_length(divisions: int, beats: int, beat_type: int) -> int:
    length = divisions * 4 // beat_type
    if beat_type == 8 and beats % 3 == 0 and beats > 3:  # compound time: dotted quarter
        length *= 3
    return max(length, 1)


def _add_beams(measure: ET.Element, beat_length: int) -> None:
    """Beam consecutive eighths (and shorter) that fall into the same beat."""
    groups: list[list[ET.Element]] = []
    onset, current_beat = 0, None
    for note in measure.findall("note"):
        duration = int(note.findtext("duration") or 0)
        beamable = note.find("rest") is None and note.findtext("type") in _BEAMABLE
        beat = onset // beat_length
        if beamable and groups and current_beat == beat and groups[-1] is not None:
            groups[-1].append(note)
        elif beamable:
            groups.append([note])
            current_beat = beat
        else:
            groups.append(None)
            current_beat = None
        onset += duration
    for group in groups:
        if group is None or len(group) < 2:
            continue
        for index, note in enumerate(group):
            role = "begin" if index == 0 else "end" if index == len(group) - 1 else "continue"
            ET.SubElement(note, "beam", number="1").text = role


def _sort_note_children(note: ET.Element) -> None:
    def rank(child: ET.Element) -> int:
        if child.tag in _NOTE_ORDER:
            return _NOTE_ORDER.index(child.tag)
        return len(_NOTE_ORDER)

    children = sorted(note, key=rank)
    for child in list(note):
        note.remove(child)
    note.extend(children)


def written_pitches(root: ET.Element) -> list[Pitch]:
    return [p for n in root.iter("note") if (p := _read_pitch(n)) is not None]


def suggest_octave_for(line: ET.Element, semitones: int, spelling: Spelling) -> int:
    """Octave shift suggestion for the trumpet, based on the transposed notes."""
    return suggest_octave(written_pitches(transpose_score(line, semitones, 0, spelling)))
