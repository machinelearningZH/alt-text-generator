from io import BytesIO
from random import Random

import pytest
from PIL import Image, PngImagePlugin

from _core.config import config
from _core.image_upload import (
    ImagePixelLimitError,
    ImagePreparationError,
    MultiPageTiffError,
    prepare_image,
)


@pytest.mark.parametrize("image_format", ["JPEG", "PNG", "WEBP", "GIF"])
def test_small_plain_image_keeps_its_original_bytes(image_format: str) -> None:
    with Image.new("RGB", (40, 20)) as image, BytesIO() as source:
        image.save(source, image_format)
        content = source.getvalue()

    prepared = prepare_image(content)

    assert prepared.content == content
    assert prepared.mime_type == "image/" + image_format.lower()


@pytest.mark.parametrize("image_format", ["GIF", "PNG", "WEBP"])
def test_animation_uses_only_the_first_frame(image_format: str) -> None:
    with (
        Image.new("RGB", (16, 8), "red") as first_frame,
        Image.new("RGB", (16, 8), "blue") as second_frame,
        BytesIO() as source,
    ):
        first_frame.save(
            source, image_format, save_all=True, append_images=[second_frame]
        )
        prepared = prepare_image(source.getvalue())

    with BytesIO(prepared.content) as output, Image.open(output) as image:
        assert getattr(image, "n_frames", 1) == 1
        assert image.size == (16, 8)
        with image.convert("RGB") as rgb:
            pixel = rgb.getpixel((8, 4))
            assert isinstance(pixel, tuple)
            red, green, blue = pixel
            assert red > 240
            assert green < 15
            assert blue < 15


def test_resize_caps_model_edge_and_preserves_transparency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(config["images"], "model_max_upload_edge", 32)
    with (
        Image.new("RGBA", (128, 64), (10, 120, 200, 128)) as image,
        BytesIO() as source,
    ):
        image.save(source, "PNG")
        prepared = prepare_image(source.getvalue())

    assert prepared.mime_type == "image/webp"
    with Image.open(BytesIO(prepared.content)) as resized:
        assert resized.size == (32, 16)
        assert resized.getchannel("A").getextrema() == (128, 128)


def test_model_byte_limit_applies_below_the_edge_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(config["images"], "model_max_upload_bytes", 1024)
    with (
        Image.frombytes(
            "RGB", (128, 128), Random(42).randbytes(128 * 128 * 3)
        ) as image,
        BytesIO() as source,
    ):
        image.save(source, "PNG")
        prepared = prepare_image(source.getvalue())

    assert len(prepared.content) <= 1024
    with Image.open(BytesIO(prepared.content)) as resized:
        assert resized.width == resized.height
        assert 1 < resized.width < 128


def test_image_input_limits_apply_before_resizing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with Image.new("RGB", (100, 100)) as image, BytesIO() as source:
        image.save(source, "PNG")
        content = source.getvalue()

    monkeypatch.setitem(config["images"], "max_upload_pixels", 9999)
    with pytest.raises(ImagePixelLimitError, match="pixel limit"):
        prepare_image(content)

    monkeypatch.setitem(config["images"], "max_download_bytes", len(content) - 1)
    with pytest.raises(ImagePreparationError, match="byte limit"):
        prepare_image(content)


@pytest.mark.parametrize("content", [b"", b"\x89PNG\r\n\x1a\n", b"invalid image data"])
def test_malformed_image_has_a_safe_error(content: bytes) -> None:
    with pytest.raises(
        ImagePreparationError, match="^Image could not be decoded or prepared$"
    ):
        prepare_image(content)


def test_single_page_tiff_preserves_16_bit_grayscale_tones() -> None:
    with (
        Image.new("I;16", (16, 8), 16384) as image,
        Image.new("I;16", (8, 8), 49152) as light_patch,
        BytesIO() as source,
    ):
        image.paste(light_patch, (8, 0))
        image.save(source, "TIFF")
        prepared = prepare_image(source.getvalue())

    assert prepared.mime_type == "image/webp"
    with Image.open(BytesIO(prepared.content)) as resized:
        assert resized.size == (16, 8)
        grayscale = resized.convert("L")
        dark_pixel = grayscale.getpixel((4, 4))
        light_pixel = grayscale.getpixel((12, 4))
        assert isinstance(dark_pixel, int)
        assert isinstance(light_pixel, int)
        assert 60 <= dark_pixel <= 70
        assert 185 <= light_pixel <= 200


def test_multi_page_tiff_is_rejected() -> None:
    with (
        Image.new("RGB", (16, 16), "red") as first_page,
        Image.new("RGB", (16, 16), "blue") as second_page,
        BytesIO() as source,
    ):
        first_page.save(source, "TIFF", save_all=True, append_images=[second_page])
        with pytest.raises(MultiPageTiffError, match="multiple pages"):
            prepare_image(source.getvalue())


def test_jpeg_orientation_is_applied_and_metadata_removed() -> None:
    with Image.new("RGB", (40, 20), (10, 120, 200)) as image, BytesIO() as source:
        exif = Image.Exif()
        exif[274] = 6  # Rotate 90 degrees clockwise.
        exif[271] = "Sample camera"
        image.save(source, "JPEG", exif=exif)
        prepared = prepare_image(source.getvalue())

    assert prepared.mime_type == "image/webp"
    with Image.open(BytesIO(prepared.content)) as oriented:
        assert oriented.size == (20, 40)
        assert not oriented.getexif()
        assert "exif" not in oriented.info


def test_png_text_metadata_is_removed() -> None:
    with Image.new("RGB", (20, 20)) as image, BytesIO() as source:
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("Comment", "sample note")
        image.save(source, "PNG", pnginfo=metadata)
        prepared = prepare_image(source.getvalue())

    assert prepared.mime_type == "image/webp"
    with Image.open(BytesIO(prepared.content)) as output:
        assert "Comment" not in output.info
