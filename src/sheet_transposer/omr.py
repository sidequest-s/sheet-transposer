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

import cv2
import numpy as np
import onnxruntime
from homr.main import ProcessingConfig, process_image
from homr.music_xml_generator import XmlGeneratorArguments

from .image_input import prepare_image

# Second switch, the library's documented one (the environment variable is set in __init__.py).
getattr(onnxruntime, "disable_telemetry_events", lambda: None)()

def imread_unicode(path: str, flags: int = cv2.IMREAD_COLOR):  # noqa: ANN201
    """`cv2.imread` that also opens paths with non-ASCII characters on Windows.

    OpenCV passes the path to the C library in the system code page, so a folder such as
    C:\\Users\\<name>\\... cannot be opened and homr would report "no sheet music". Python reads the
    bytes (it handles every path) and OpenCV only decodes them. Returns None on any failure, like imread.
    """
    try:
        data = np.fromfile(path, dtype=np.uint8)
    except OSError:
        return None
    if data.size == 0:
        return None
    return cv2.imdecode(data, flags)


# homr calls cv2.imread(path) on the temporary copy of the image; make that call Unicode-safe.
cv2.imread = imread_unicode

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
