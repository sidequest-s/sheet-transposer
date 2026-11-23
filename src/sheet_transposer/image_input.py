"""Input validation: only PNG and JPEG are opened, then re-encoded as a clean PNG.

The recognizer never sees the user's file directly: it gets a freshly written PNG
without metadata. Only the PNG and JPEG decoders of Pillow are ever used, which keeps
the attack surface small (most image library vulnerabilities are in other formats).
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

MAX_PIXELS = 40_000_000
MAX_FILE_BYTES = 50 * 1024 * 1024
# Pillow's own decompression-bomb guard, aligned with our limit (defense in depth).
Image.MAX_IMAGE_PIXELS = MAX_PIXELS

_SIGNATURES = {b"\x89PNG\r\n\x1a\n": "PNG", b"\xff\xd8\xff": "JPEG"}
UNSUPPORTED_HINT = (
    "Only PNG and JPG images are supported. "
    "Please save the image as PNG (for example in Paint) and open that file."
)


class InputImageError(ValueError):
    """The file cannot be used as input; the message is meant for the user."""


def prepare_image(
    source: Path,
    workdir: Path,
    crop: tuple[int, int, int, int] | None = None,
) -> Path:
    """Validate `source`, optionally crop (left, top, right, bottom), save as PNG in `workdir`."""
    try:
        if source.stat().st_size > MAX_FILE_BYTES:
            raise InputImageError("The image file is too large (more than 50 MB).")
        with open(source, "rb") as handle:
            head = handle.read(8)
    except OSError as error:
        raise InputImageError(f"The file could not be opened: {error.strerror}") from error

    image_format = next((fmt for sig, fmt in _SIGNATURES.items() if head.startswith(sig)), None)
    if image_format is None:
        raise InputImageError(UNSUPPORTED_HINT)

    try:
        with Image.open(source, formats=[image_format]) as image:
            width, height = image.size
            if width * height > MAX_PIXELS:
                raise InputImageError("The image is too large (more than 40 megapixels).")
            image.load()
            clean = _to_rgb(image)
    except InputImageError:
        raise
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
        raise InputImageError("The image could not be read (damaged or unsupported).") from error

    if crop is not None:
        left, top, right, bottom = crop
        if not (0 <= left < right <= clean.width and 0 <= top < bottom <= clean.height):
            raise InputImageError("The selected area lies outside the image.")
        clean = clean.crop(crop)

    workdir.mkdir(parents=True, exist_ok=True)
    target = workdir / "input.png"
    clean.save(target, "PNG")  # no metadata is carried over
    return target


def _to_rgb(image: Image.Image) -> Image.Image:
    """RGB copy; transparent areas become white."""
    has_alpha = image.mode in ("RGBA", "LA") or (
        image.mode == "P" and "transparency" in image.info
    )
    if has_alpha:
        rgba = image.convert("RGBA")
        background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        return Image.alpha_composite(background, rgba).convert("RGB")
    return image.convert("RGB")
