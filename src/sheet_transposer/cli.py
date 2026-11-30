"""Command line interface.

    sheet-transposer INPUT.png OUTPUT.png [--source 0] [--target 2] [--octave auto] [--staff N]
                     [--key fewer|sharps|flats|max2|max1|none] [--first-bar N] [--names en|de]
                     [--layout compact|original] [--title TEXT] [--composer TEXT] [--valves]
                     [--pdf] [--musicxml] [--crop L,T,R,B] [--force]
    sheet-transposer INPUT.png --list-staves

Exit codes: 0 ok, 1 usage problem, 2 unusable input, 3 nothing recognized,
4 recognition models missing or changed.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .image_input import InputImageError
from .models import ModelError, verify_models
from .musicxml_io import (
    KeyMode,
    Layout,
    NameStyle,
    extract_staff,
    list_staves,
    parse_musicxml,
    suggest_octave_for,
    to_string,
    transpose_score,
)
from .omr import RecognitionError, recognize
from .render import render_pdf, render_png
from .transpose import (
    DEFAULT_SOURCE_OFFSET,
    DEFAULT_TARGET_OFFSET,
    TRUMPET_OFFSET,
    semitones_between,
)


def _offset(value: str) -> int:
    number = int(value)
    if not -11 <= number <= 11:
        raise argparse.ArgumentTypeError("must be between -11 and 11")
    return number


def _crop(value: str) -> tuple[int, int, int, int]:
    parts = [int(x) for x in value.split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("expected LEFT,TOP,RIGHT,BOTTOM")
    return tuple(parts)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sheet-transposer",
        description=(
            "Transpose a screenshot of sheet music from the source instrument to the target "
            "instrument (defaults: concert pitch -> Bb trumpet, +2 semitones). An instrument is given "
            "by its offset: written minus sounding pitch in semitones (Bb trumpet +2, A clarinet +3, "
            "F horn +7, Eb alto sax +9, Eb clarinet -3, C instruments 0)."
        ),
    )
    parser.add_argument("input", type=Path, help="PNG or JPG image of sheet music")
    parser.add_argument("output", type=Path, nargs="?", help="PNG file to write")
    parser.add_argument(
        "--source", type=_offset, default=DEFAULT_SOURCE_OFFSET, help="offset of the sheet's instrument"
    )
    parser.add_argument(
        "--target", type=_offset, default=DEFAULT_TARGET_OFFSET, help="offset of the target instrument"
    )
    parser.add_argument(
        "--valves", action="store_true", help="write the Bb trumpet valve numbers above the notes"
    )
    parser.add_argument("--title", default="", help="title printed above the music")
    parser.add_argument("--composer", default="", help="composer printed above the music")
    parser.add_argument("--octave", choices=["auto", "-1", "0", "1"], default="auto")
    parser.add_argument("--staff", type=int, help="staff number from --list-staves")
    parser.add_argument(
        "--key",
        choices=[m.value for m in KeyMode],
        default="fewer",
        help="key signature: transposed key (fewer/sharps/flats) or at most 2/1/0 accidentals",
    )
    parser.add_argument("--first-bar", type=int, default=1, help="number of the first bar")
    parser.add_argument(
        "--layout",
        choices=[layout.value for layout in Layout],
        default=Layout.COMPACT.value,
        help="compact: as many bars per line as fit; original: the line breaks of the source image",
    )
    parser.add_argument("--names", choices=["en", "de"], help="print note names above the notes")
    parser.add_argument("--pdf", action="store_true", help="also write a PDF next to the PNG")
    parser.add_argument("--musicxml", action="store_true", help="also write MusicXML")
    parser.add_argument("--crop", type=_crop, help="only use this area of the image")
    parser.add_argument("--force", action="store_true", help="overwrite existing files")
    parser.add_argument("--list-staves", action="store_true", help="only list recognized staves")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.output is None and not args.list_staves:
        parser.error("OUTPUT is required unless --list-staves is given")

    outputs = []
    if args.output is not None:
        outputs = [args.output.with_suffix(".png")]
        if args.pdf:
            outputs.append(args.output.with_suffix(".pdf"))
        if args.musicxml:
            outputs.append(args.output.with_suffix(".musicxml"))
        existing = [str(p) for p in outputs if p.exists()]
        if existing and not args.force:
            print(f"error: file exists (use --force): {', '.join(existing)}", file=sys.stderr)
            return 1

    try:
        verify_models()
    except ModelError as error:
        print(f"error: {error}", file=sys.stderr)
        return 4

    try:
        score = parse_musicxml(recognize(args.input, args.crop))
    except InputImageError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except RecognitionError as error:
        print(f"error: {error}", file=sys.stderr)
        return 3

    staves = list_staves(score)
    if args.list_staves:
        for staff in staves:
            note = " (drums, not supported)" if staff.suspected_drums else ""
            print(f"{staff.index}: {staff.name or 'staff'} - clef {staff.clef}, {staff.note_count} notes{note}")
        return 0

    usable = [s for s in staves if not s.suspected_drums]
    if args.staff is None:
        chosen = usable[0] if usable else None
    else:
        chosen = next((s for s in usable if s.index == args.staff), None)
    if chosen is None:
        print(f"error: no usable staff {args.staff or ''} (see --list-staves)", file=sys.stderr)
        return 1

    if args.valves and args.target != TRUMPET_OFFSET:
        print("error: valve numbers are only available for the Bb trumpet (--target 2)", file=sys.stderr)
        return 1

    key = KeyMode(args.key)
    line = extract_staff(score, chosen.part_id, chosen.staff)
    semitones = semitones_between(args.source, args.target)
    is_trumpet = args.target == TRUMPET_OFFSET  # range colouring and octave advice are for the Bb trumpet
    if args.octave == "auto":
        octave = suggest_octave_for(line, semitones, key.spelling) if is_trumpet else 0
    else:
        octave = int(args.octave)
    names = {"en": NameStyle.ENGLISH, "de": NameStyle.GERMAN}.get(args.names)
    result = to_string(
        transpose_score(
            line,
            semitones,
            octave,
            key,
            names,
            first_measure=args.first_bar,
            layout=Layout(args.layout),
            title=args.title,
            composer=args.composer,
            mark_range=is_trumpet,
            fingerings=args.valves,
        )
    )

    for path in outputs:
        if path.suffix == ".png":
            render_png(result, path)
        elif path.suffix == ".pdf":
            render_pdf(result, path)
        else:
            path.write_text(result, encoding="utf-8")
    print(
        f"staff {chosen.index}, {semitones:+d} semitones, octave {octave:+d}: "
        f"saved {', '.join(p.name for p in outputs)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
