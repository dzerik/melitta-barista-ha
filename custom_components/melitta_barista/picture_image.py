"""Model-gated preparation of JPEG lock-screen pictures. Run encoding off the event loop."""
from __future__ import annotations

from io import BytesIO
from typing import Any

from PIL import Image, ImageOps

from .coffee_platform.domain import PictureSpec
from .const import FeatureFlags

MAX_SOURCE = 12 * 1024 * 1024
MIN_BYTES = 2533
MAX_BYTES = 65536
TARGET_BYTES = 55 * 1024


class PictureError(ValueError):
    """Stable error code for a failed picture operation."""


def picture_spec(client: Any) -> PictureSpec | None:
    """Only enable displays with matching identity and feature evidence."""
    spec = getattr(getattr(client, "capabilities", None), "picture", None)
    if not isinstance(spec, PictureSpec):
        return None
    flags = getattr(client, "features", None)
    if flags is None:
        return None if spec.require_flag else spec
    return spec if flags & FeatureFlags.IMAGE_TRANSFER else None


def picture_descriptor(client: Any) -> dict[str, int | bool] | None:
    """Expose visible dimensions without publishing BLE register addresses."""
    spec = picture_spec(client)
    if not spec:
        return None
    return {"width": spec.width, "height": spec.height, "toggle": spec.toggle is not None,
            "transpose": spec.transpose, "legacy": spec.legacy}


def _fit(source: bytes, canvas: Image.Image) -> None:
    if not 0 < len(source) <= MAX_SOURCE:
        raise PictureError("invalid_image")
    try:
        with Image.open(BytesIO(source), formats=("JPEG", "PNG", "WEBP")) as img:
            if max(img.size) > 8192 or img.width * img.height > 20_000_000 or getattr(img, "is_animated", False):
                raise PictureError("invalid_image")
            img.draft("RGB", canvas.size)
            frame = ImageOps.exif_transpose(img)
            frame.thumbnail(canvas.size, Image.Resampling.LANCZOS)
            rgba = frame.convert("RGBA")
            canvas.paste(rgba, ((canvas.width - rgba.width) // 2, (canvas.height - rgba.height) // 2), rgba)
    except PictureError:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as err:
        raise PictureError("invalid_image") from err


def encode_picture(source: bytes | None, spec: PictureSpec) -> bytes:
    """Fit a single image, strip metadata and choose a JPEG within the display limits.

    An explicit clear replaces the picture with black. Never treat invalid
    image data as a request to erase the existing picture.
    """
    if source is None and spec.legacy:
        return b"\x00"
    image = Image.new("RGB", (spec.width, spec.height), "black")
    if source is not None:
        _fit(source, image)
    if spec.transpose:
        image = image.transpose(Image.Transpose.TRANSPOSE)
    low, high = 10, 100
    fixed = source is None or spec.legacy
    quality = 30 if fixed else high
    best = None
    while low <= high:
        out = BytesIO()
        image.save(out, format="JPEG", quality=quality, subsampling=2)
        data = out.getvalue()
        if MIN_BYTES <= len(data) <= MAX_BYTES:
            delta = abs(len(data) - TARGET_BYTES)
            if best is None or delta < abs(len(best) - TARGET_BYTES):
                best = data
            if fixed or delta <= TARGET_BYTES * 0.05:
                break
        if len(data) > TARGET_BYTES:
            high = quality - 1
        else:
            low = quality + 1
        quality = (low + high) // 2
    if best is None:
        raise PictureError("invalid_image")
    return best
