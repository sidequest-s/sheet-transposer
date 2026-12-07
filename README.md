# sheet-transposer

**Transpose sheet music from a screenshot.** Sheet Transposer reads a screenshot of printed sheet music
(optical music recognition), and writes a new, transposed sheet as PNG, PDF or MusicXML — for example for a
B♭ trumpet (+2 semitones), with optional note names and trumpet valve numbers above the notes.
**Runs fully offline.** Free download for Windows; macOS and Linux run from source.

*Deutsch: Noten per Screenshot einlesen und für die B-Trompete (oder andere Instrumente) transponieren — komplett offline.*

> **The only official download page is [Releases](https://github.com/sidequest-s/sheet-transposer/releases).**
> Copies elsewhere (other accounts, forums, videos, mirror sites) are not from the author. Compare the
> checksum (below) before you run anything.

*Developed with AI assistance (Claude Code) and tested by the author.*

![status](https://img.shields.io/badge/status-v0.1-blue) ![licence](https://img.shields.io/badge/licence-AGPL--3.0-green)

## Download (Windows, 64-bit)
1. Go to **[Releases](../../releases)** and download `SheetTransposer-…-windows-x64.zip`
   (several hundred MB; the program contains its own recognition models).
2. Right-click the ZIP → *Extract all…*. Keep the folder together.
3. Double-click **`SheetTransposer.exe`**.

Extract the ZIP into a folder inside your own user profile (for example *Documents*), not into a folder that other users
or programs can write to: like any program folder, it loads its libraries from where it lives.

Windows may warn *"Windows protected your PC"* (SmartScreen) because this free program is not
signed with a paid certificate. Click *More info → Run anyway* **only if** the ZIP comes from this
page and its checksum matches (next section).

### Check your download
Every release has a `SHA256SUMS.txt`. In PowerShell:

```powershell
Get-FileHash .\SheetTransposer-*-windows-x64.zip -Algorithm SHA256
```

The value must equal the one in `SHA256SUMS.txt`. Releases built on GitHub also carry a signed
build provenance; with the [GitHub CLI](https://cli.github.com) you can verify that the ZIP was built
from this repository's code:

```
gh attestation verify SheetTransposer-<version>-windows-x64.zip --repo sidequest-s/sheet-transposer
```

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

Command line (also in the download as `SheetTransposer-cli.exe`):

```
sheet-transposer IN.png OUT.png --source 0 --target 2 --title "Song" --composer "Name"
```

An instrument is given by its offset, written minus sounding pitch in semitones: B♭ trumpet +2,
A clarinet +3, F horn +7, E♭ alto sax +9, E♭ clarinet −3, C instruments 0. Run with `--help`.

### Known limits
The recognition is very good on clean, digitally set music, but not perfect (about 95–100 % of the
notes on the test images). Always check the result. Not read or not supported: lyrics, chord
symbols, dynamics, octave clefs ("8"), drum staves; photos are not supported yet (screenshots
only). Fingerings are the standard ones; alternatives are not shown.

## Privacy and safety
- **No network access at runtime**, no telemetry, no automatic updates, no settings file, no
  registry entries, no autostart. A built-in switch refuses every connection to other computers,
  and the finished Windows program is tested on every release while a firewall rule blocks all its network access.
- Only the image you choose is read; only the files you save (and a temporary folder that is
  deleted again) are written.
- Images are checked before use: only real PNG/JPEG files, size limits, and the image is re-encoded
  without metadata before it reaches the recognizer. The recognition models are pinned by
  SHA-256 and verified on every start; they are plain ONNX files (no pickle files that could run code).
- Releases are built by GitHub Actions from this repository (pinned actions, read-only token, tests
  and a smoke test of the finished build). See [SECURITY.md](SECURITY.md).

## Run from source (Windows, macOS, Linux)
Needs [uv](https://docs.astral.sh/uv/). Python 3.14 is installed by uv.

```
uv sync --locked                       # exact, hash-pinned versions; wheels only
uv run python tools/fetch_models.py    # downloads the 3 models and checks their SHA-256
uv run pytest                          # optional: the test suite
PYTHONPATH=src uv run python -m sheet_transposer      # opens the window
```

On Windows PowerShell set the path first: `$env:PYTHONPATH = "src"`.
Build the Windows program yourself: `uv run pyinstaller packaging/sheet-transposer.spec --noconfirm`.

## Legal note
Only use sheet music you are allowed to use. Arrangements of copyrighted works are
generally permitted for private use only. This tool does not change who owns the
rights to the music. The test images in this repository are generated by the project from
melodies it defines itself (invented or public domain).

## Licence
[GNU Affero General Public License v3.0](LICENSE). Third-party components, the recognition models
and their training-data licences, and the music fonts: see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
