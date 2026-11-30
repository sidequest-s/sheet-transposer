# sheet-transposer

Turn a screenshot of sheet music into a new, transposed sheet — for example for a
B♭ trumpet (+2 semitones). Runs fully offline on Windows and macOS.

> **Status:** under development, no release yet.

## What it does
1. Open a screenshot (PNG or JPG) of printed sheet music.
2. The notes are recognized locally (optical music recognition via
   [homr](https://github.com/liebharc/homr)).
3. Pick the staff you want (e.g. the vocal line of a full score).
4. Choose the instrument the sheet is written for and the instrument you want it for
   (default: concert pitch / C instruments → B♭ trumpet, +2 semitones), the octave, the key
   signature, note names, line layout, and optionally a title and a composer. For the B♭
   trumpet you can also print the valve numbers above the notes (standard fingerings, e.g.
   0 = open, 12 = valves 1 and 2; notes outside the trumpet range get none).
5. Save the result as PNG, optionally also as PDF and MusicXML.

Command line: `sheet-transposer IN.png OUT.png --source 0 --target 2 --title "Song"`
(an instrument is given by its offset, written minus sounding pitch in semitones:
B♭ trumpet +2, A clarinet +3, F horn +7, E♭ alto sax +9, E♭ clarinet −3, C instruments 0).

## Privacy and safety
- No network access at runtime, no telemetry, no automatic updates.
- Only the image you choose is read; only the files you save are written.

## Legal note
Only use sheet music you are allowed to use. Arrangements of copyrighted works are
generally permitted for private use only. This tool does not change who owns the
rights to the music.

## License
[GNU Affero General Public License v3.0](LICENSE). Third-party components and their
licenses: see `THIRD_PARTY_NOTICES.md` (added before the first release).
