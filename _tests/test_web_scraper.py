from io import BytesIO
from unittest.mock import Mock, patch

import pytest
import requests
from bs4 import BeautifulSoup

from _core.config import config
from _core.models import ImageInfo
from _core.web_scraper import WebScraper


def test_scrape_page_resolves_redirect_and_base_and_preserves_alt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scraper = WebScraper()
    requested_url = "https://example.test/start"
    response = requests.Response()
    response.url = "https://example.test/redirected/page.html"
    response.status_code = 200
    response.headers["Content-Type"] = "TEXT/HTML; charset=utf-8"
    body = b"""
      <base href="../assets/">
      <img src="image.JPG?size=large#preview">
      <img src="file:///placeholder.jpg" data-src="lazy.png" alt="">
      <img src="unsupported.svg">
      <img src="file:///local.jpg">
      <img src="another.webp" alt=" A robot on a stage ">
    """
    transport = Mock(spec=["get"])
    transport.get.return_value = response
    monkeypatch.setattr(scraper, "http_client", transport)

    with (
        BytesIO(body) as source,
        patch.object(response, "close", wraps=response.close) as close,
    ):
        response.raw = source
        images = scraper.scrape_page(requested_url)
        close.assert_called_once_with()

    assert images is not None
    assert [(image.url, image.alt_text) for image in images] == [
        ("https://example.test/assets/image.JPG?size=large#preview", None),
        ("https://example.test/assets/lazy.png", ""),
        ("https://example.test/assets/another.webp", "A robot on a stage"),
    ]
    transport.get.assert_called_once_with(requested_url, stream=True)


@pytest.mark.parametrize(
    ("status", "content_type", "body", "expected"),
    [
        (200, "text/html", b"<p>No images.</p>", []),
        (200, "text/html", b"<p>Body over the byte limit.</p>", None),
        (200, "text/html-other", b"<img src='image.png'>", None),
        (404, "text/html", b"<img src='image.png'>", None),
    ],
)
def test_scrape_page_distinguishes_empty_page_and_failed_fetch(
    monkeypatch: pytest.MonkeyPatch,
    status: int,
    content_type: str,
    body: bytes,
    expected: list[ImageInfo] | None,
) -> None:
    scraper = WebScraper()
    monkeypatch.setitem(config["requests"], "max_html_bytes", 24)
    response = requests.Response()
    response.url = "https://example.test/"
    response.status_code = status
    response.headers["Content-Type"] = content_type
    monkeypatch.setattr(scraper.http_client, "get", Mock(return_value=response))

    with (
        BytesIO(body) as source,
        patch.object(response, "close", wraps=response.close) as close,
    ):
        response.raw = source
        assert scraper.scrape_page(response.url) == expected
        close.assert_called_once_with()


def test_scrape_page_does_not_fetch_unsupported_urls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scraper = WebScraper()
    transport = Mock(spec=["get"])
    monkeypatch.setattr(scraper, "http_client", transport)

    assert scraper.scrape_page("file:///sample.html") is None
    assert scraper.scrape_page("https://[not-a-host/sample.html") is None
    transport.get.assert_not_called()


def extract_context(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    (image,) = WebScraper().extract_images(soup, "https://example.test/")
    return image.context


def test_image_context_keeps_nearby_content_and_removes_boilerplate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(config["html_parsing"], "minimal_text_length", 5)
    context = extract_context(
        """
        <article>
          <header><h1>Brücken am Zürichsee</h1></header>
          <section>
            <div>
              <p>Umleitung während der Bauarbeiten.</p>
              <figure>
                <img src="bridge.jpg">
                <figcaption>Holzsteg am   See. Quelle: Bauamt</figcaption>
              </figure>
              <div>Zugang über den Uferweg.</div>
              <p>Holzsteg am See.</p>
              <p>Mehr erfahren Zugang über den Uferweg.</p>
              <p>Hinweis: <em>Treppen am südlichen Ende.</em></p>
              <span>Kein Winterdienst.</span>
              <p>Karte</p>
              <table><caption>Öffnungszeiten des Stegs</caption></table>
            </div>
          </section>
        </article>
        """
    )

    lines = context.splitlines()
    assert set(lines) == {
        "Brücken am Zürichsee",
        "Holzsteg am See.",
        "Öffnungszeiten des Stegs",
        "Umleitung während der Bauarbeiten.",
        "Zugang über den Uferweg.",
        "Hinweis: Treppen am südlichen Ende.",
        "Kein Winterdienst.",
    }
    assert len(lines) == len(set(lines))


@pytest.mark.parametrize(
    ("setting", "limit", "expected"),
    [
        ("max_context_elements", 2, "Blick vom Ufer.\nBrücke über die Limmat"),
        ("max_context_chars", 24, "Blick vom Ufer.\nBrücke ü"),
        ("context_search_depth", 1, "Blick vom Ufer."),
    ],
)
def test_image_context_applies_limits_to_the_returned_text(
    monkeypatch: pytest.MonkeyPatch, setting: str, limit: int, expected: str
) -> None:
    monkeypatch.setitem(config["html_parsing"], setting, limit)

    assert (
        extract_context(
            """
        <article>
          <h1>Brücke über die Limmat</h1>
          <p>Der Fussweg führt zum Bahnhof.</p>
          <figure>
            <img src="bridge.jpg">
            <figcaption>Blick vom Ufer.</figcaption>
          </figure>
        </article>
        """
        )
        == expected
    )


def test_image_without_nearby_text_has_empty_context() -> None:
    assert extract_context('<figure><img src="bridge.jpg"></figure>') == ""
