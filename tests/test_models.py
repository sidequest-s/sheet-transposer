"""Tests for model pinning, verification and the build-time fetch tool."""

import hashlib
import importlib.util
import io
import zipfile
from pathlib import Path

import pytest

from sheet_transposer import models
from sheet_transposer.models import MODELS, ModelError, ModelFile, model_paths, verify_models

TOOL = Path(__file__).parents[1] / "tools" / "fetch_models.py"


def load_fetch_tool():
    spec = importlib.util.spec_from_file_location("fetch_models", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def zipped(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


# --- pins match what homr loads in CPU mode ----------------------------------


def test_pins_are_exactly_the_cpu_models_homr_loads():
    paths = model_paths()
    assert set(paths) == {m.name for m in MODELS}
    assert all(name.endswith(".onnx") for name in paths)
    assert not any("fp16" in name for name in paths)


def test_pins_are_well_formed():
    for model in MODELS:
        assert len(model.sha256) == 64 and len(model.zip_sha256) == 64
        int(model.sha256, 16), int(model.zip_sha256, 16)


# --- verification at startup --------------------------------------------------


def test_verify_accepts_matching_files(tmp_path):
    data = b"model-bytes"
    model = ModelFile("m.onnx", "0" * 64, sha(data))
    (tmp_path / "m.onnx").write_bytes(data)
    verify_models({"m.onnx": tmp_path / "m.onnx"}, (model,))


def test_verify_rejects_tampered_file(tmp_path):
    model = ModelFile("m.onnx", "0" * 64, sha(b"original"))
    (tmp_path / "m.onnx").write_bytes(b"tampered")
    with pytest.raises(ModelError, match="m.onnx"):
        verify_models({"m.onnx": tmp_path / "m.onnx"}, (model,))


def test_verify_rejects_missing_file(tmp_path):
    model = ModelFile("m.onnx", "0" * 64, sha(b"x"))
    with pytest.raises(ModelError, match="missing"):
        verify_models({"m.onnx": tmp_path / "m.onnx"}, (model,))


def test_installed_models_are_verified():
    # Fails until `python tools/fetch_models.py` has been run in this environment.
    verify_models()


# --- build-time fetch tool (offline, with a fake download) --------------------


def fake_fetch(tool, monkeypatch, payload: bytes):
    monkeypatch.setattr(tool, "download", lambda url: payload)


def test_fetch_installs_verified_model(tmp_path, monkeypatch):
    tool = load_fetch_tool()
    onnx = b"onnx-bytes"
    archive = zipped({"m.onnx": onnx})
    model = ModelFile("m.onnx", sha(archive), sha(onnx))
    fake_fetch(tool, monkeypatch, archive)
    tool.fetch(model, tmp_path / "m.onnx")
    assert (tmp_path / "m.onnx").read_bytes() == onnx


def test_fetch_rejects_archive_with_wrong_hash(tmp_path, monkeypatch):
    tool = load_fetch_tool()
    archive = zipped({"m.onnx": b"x"})
    model = ModelFile("m.onnx", sha(b"other"), sha(b"x"))
    fake_fetch(tool, monkeypatch, archive)
    with pytest.raises(ModelError, match="archive"):
        tool.fetch(model, tmp_path / "m.onnx")
    assert not (tmp_path / "m.onnx").exists()


@pytest.mark.parametrize(
    "members",
    [
        {"m.onnx": b"x", "extra.py": b"print(1)"},
        {"../m.onnx": b"x"},
        {"sub/m.onnx": b"x"},
        {"other.onnx": b"x"},
    ],
)
def test_fetch_rejects_unexpected_archive_contents(tmp_path, monkeypatch, members):
    tool = load_fetch_tool()
    archive = zipped(members)
    model = ModelFile("m.onnx", sha(archive), sha(b"x"))
    fake_fetch(tool, monkeypatch, archive)
    with pytest.raises(ModelError):
        tool.fetch(model, tmp_path / "m.onnx")
    assert list(tmp_path.iterdir()) == []


def test_fetch_rejects_model_with_wrong_hash(tmp_path, monkeypatch):
    tool = load_fetch_tool()
    archive = zipped({"m.onnx": b"evil"})
    model = ModelFile("m.onnx", sha(archive), sha(b"good"))
    fake_fetch(tool, monkeypatch, archive)
    with pytest.raises(ModelError, match="m.onnx"):
        tool.fetch(model, tmp_path / "m.onnx")
    assert not (tmp_path / "m.onnx").exists()


def test_runtime_package_contains_no_download_code():
    source_dir = Path(models.__file__).parent
    for path in source_dir.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        for forbidden in ("urllib", "urlopen", "requests", "http.client"):
            assert forbidden not in text, f"{forbidden} in {path.name}"
        # `socket` appears only in the network kill-switch, which uses it to BLOCK connections.
        if path.name != "netguard.py":
            assert "socket" not in text, f"socket in {path.name}"


def test_the_kill_switch_only_blocks_and_never_connects():
    text = (Path(models.__file__).parent / "netguard.py").read_text(encoding="utf-8")
    assert "create_connection(" not in text and ".send(" not in text and ".recv(" not in text
