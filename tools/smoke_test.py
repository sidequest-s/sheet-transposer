"""Smoke test of a built app folder (what the release workflow runs on the finished build).

Usage:  python tools/smoke_test.py path/to/SheetTransposer

Checks, on the finished build and not on the source tree:
  1. no pickle-style or training-checkpoint files are inside (they can run code when loaded),
  2. the three recognition models inside match their pinned SHA-256 values,
  3. the command-line program transposes a test image end to end (PNG, PDF, MusicXML),
  4. text (note names, title) is really drawn, not shown as empty boxes (a Windows font problem),
  5. everything also works when the program, the image, the output and the temporary folder are in
     folders with umlauts and non-Latin characters (a Windows user name with an umlaut),
  6. the window program starts and stays alive.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sheet_transposer.models import MODELS, sha256_of  # noqa: E402

FORBIDDEN_SUFFIXES = {".pt", ".pth", ".pkl", ".pickle", ".ckpt", ".safetensors", ".bin"}
TEST_IMAGE = ROOT / "tests" / "fixtures" / "scale_d_major.png"
WINDOW_SECONDS = 12


def fail(message: str) -> None:
    print(f"SMOKE TEST FAILED: {message}", file=sys.stderr)
    sys.exit(1)


def program(folder: Path, name: str) -> Path:
    path = folder / (name + (".exe" if os.name == "nt" else ""))
    if not path.is_file():
        fail(f"{path} not found")
    return path


def check_files(folder: Path) -> None:
    files = [p for p in folder.rglob("*") if p.is_file()]
    bad = [str(p.relative_to(folder)) for p in files if p.suffix.lower() in FORBIDDEN_SUFFIXES]
    if bad:
        fail(f"files that can execute code when loaded: {bad[:5]}")
    for model in MODELS:
        found = [p for p in files if p.name == model.name]
        if len(found) != 1:
            fail(f"{model.name}: expected exactly one copy, found {len(found)}")
        if sha256_of(found[0]) != model.sha256:
            fail(f"{model.name}: wrong SHA-256 in the build")
    print(f"ok: {len(files)} files, no code-carrying model files, {len(MODELS)} models match their hashes")


def check_command_line(folder: Path) -> None:
    with tempfile.TemporaryDirectory() as work:
        out = Path(work) / "result.png"
        run = subprocess.run(
            [str(program(folder, "SheetTransposer-cli")), str(TEST_IMAGE), str(out), "--pdf", "--musicxml"],
            capture_output=True,
            text=True,
            timeout=600,
        )
        if run.returncode != 0:
            fail(f"command line exited with {run.returncode}\n{run.stdout}\n{run.stderr}")
        if not out.read_bytes().startswith(b"\x89PNG"):
            fail("result is not a PNG")
        if not out.with_suffix(".pdf").read_bytes().startswith(b"%PDF"):
            fail("result is not a PDF")
        musicxml = out.with_suffix(".musicxml").read_text(encoding="utf-8")
        if "<fifths>4</fifths>" not in musicxml:  # D major, +2 semitones -> E major
            fail("MusicXML does not contain the expected key (E major)")
    print("ok: command line transposed the test image to PNG, PDF and MusicXML")


def ink(png: Path) -> int:
    """Number of clearly dark pixels in a PNG (empty text boxes are almost white)."""
    from PIL import Image

    with Image.open(png) as image:
        return sum(1 for value in image.convert("L").get_flattened_data() if value < 100)


def check_text_is_drawn(folder: Path) -> None:
    cli = str(program(folder, "SheetTransposer-cli"))
    with tempfile.TemporaryDirectory() as work:
        plain, texted = Path(work) / "plain.png", Path(work) / "texted.png"
        base = [cli, str(TEST_IMAGE)]
        for target, extra in ((plain, []), (texted, ["--names", "en", "--title", "Smoke Test Title"])):
            run = subprocess.run([*base, str(target), *extra], capture_output=True, text=True, timeout=600)
            if run.returncode != 0:
                fail(f"command line exited with {run.returncode}\n{run.stdout}\n{run.stderr}")
        added = ink(texted) - ink(plain)
        if added < 1500:  # a title and eight note names add several thousand dark pixels
            fail(f"note names and title add only {added} dark pixels: text is not drawn (missing fonts?)")
    print(f"ok: text is drawn ({added} dark pixels added by note names and a title)")


def check_non_ascii_paths(folder: Path) -> None:
    """Some libraries (OpenCV, the engraver) fail on Windows when a path is not plain ASCII."""
    with tempfile.TemporaryDirectory() as work:
        base = Path(work) / "Ümläut Ärger 音楽"
        program_folder = base / "Programm-ß" / "SheetTransposer"
        shutil.copytree(folder, program_folder)
        temp = base / "Temp-ü"
        temp.mkdir()
        image = base / "Eingabe-ö.png"
        shutil.copy(TEST_IMAGE, image)
        out = base / "Ausgabe-é.png"
        env = {**os.environ, "TEMP": str(temp), "TMP": str(temp), "TMPDIR": str(temp)}
        run = subprocess.run(
            [str(program(program_folder, "SheetTransposer-cli")), str(image), str(out), "--musicxml", "--names", "de"],
            capture_output=True,
            text=True,
            timeout=600,
            env=env,
        )
        if run.returncode != 0:
            fail(f"with non-ASCII paths the command line exited with {run.returncode}\n{run.stdout}\n{run.stderr}")
        if not out.read_bytes().startswith(b"\x89PNG") or ink(out) < 3000:
            fail("with non-ASCII paths the result is missing or empty")
        if "<fifths>4</fifths>" not in out.with_suffix(".musicxml").read_text(encoding="utf-8"):
            fail("with non-ASCII paths the MusicXML is wrong")
        leftovers = list(temp.iterdir())
        if leftovers:
            fail(f"temporary files left behind: {[p.name for p in leftovers]}")
    print("ok: works from, and with files in, folders with umlauts and non-Latin characters")


def check_window(folder: Path) -> None:
    # Offscreen avoids a visible window; on Windows that platform has no fonts, so use the real one.
    env = dict(os.environ)
    if os.name != "nt":
        env["QT_QPA_PLATFORM"] = "offscreen"
    process = subprocess.Popen(
        [str(program(folder, "SheetTransposer"))], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    time.sleep(WINDOW_SECONDS)
    code = process.poll()
    if code is not None:
        fail(f"the window program stopped by itself (exit code {code})")
    process.terminate()
    try:
        process.wait(timeout=20)
    except subprocess.TimeoutExpired:
        process.kill()
    print(f"ok: the window program ran for {WINDOW_SECONDS} s without stopping")


def main() -> None:
    if len(sys.argv) != 2:
        fail("usage: python tools/smoke_test.py path/to/SheetTransposer")
    folder = Path(sys.argv[1]).resolve()
    check_files(folder)
    check_command_line(folder)
    check_text_is_drawn(folder)
    check_non_ascii_paths(folder)
    check_window(folder)
    print("SMOKE TEST PASSED")


if __name__ == "__main__":
    main()
