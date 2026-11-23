"""Generate the recognition test images from melodies defined in this file.

Usage:  python tools/make_fixtures.py

For each melody this writes tests/fixtures/<name>.musicxml (the ground truth) and
tests/fixtures/<name>.png (engraved by Verovio, drawn by Qt). Nothing is copied from
existing sheet music; see tests/fixtures/README.md for the origin of each melody.

Notation: "F#4:q" = F#4 quarter, "r:e" = eighth rest, "q." = dotted, a trailing "~"
ties to the next note, "3[ ... ]" = triplet. Lengths: w h q e s.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sheet_transposer.render import render_png  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
DIVISIONS = 24
LENGTHS = {"w": ("whole", 96), "h": ("half", 48), "q": ("quarter", 24), "e": ("eighth", 12), "s": ("16th", 6)}

MELODIES = {
    # D major scale up and down (2 sharps).
    "scale_d_major": (2, ["D4:q E4:q F#4:q G4:q", "A4:q B4:q C#5:q D5:q",
                          "D5:q C#5:q B4:q A4:q", "G4:q F#4:q E4:q D4:q", "D4:w"]),
    # Invented for this project: eighths, dotted note, triplet, rest, tie (G major).
    "invented_g_major": (1, ["G4:q B4:e A4:e G4:q. D5:e", "3[E5:e D5:e C5:e] B4:q A4:h",
                             "r:e F#4:e A4:q~ A4:e G4:e F#4:q", "G4:w"]),
    # "Alle meine Entchen", traditional German children's song (public domain),
    # newly set in F major for this project.
    "alle_meine_entchen": (-1, ["F4:q G4:q A4:q Bb4:q", "C5:h C5:h", "D5:q D5:q D5:q D5:q",
                                "C5:w", "D5:q D5:q D5:q D5:q", "C5:w", "Bb4:q Bb4:q Bb4:q Bb4:q",
                                "A4:h A4:h", "G4:q G4:q G4:q G4:q", "F4:w"]),
}  # fmt: skip


def note_xml(token: str, triplet: str | None) -> str:
    match = re.fullmatch(r"(r|([A-G])([#b]?)(\d)):([whqes])(\.?)(~?)", token)
    if match is None:
        raise ValueError(f"bad token {token!r}")
    _, step, accidental, octave, length, dot, tie = match.groups()
    type_name, duration = LENGTHS[length]
    if dot:
        duration = duration * 3 // 2
    if triplet:
        duration = duration * 2 // 3
    parts = ["<note>"]
    if step is None:
        parts.append("<rest/>")
    else:
        alter = {"#": "<alter>1</alter>", "b": "<alter>-1</alter>", "": ""}[accidental]
        parts.append(f"<pitch><step>{step}</step>{alter}<octave>{octave}</octave></pitch>")
    parts.append(f"<duration>{duration}</duration>")
    if tie:
        parts.append('<tie type="start"/>')
    parts.append(f"<voice>1</voice><type>{type_name}</type>{'<dot/>' if dot else ''}")
    if triplet:
        parts.append("<time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>")
    notations = []
    if tie:
        notations.append('<tied type="start"/>')
    if triplet in ("start", "stop"):
        notations.append(f'<tuplet type="{triplet}"/>')
    if notations:
        parts.append(f"<notations>{''.join(notations)}</notations>")
    parts.append("</note>")
    return "".join(parts)


def measure_xml(text: str) -> str:
    tokens = re.findall(r"3\[[^\]]*\]|\S+", text)
    notes = []
    for token in tokens:
        if token.startswith("3["):
            inner = token[2:-1].split()
            for index, note in enumerate(inner):
                role = "start" if index == 0 else "stop" if index == len(inner) - 1 else "middle"
                notes.append(note_xml(note, role))
        else:
            notes.append(note_xml(token, None))
    return "".join(notes)


def score_xml(fifths: int, measures: list[str]) -> str:
    body = []
    for number, measure in enumerate(measures, start=1):
        attributes = ""
        if number == 1:
            attributes = (
                f"<attributes><divisions>{DIVISIONS}</divisions><key><fifths>{fifths}</fifths></key>"
                "<time><beats>4</beats><beat-type>4</beat-type></time>"
                "<clef><sign>G</sign><line>2</line></clef></attributes>"
            )
        body.append(f'<measure number="{number}">{attributes}{measure_xml(measure)}</measure>')
    # Stop ties on the note following a tie start.
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<score-partwise version="4.0">'
        '<part-list><score-part id="P1"><part-name></part-name></score-part></part-list>'
        f'<part id="P1">{"".join(body)}</part></score-partwise>\n'
    )
    return _close_ties(xml)


def _close_ties(xml: str) -> str:
    notes = xml.split("<note>")
    for index in range(1, len(notes) - 1):
        if '<tie type="start"/>' in notes[index]:
            following = notes[index + 1]
            following = re.sub(r"(<duration>\d+</duration>)", r'\1<tie type="stop"/>', following, count=1)
            if "<notations>" in following:
                following = following.replace("<notations>", '<notations><tied type="stop"/>', 1)
            else:
                following = following.replace("</note>", '<notations><tied type="stop"/></notations></note>', 1)
            notes[index + 1] = following
    return "<note>".join(notes)


def main() -> int:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    for name, (fifths, measures) in MELODIES.items():
        xml = score_xml(fifths, measures)
        (FIXTURES / f"{name}.musicxml").write_text(xml, encoding="utf-8")
        render_png(xml, FIXTURES / f"{name}.png")
        size = (FIXTURES / f"{name}.png").stat().st_size
        print(f"{name}: {size // 1024} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
