"""No telemetry: onnxruntime (Microsoft) ships telemetry code that is on by default."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = str(Path(__file__).resolve().parents[1] / "src")


def python(code: str, temp: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONPATH": SRC, "TMPDIR": str(temp), "TEMP": str(temp), "TMP": str(temp)}
    env.pop("ORT_DISABLE_TELEMETRY", None)  # prove that the program itself switches it off
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120)


def test_importing_the_package_switches_onnxruntime_telemetry_off():
    with tempfile.TemporaryDirectory() as temp:
        run = python("import sheet_transposer, os; print(os.environ.get('ORT_DISABLE_TELEMETRY'))", Path(temp))
    assert run.stdout.strip() == "1", run.stderr


def test_onnxruntime_leaves_no_session_file_behind():
    """Without the switch onnxruntime writes a '.ses' file (session id) into the temp folder at import."""
    with tempfile.TemporaryDirectory() as temp:
        run = python("import sheet_transposer.omr", Path(temp))
        assert run.returncode == 0, run.stderr
        assert sorted(p.name for p in Path(temp).iterdir()) == []


def test_the_documented_switch_is_called_as_well():
    with tempfile.TemporaryDirectory() as temp:
        code = (
            "import onnxruntime as o\n"
            "calls = []\n"
            "o.disable_telemetry_events = lambda: calls.append('off')\n"
            "import sheet_transposer.omr\n"
            "print(calls)"
        )
        run = python(code, Path(temp))
    assert run.stdout.strip() == "['off']", run.stderr
