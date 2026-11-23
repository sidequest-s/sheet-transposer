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
    note_name,
    suggest_octave,
    transpose_key,
    transpose_pitch,
)

OUT_OF_RANGE_COLOR = "#FF0000"
_IMGPOS = re.compile(r"imgpos:\s*(-?\d+)\s*,\s*(-?\d+)")


class MusicXmlError(ValueError):
    """The text is not a MusicXML score we can (safely) read."""


class NameStyle(Enum):
    ENGLISH = "en"
    GERMAN = "de"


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
            elif child.tag == "barline":
                _flush(new_measure, groups)
                new_measure.append(copy.deepcopy(child))
        _flush(new_measure, groups)
    return out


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
    spelling: Spelling = Spelling.FEWER,
    names: NameStyle | None = None,
) -> ET.Element:
    """Transpose an extracted single-staff score; result is in treble clef.

    Notes outside the Bb trumpet range are colored red. With `names`, each note
    (except tie continuations) gets its name as text above it.
    """
    out = copy.deepcopy(line)
    from_fifths, to_fifths, clef_octaves = 0, transpose_key(0, semitones, spelling), 0
    for measure in out.iter("measure"):
        for child in list(measure):
            if child.tag == "attributes":
                key = child.find("key/fifths")
                if key is not None:
                    from_fifths = int(key.text)
                    to_fifths = transpose_key(from_fifths, semitones, spelling)
                    key.text = str(to_fifths)
                clef = child.find("clef")
                if clef is not None:
                    clef_octaves = int(clef.findtext("clef-octave-change") or 0)
                    for element in list(clef):
                        clef.remove(element)
                    ET.SubElement(clef, "sign").text = "G"
                    ET.SubElement(clef, "line").text = "2"
            elif child.tag == "note":
                for accidental in child.findall("accidental"):
                    child.remove(accidental)
                source = _read_pitch(child)
                if source is None:
                    continue
                result = transpose_pitch(
                    source.shifted_octaves(clef_octaves), semitones, from_fifths, to_fifths
                ).shifted_octaves(octave_shift)
                _write_pitch(child, result)
                if is_out_of_range(result):
                    child.set("color", OUT_OF_RANGE_COLOR)
                if names is not None and not _is_tie_continuation(child):
                    lyric = ET.SubElement(child, "lyric", number="1", placement="above")
                    ET.SubElement(lyric, "syllabic").text = "single"
                    ET.SubElement(lyric, "text").text = note_name(
                        result, german=names is NameStyle.GERMAN
                    )
    return out


def written_pitches(root: ET.Element) -> list[Pitch]:
    return [p for n in root.iter("note") if (p := _read_pitch(n)) is not None]


def suggest_octave_for(line: ET.Element, semitones: int, spelling: Spelling) -> int:
    """Octave shift suggestion for the trumpet, based on the transposed notes."""
    return suggest_octave(written_pitches(transpose_score(line, semitones, 0, spelling)))
