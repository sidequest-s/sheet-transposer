"""Optical music recognition with homr, sandboxed in a temporary folder.

homr writes its result and helper images next to the image it reads. The user's file
is therefore never handed to homr: the validated, re-encoded PNG is written into a
fresh temporary folder, homr runs there, the MusicXML is read back, and the folder is
deleted. homr runs on the CPU with title detection, cache and debug output disabled.
"""

from __future__ import annotations

import contextlib
import io
import tempfile
from pathlib import Path

import onnxruntime
from homr.main import ProcessingConfig, process_image
from homr.music_xml_generator import XmlGeneratorArguments

from .image_input import prepare_image

# Second switch, the library's documented one (the environment variable is set in __init__.py).
getattr(onnxruntime, "disable_telemetry_events", lambda: None)()

_CONFIG = ProcessingConfig(
    enable_debug=False,
    enable_cache=False,
    write_staff_positions=False,
    read_staff_positions=False,
    selected_staff=-1,
    transformer_use_gpu=False,
    segnet_use_gpu=False,
    coreml_encoder=False,
    title_detection=False,
)


class RecognitionError(RuntimeError):
    """No music could be recognized; the message is meant for the user."""


def recognize(source: Path, crop: tuple[int, int, int, int] | None = None) -> str:
    """Recognize the sheet music in `source` and return MusicXML text.

    Raises InputImageError for unusable files and RecognitionError if no music is found.
    """
    onnxruntime.set_default_logger_severity(3)
    with tempfile.TemporaryDirectory(prefix="sheet-transposer-") as work:
        image = prepare_image(source, Path(work), crop)
        # homr reports progress (incl. temporary paths and all recognized notes) on
        # stdout/stderr; keep that out of the user's terminal.
        quiet = io.StringIO()
        try:
            with contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(quiet):
                result = process_image(str(image), _CONFIG, XmlGeneratorArguments())
        except Exception as error:
            raise RecognitionError(
                "No sheet music could be recognized in this image. "
                "Try selecting only the area with the notes."
            ) from error
        return Path(result).read_text(encoding="utf-8")
