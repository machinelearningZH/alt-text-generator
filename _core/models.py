from dataclasses import dataclass


def describe_alt_status(alt_text: str | None) -> str:
    """Describe whether the original alt attribute is missing, empty, or set."""
    if alt_text is None:
        return "Fehlt"
    if alt_text == "":
        return 'Leer (alt="")'
    return "Vorhanden"


@dataclass
class ImageInfo:
    """Store image information with a nullable original alt attribute."""

    url: str
    alt_text: str | None = None
    context: str = ""
    suggested_alt_text: str = ""

    def __post_init__(self) -> None:
        """Trim fields and preserve the distinction between missing and empty alt text."""
        self.url = self.url.strip()
        if self.alt_text is not None:
            self.alt_text = self.alt_text.strip()
        self.context = self.context.strip()
        self.suggested_alt_text = self.suggested_alt_text.strip()
