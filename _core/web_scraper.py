import re
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup, FeatureNotFound, ParserRejectedMarkup, Tag

from .config import config
from .http_client import (
    ResponseTooLargeError,
    get_http_client,
    is_http_url,
    read_response_bytes,
)
from .logger import get_logger
from .models import ImageInfo

logger = get_logger(__name__)


# Remove tags and texts that are not useful for alt text generation.
# This is specific to pages from the Canton of Zurich.
# Adjust as needed based on the actual content structure.
TEXTS_TO_REMOVE = [
    "Bild im Vollbildmodus anzeigen",
    "Mehr erfahren",
    "Schliessen",
    "Auf dieser Seite",
    "Sie sind hier:",
    "Logo des Kantons Zürich",
    "Vorheriges Bild",
    "Nächstes Bild",
    "Ausgeblendete Navigationsebenen",
]
BLOCK_CONTAINER_TAGS = (
    "article",
    "aside",
    "div",
    "figure",
    "footer",
    "form",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "header",
    "li",
    "main",
    "nav",
    "ol",
    "p",
    "section",
    "table",
    "ul",
)
DEFAULT_MAX_HTML_BYTES = 5 * 1024 * 1024
DEFAULT_MAX_CONTEXT_CHARS = 2000


def _resolve_http_url(base_url: str, value: str | list[str] | None) -> str | None:
    """Resolve an HTML URL attribute to an absolute HTTP or HTTPS URL."""
    if isinstance(value, list):
        value = value[0] if value else None
    if not value or not value.strip():
        return None

    try:
        url = urljoin(base_url, value.strip())
    except ValueError:
        return None
    return url if is_http_url(url) else None


class WebScraper:
    """Web scraper for extracting images and context from web pages."""

    def __init__(self) -> None:
        self.http_client = get_http_client()

    def fetch_html(self, url: str) -> BeautifulSoup | None:
        """Fetch and parse HTML content from the given URL."""
        fetched = self._fetch_html(url)
        return fetched[0] if fetched is not None else None

    def _fetch_html(self, url: str) -> tuple[BeautifulSoup, str] | None:
        """Fetch bounded HTML and the document's URL after redirects."""
        if not is_http_url(url):
            logger.warning("Rejected invalid or unsupported page URL")
            return None

        max_bytes = config["requests"].get("max_html_bytes", DEFAULT_MAX_HTML_BYTES)
        try:
            with self.http_client.get(url, stream=True) as response:
                response.raise_for_status()
                content_type, _, _ = response.headers.get("Content-Type", "").partition(
                    ";"
                )
                if content_type.strip().lower() != "text/html":
                    logger.warning("Page server did not return HTML")
                    return None

                final_url = response.url or url
                if not is_http_url(final_url):
                    logger.warning("Page redirected to an invalid or unsupported URL")
                    return None

                html = read_response_bytes(response, max_bytes)

            return BeautifulSoup(html, "lxml"), final_url
        except ResponseTooLargeError:
            logger.warning("HTML response exceeded the %d-byte limit", max_bytes)
        except requests.exceptions.HTTPError as error:
            status = error.response.status_code if error.response is not None else None
            logger.warning("Page request returned HTTP status %s", status)
        except requests.exceptions.RequestException as error:
            logger.warning("Page request failed (%s)", type(error).__name__)
        except (FeatureNotFound, ParserRejectedMarkup) as error:
            logger.warning("HTML parsing failed (%s)", type(error).__name__)
        return None

    def is_supported_image(self, img_url: str) -> bool:
        """Check whether a remote image path has a supported extension."""
        if not is_http_url(img_url):
            return False
        path = urlparse(img_url).path.lower()
        return any(
            path.endswith(ext) for ext in config["images"]["supported_extensions"]
        )

    def extract_text_content(self, element: Tag | None) -> str:
        """Extract clean text content from an HTML element."""
        if not element:
            return ""
        # Get text and clean it up
        text = element.get_text(separator=" ", strip=True)
        # Remove excessive whitespace
        text = re.sub(r"\s+", " ", text)
        return text.strip()

    def extract_context_from_element(
        self, element: Tag | None, processed_elements: set[int]
    ) -> list[str]:
        """Helper function to extract context from a given element."""
        if not element or id(element) in processed_elements:
            return []

        processed_elements.add(id(element))
        context_texts = []
        min_length = config["html_parsing"]["minimal_text_length"]

        # Define element selectors in priority order
        selectors = (
            ("h1", "h2", "h3", "h4", "h5", "h6"),
            ("figcaption", "caption"),
            ("p", "div", "span"),
        )

        # Extract text from elements in priority order
        for selector_group in selectors:
            for elem in element.find_all(selector_group):
                if elem.name == "div" and elem.find(BLOCK_CONTAINER_TAGS) is not None:
                    continue
                text = self.extract_text_content(elem)
                if text and len(text) > min_length:
                    context_texts.append(text)

        return context_texts

    def find_context_elements(self, img_element: Tag) -> list[str]:
        """Find surrounding context elements for an image by traversing both upwards and downwards."""
        settings = config["html_parsing"]
        max_chars = settings.get("max_context_chars", DEFAULT_MAX_CONTEXT_CHARS)
        max_elements = settings["max_context_elements"]
        if max_chars <= 0 or max_elements <= 0:
            return []

        context_texts: list[str] = []
        processed_elements: set[int] = set()

        # Collect context from different sources
        self._collect_upward_context(
            img_element, context_texts, processed_elements, max_elements
        )
        self._collect_sibling_context(
            img_element, context_texts, processed_elements, max_elements
        )
        self._collect_descendant_context(
            img_element, context_texts, processed_elements, max_elements
        )

        cleaned = self._clean_context_texts(context_texts[:max_elements])
        return "\n".join(cleaned)[:max_chars].rstrip().splitlines()

    def _collect_upward_context(
        self,
        img_element: Tag,
        context_texts: list[str],
        processed_elements: set[int],
        max_elements: int,
    ) -> None:
        """Collect context by traversing upwards from the image element."""
        current = img_element.parent
        depth = 0

        while (
            current
            and depth < config["html_parsing"]["context_search_depth"]
            and len(context_texts) < max_elements
        ):
            upward_context = self.extract_context_from_element(
                current, processed_elements
            )
            context_texts.extend(upward_context)
            current = current.parent
            depth += 1

    def _collect_sibling_context(
        self,
        img_element: Tag,
        context_texts: list[str],
        processed_elements: set[int],
        max_elements: int,
    ) -> None:
        """Collect context from siblings of the image element."""
        if not img_element.parent or len(context_texts) >= max_elements:
            return

        for sibling in img_element.parent.children:
            if len(context_texts) >= max_elements:
                break
            if sibling is img_element or not isinstance(sibling, Tag):
                continue

            sibling_context = self.extract_context_from_element(
                sibling, processed_elements
            )
            context_texts.extend(sibling_context)

    def _collect_descendant_context(
        self,
        img_element: Tag,
        context_texts: list[str],
        processed_elements: set[int],
        max_elements: int,
    ) -> None:
        """Collect additional context from descendants if needed."""
        if not img_element.parent or len(context_texts) >= max_elements:
            return

        # Limit descendant search to immediate children to avoid performance issues
        for child in img_element.parent.find_all(recursive=False):
            if len(context_texts) >= max_elements:
                break

            if id(child) not in processed_elements:
                child_context = self.extract_context_from_element(
                    child, processed_elements
                )
                # Add only the first context item to prevent noise
                if child_context:
                    context_texts.append(child_context[0])

    def _clean_context_texts(self, context_texts: list[str]) -> list[str]:
        """Clean and deduplicate context texts."""
        # Remove unwanted texts
        cleaned_texts = []
        for text in context_texts:
            for tag in TEXTS_TO_REMOVE:
                text = text.replace(tag, "")
            # Remove source attribution "Quelle: ..."
            text = text.split("Quelle:")[0].strip()
            if text:
                cleaned_texts.append(text)

        # Remove duplicates while preserving order
        return list(dict.fromkeys(cleaned_texts))

    def extract_images(self, soup: BeautifulSoup, base_url: str) -> list[ImageInfo]:
        """Extract all supported images from the HTML with their context."""
        base_tag = soup.find("base", href=True)
        if isinstance(base_tag, Tag):
            base_url = _resolve_http_url(base_url, base_tag.get("href")) or base_url

        images = []
        for img in soup.find_all("img"):
            img_url = self._find_image_url(img, base_url)
            if img_url is None:
                continue

            alt_attr = img.get("alt")
            if isinstance(alt_attr, list):
                alt_attr = alt_attr[0] if alt_attr else ""

            context = "\n".join(self.find_context_elements(img))
            images.append(ImageInfo(url=img_url, alt_text=alt_attr, context=context))

        return images

    def _find_image_url(self, img: Tag, base_url: str) -> str | None:
        """Find the first supported URL from standard or lazy image attributes."""
        for attribute in ("src", "data-src"):
            url = _resolve_http_url(base_url, img.get(attribute))
            if url is not None and self.is_supported_image(url):
                return url
        return None

    def scrape_page(self, url: str) -> list[ImageInfo] | None:
        """Return the page's images, or None when the page cannot be scraped."""
        fetched = self._fetch_html(url)
        if fetched is None:
            return None
        soup, final_url = fetched
        return self.extract_images(soup, final_url)
