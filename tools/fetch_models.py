"""Build-time tool: download the pinned homr models and install them where homr loads them.

Usage:  python tools/fetch_models.py

Every archive must match the digest GitHub publishes for it, must contain exactly the
expected ONNX file (nothing else, no paths), and the extracted file must match its own
pinned hash. Anything else aborts without writing the model file.
"""

from __future__ import annotations

import hashlib
import io
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sheet_transposer.models import (  # noqa: E402
    MODELS,
    ModelError,
    ModelFile,
    model_paths,
    sha256_of,
)

RELEASE_URL = "https://github.com/liebharc/homr/releases/download/onnx_checkpoints/"
MAX_ARCHIVE_BYTES = 200 * 1024 * 1024
TIMEOUT_SECONDS = 120


def download(url: str) -> bytes:
    if not url.startswith("https://"):
        raise ModelError(f"refusing non-HTTPS download: {url}")
    with urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as response:
        data = response.read(MAX_ARCHIVE_BYTES + 1)
    if len(data) > MAX_ARCHIVE_BYTES:
        raise ModelError(f"archive too large: {url}")
    return data


def fetch(model: ModelFile, target: Path) -> None:
    """Download, verify and install one model file at `target`."""
    archive_name = model.name.removesuffix(".onnx") + ".zip"
    data = download(RELEASE_URL + archive_name)
    if hashlib.sha256(data).hexdigest() != model.zip_sha256:
        raise ModelError(f"archive hash mismatch for {archive_name}")

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
        if names != [model.name]:
            raise ModelError(f"unexpected archive contents for {archive_name}: {names}")
        content = archive.read(model.name)

    if hashlib.sha256(content).hexdigest() != model.sha256:
        raise ModelError(f"hash mismatch for {model.name}")

    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as handle:
        handle.write(content)
        temporary = Path(handle.name)
    temporary.replace(target)


def main() -> int:
    paths = model_paths()
    for model in MODELS:
        target = paths[model.name]
        if target.is_file() and sha256_of(target) == model.sha256:
            print(f"ok       {model.name}")
            continue
        print(f"fetching {model.name}")
        fetch(model, target)
        print(f"ok       {model.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
