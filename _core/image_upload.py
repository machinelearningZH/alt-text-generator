"""Validate and prepare images for preview and model inference."""

from dataclasses import dataclass
from io import BytesIO
from struct import error as StructError

from PIL import Image, ImageOps

from .config import config

MIME_TYPES = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
    "GIF": "image/gif",
}
INPUT_FORMATS = (*MIME_TYPES, "TIFF")
STRUCTURAL_METADATA = frozenset(
    {
        "adobe",
        "adobe_transform",
        "background",
        "dpi",
        "duration",
        "jfif",
        "jfif_density",
        "jfif_unit",
        "jfif_version",
        "loop",
        "progression",
        "progressive",
        "timestamp",
        "transparency",
        "version",
    }
)


class ImagePreparationError(ValueError):
    """The input cannot be prepared as a supported model image."""


class ImagePixelLimitError(ImagePreparationError):
    """The image dimensions exceed the decoded pixel limit."""


class MultiPageTiffError(ImagePreparationError):
    """The TIFF contains multiple pages."""


@dataclass(frozen=True, slots=True)
class PreparedImage:
    """Encoded image bytes and their media type."""

    content: bytes
    mime_type: str


def prepare_image(content: bytes) -> PreparedImage:
    """Decode a supported image and fit it to the model's input budget.

    Animated PNG, WebP, and GIF inputs are represented by their first frame.

    Raises:
        ImagePreparationError: The image cannot be read or prepared within the limits.
        ImagePixelLimitError: The image exceeds the decoded pixel limit.
        MultiPageTiffError: The TIFF contains multiple pages.
    """
    settings = config["images"]
    if len(content) > settings["max_download_bytes"]:
        raise ImagePreparationError("Image exceeds the input byte limit")

    max_pixels = settings["max_upload_pixels"]
    max_edge = settings["model_max_upload_edge"]
    max_bytes = settings["model_max_upload_bytes"]
    try:
        with (
            BytesIO(content) as source,
            Image.open(source, formats=INPUT_FORMATS) as image,
        ):
            if image.width * image.height > max_pixels:
                raise ImagePixelLimitError("Image exceeds the decoded pixel limit")

            animated = getattr(image, "is_animated", False)
            if image.format == "TIFF" and animated:
                raise MultiPageTiffError("TIFF contains multiple pages")

            mime_type = MIME_TYPES.get(image.format or "")
            if (
                mime_type
                and not animated
                and max(image.size) <= max_edge
                and len(content) <= max_bytes
            ):
                image.load()
                if image.info.keys() <= STRUCTURAL_METADATA and not image.getexif():
                    return PreparedImage(content, mime_type)

            # Apply downsampling before EXIF orientation so JPEG can resize during decoding.
            image.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
            ImageOps.exif_transpose(image, in_place=True)

            if image.mode.startswith("I;16"):
                # Preserve the intensity range when converting a 16-bit grayscale scan.
                with (
                    image.convert("I") as integer,
                    integer.point(lambda sample: sample / 257) as scaled,
                    scaled.convert("L") as grayscale,
                ):
                    return _encode_webp(grayscale, max_bytes)

            return _encode_webp(image, max_bytes)
    except ImagePreparationError:
        raise
    except Image.DecompressionBombError as error:
        raise ImagePixelLimitError("Image exceeds the decoded pixel limit") from error
    except (
        EOFError,
        IndexError,
        KeyError,
        OSError,
        OverflowError,
        StructError,
        SyntaxError,
        TypeError,
        ValueError,
    ) as error:
        raise ImagePreparationError("Image could not be decoded or prepared") from error


def _encode_webp(image: Image.Image, max_bytes: int) -> PreparedImage:
    """Encode a still image without metadata, reducing dimensions as needed."""
    while True:
        with BytesIO() as output:
            image.save(output, "WEBP", quality=85, exif=b"", icc_profile=b"", xmp=b"")
            if output.tell() <= max_bytes:
                return PreparedImage(output.getvalue(), MIME_TYPES["WEBP"])

        longest_edge = max(image.size)
        if longest_edge == 1:
            raise ImagePreparationError("Image cannot fit the model byte limit")
        reduced_edge = longest_edge * 3 // 4
        image.thumbnail((reduced_edge, reduced_edge), Image.Resampling.LANCZOS)
