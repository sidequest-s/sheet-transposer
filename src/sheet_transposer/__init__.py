"""sheet-transposer: screenshot of sheet music in, transposed sheet out."""

import os

__version__ = "0.1.0.dev0"

# This program sends nothing anywhere. onnxruntime (used by the recognizer) ships Microsoft
# telemetry code that is on by default and writes a session file into the temp folder at import.
# The switch must be set before onnxruntime is imported, so it lives here, in the package that
# every entry point imports first. (omr.py also calls the library's own disable function.)
os.environ["ORT_DISABLE_TELEMETRY"] = "1"
