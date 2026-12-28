"""Cross-model and encoding checks for lock-screen pictures."""
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image

from custom_components.melitta_barista.brands import get_profile
from custom_components.melitta_barista.const import FeatureFlags
from custom_components.melitta_barista.picture_image import (
    PictureError, encode_picture, picture_spec, picture_descriptor,
)


def machine(prefix, flag=None):
    brand = get_profile("nivona")
    return SimpleNamespace(
        brand=brand, features=flag,
        capabilities=brand.capabilities_for_model(prefix + "00000000000000-----"),
    )


def photo(width=800, height=480):
    canvas = Image.new("RGB", (width, height), "red")
    canvas.paste("blue", (width // 2, 0, width, height))
    data = BytesIO()
    canvas.save(data, "PNG")
    return data.getvalue()


@pytest.mark.parametrize("model", ["9101", "9103", "960", "965", "970"])
def test_profile_orientation_and_display(model):
    client = machine(model)
    spec = picture_spec(client)
    sideways = model in ("960", "965", "970")
    width = 854 if sideways else 800
    assert (spec.width, spec.height, spec.transpose) == (width, 480, sideways)
    assert picture_descriptor(client)["toggle"] is (not sideways)
    for data in (photo(width), None):
        result = encode_picture(data, spec)
        assert 2533 <= len(result) <= 65536
        with Image.open(BytesIO(result)) as jpeg:
            assert jpeg.format == "JPEG"
            assert jpeg.size == ((480, 854) if sideways else (800, 480))
            if data:
                assert jpeg.getpixel((16, 16))[0] > 220
                assert jpeg.getpixel((16, 730) if sideways else (730, 16))[2] > 220


def test_picture_requires_known_model_and_legacy_support():
    for prefix in ("920", "930"):
        assert picture_spec(machine(prefix)) is None
        assert picture_spec(machine(prefix, FeatureFlags.IMAGE_TRANSFER)).transpose
    assert picture_spec(machine("8101", FeatureFlags.IMAGE_TRANSFER)) is None
    assert picture_spec(machine("9101", FeatureFlags(0))) is None
    assert picture_spec(machine("9101")) is not None
    assert picture_spec(machine("9999")) is None


def test_invalid_or_too_large_image_rejected():
    spec = picture_spec(machine("9101"))
    for data in (b"", b"not an image", b"x" * (12 * 1024 * 1024 + 1), photo(10000, 1)):
        with pytest.raises(PictureError):
            encode_picture(data, spec)


def test_transparent_and_small_images_stay_centered_and_private():
    frame = Image.new("RGBA", (60, 40), (255, 0, 0, 255))
    frame.paste((0, 255, 0, 0), (0, 0, 28, 40))
    raw = BytesIO()
    exif = Image.Exif()
    exif[270] = "private caption"
    frame.save(raw, "PNG", exif=exif)
    jpeg = encode_picture(raw.getvalue(), picture_spec(machine("9101")))
    assert b"private caption" not in jpeg
    with Image.open(BytesIO(jpeg)) as image:
        assert image.getpixel((415, 240))[0] > 230
        for position in ((383, 240), (455, 240), (415, 180)):
            assert max(image.getpixel(position)) < 20


def test_exif_orientation_is_applied_before_fit():
    frame = Image.new("RGB", (160, 80), "red")
    frame.paste("blue", (80, 0, 160, 80))
    exif = Image.Exif()
    exif[274] = 6
    raw = BytesIO()
    frame.save(raw, "JPEG", exif=exif)
    encoded = encode_picture(raw.getvalue(), picture_spec(machine("9101")))
    with Image.open(BytesIO(encoded)) as image:
        assert image.getpixel((400, 180))[0] > 220
        assert image.getpixel((400, 300))[2] > 220
        assert 274 not in image.getexif()


def test_large_high_detail_picture_is_reencoded_to_target():
    from random import Random

    frame = Image.frombytes("RGB", (800, 480), Random(99).randbytes(800 * 480 * 3))
    raw = BytesIO()
    frame.save(raw, "PNG")
    encoded = encode_picture(raw.getvalue(), picture_spec(machine("9101")))
    assert len(encoded) == pytest.approx(55 * 1024, rel=0.05)


def test_animation_is_not_a_supported_source():
    raw = BytesIO()
    Image.new("RGB", (50, 50), "red").save(
        raw, "PNG", save_all=True, append_images=[Image.new("RGB", (50, 50), "green")],
    )
    with pytest.raises(PictureError):
        encode_picture(raw.getvalue(), picture_spec(machine("9101")))
