import base64


def encode_image_to_base64(image_bytes: bytes) -> str:
    """Encode image bytes to base64 string."""
    return base64.b64encode(image_bytes).decode("utf-8")


def clean_alt_text(alt_text: str) -> str:
    """Clean and validate alt text."""
    text = alt_text.strip().replace("ß", "ss")
    if (text.startswith('"') and text.endswith('"')) or (
        text.startswith("'") and text.endswith("'")
    ):
        return text[1:-1].strip()
    return text
