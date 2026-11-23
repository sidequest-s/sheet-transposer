"""Pinned recognition models and their verification at startup.

The app runs homr on the CPU only, so exactly these three ONNX files are used on every
platform. They are fetched at build time by tools/fetch_models.py (the app itself has
no download code) and checked against the pinned SHA-256 values on every start.

Chain of trust: `zip_sha256` is the digest GitHub publishes for the release asset
(liebharc/homr, release "onnx_checkpoints"); `sha256` is the digest of the ONNX file
inside that archive.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path


class ModelError(RuntimeError):
    """A model file is missing or does not match its pinned hash."""


@dataclass(frozen=True)
class ModelFile:
    name: str
    zip_sha256: str
    sha256: str


MODELS: tuple[ModelFile, ...] = (
    ModelFile(
        "segnet_308-3296ccd40960f90ca6ab9c035cca945675d30a0f.onnx",
        zip_sha256="1d4277354a8397a6830ef1279232e6d989c2d254b7451525e53ff3d3754b1f70",
        sha256="6ed36640db4ef5d223098b6d5efe4eda97c66b24a2c72faab8a018c749003a8d",
    ),
    ModelFile(
        "encoder_pytorch_model_509-2293bba14bfea47d9d28411339362af15fce4c31.onnx",
        zip_sha256="d1c89a93a83a85a7a6980da624b60eb58c18ad453e7d72714b87d1265ea17d5b",
        sha256="ee5767286c60dc3d567fe72b6560e7285261ede1535b4215153c199ab3057559",
    ),
    ModelFile(
        "decoder_pytorch_model_509-2293bba14bfea47d9d28411339362af15fce4c31.onnx",
        zip_sha256="3875da31b68c8f4a8a0c875760a6476bf96a7b5bc25d3c020a05610c709dcf64",
        sha256="99a6ac39770616bc1a20d6c409bb85fbbe21ba47f972984f9ef834fb5741b96f",
    ),
)


def model_paths() -> dict[str, Path]:
    """Where homr loads its CPU models from, keyed by file name."""
    from homr.segmentation.config import segnet_path_onnx
    from homr.transformer.configs import default_config

    paths = [
        segnet_path_onnx,
        default_config.filepaths.encoder_path,
        default_config.filepaths.decoder_path,
    ]
    return {Path(p).name: Path(p) for p in paths}


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_models(
    paths: dict[str, Path] | None = None,
    models: tuple[ModelFile, ...] = MODELS,
) -> None:
    """Raise ModelError unless every pinned model exists and matches its hash."""
    paths = model_paths() if paths is None else paths
    problems = []
    for model in models:
        path = paths.get(model.name)
        if path is None or not path.is_file():
            problems.append(f"{model.name}: missing")
        elif sha256_of(path) != model.sha256:
            problems.append(f"{model.name}: hash mismatch (file was changed)")
    if problems:
        raise ModelError("Recognition models failed verification: " + "; ".join(problems))
