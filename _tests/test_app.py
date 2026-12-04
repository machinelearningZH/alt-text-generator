from io import BytesIO
from pathlib import Path

import pytest
import streamlit as st
from PIL import Image
from streamlit.proto.Common_pb2 import FileURLs
from streamlit.runtime.uploaded_file_manager import UploadedFile, UploadedFileRec
from streamlit.testing.v1 import AppTest

from _core.config import config
from _core.image_upload import PreparedImage
from _core.llm_processing import AltTextGenerator
from _core.models import ImageInfo
from _core.web_scraper import WebScraper

APP = Path(__file__).resolve().parents[1] / "main.py"
PAGE_URL = "https://example.test/gallery/"


def analyze_page(app: AppTest, url: str = PAGE_URL) -> AppTest:
    app.text_input[0].set_value(url)
    next(
        button for button in app.button if "Webseite analysieren" in button.label
    ).click()
    return app.run()


@pytest.fixture(autouse=True)
def fake_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(AltTextGenerator, "__init__", lambda self: None)


@pytest.mark.parametrize("images", [None, []], ids=["fetch-failed", "no-images"])
def test_website_failed_or_empty_analysis_clears_previous_results(
    monkeypatch: pytest.MonkeyPatch, images: list[ImageInfo] | None
) -> None:
    def scrape(self: WebScraper, url: str) -> list[ImageInfo] | None:
        if url == PAGE_URL:
            return [ImageInfo(f"{url}bridge.png")]
        return images

    monkeypatch.setattr(WebScraper, "scrape_page", scrape)
    monkeypatch.setattr(
        AltTextGenerator, "generate_alt_text", lambda self, image: "Holzsteg am See"
    )
    app = analyze_page(AppTest.from_file(str(APP)).run())
    assert any(message.value == "Holzsteg am See" for message in app.success)
    assert app.get("download_button")

    analyze_page(app, "https://example.test/next/")

    assert not app.exception
    if images is None:
        assert any("HTML-Inhalt" in error.value for error in app.error)
        assert not app.warning
    else:
        assert any(
            "Keine unterstützten Bilder" in warning.value for warning in app.warning
        )
        assert not app.error
    assert not app.success
    assert not app.get("download_button")
    assert not app.get("progress")


def test_website_bounds_generation_and_shows_failures_and_alt_attributes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(config["ui"], "max_page_images", 2)
    images = [
        ImageInfo(f"{PAGE_URL}decorative.png", ""),
        ImageInfo(f"{PAGE_URL}missing.png", None),
        ImageInfo(f"{PAGE_URL}extra.png", "A third image"),
    ]
    monkeypatch.setattr(WebScraper, "scrape_page", lambda self, url: images)
    calls: list[str] = []

    def generate(self: AltTextGenerator, image: ImageInfo) -> None:
        calls.append(image.url)

    monkeypatch.setattr(AltTextGenerator, "generate_alt_text", generate)

    app = analyze_page(AppTest.from_file(str(APP)).run())

    assert not app.exception
    assert sorted(calls) == [images[0].url, images[1].url]
    assert any("Für keines der 2" in error.value for error in app.error)
    assert any("alt-Attribut fehlt" in warning.value for warning in app.warning)
    assert any('alt=""' in warning.value for warning in app.warning)
    assert any("3 Bilder gefunden" in warning.value for warning in app.warning)
    assert app.get("download_button")


def test_upload_draft_tracks_submitted_context_and_clears_on_new_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def make_upload(file_id: str, color: str) -> UploadedFile:
        with BytesIO() as buffer, Image.new("RGB", (4, 4), color) as image:
            image.save(buffer, "PNG")
            content = buffer.getvalue()
        return UploadedFile(
            UploadedFileRec(file_id, "photo.png", "image/png", content), FileURLs()
        )

    uploaded = make_upload("first", "red")
    monkeypatch.setattr(st, "file_uploader", lambda *args, **kwargs: uploaded)
    monkeypatch.setattr(st, "image", lambda *args, **kwargs: None)
    submitted: list[tuple[bytes, str]] = []

    def generate(self: AltTextGenerator, image: PreparedImage, *, context: str) -> str:
        submitted.append((image.content, context))
        return f"Entwurf für {context}"

    monkeypatch.setattr(AltTextGenerator, "generate_alt_text_for_image", generate)

    app = AppTest.from_file(str(APP)).run()
    app.text_area[0].set_value("Alter Kontext")
    app.button(key="generate_upload").click().run()
    assert [message.value for message in app.success] == ["Entwurf für Alter Kontext"]
    assert submitted == [(uploaded.getvalue(), "Alter Kontext")]

    app.text_area[0].set_value("Neuer Kontext").run()
    assert any("Kontext wurde geändert" in message.value for message in app.info)
    assert any(message.value == "Alter Kontext" for message in app.text)
    assert [message.value for message in app.success] == ["Entwurf für Alter Kontext"]
    assert len(submitted) == 1

    app.button(key="regen_upload").click().run()
    assert [message.value for message in app.success] == ["Entwurf für Neuer Kontext"]
    assert not app.info
    assert submitted[-1] == (uploaded.getvalue(), "Neuer Kontext")

    uploaded = make_upload("second", "green")
    app.run()
    assert not app.exception
    assert not app.success
    assert all(message.value != "Neuer Kontext" for message in app.text)
    assert len(submitted) == 2


def test_tiff_upload_uses_the_same_resized_image_for_preview_and_generation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(config["images"], "model_max_upload_edge", 8)
    with BytesIO() as buffer, Image.new("RGB", (32, 16)) as source:
        source.save(buffer, "TIFF")
        uploaded = UploadedFile(
            UploadedFileRec("tiff", "photo.tiff", "image/tiff", buffer.getvalue()),
            FileURLs(),
        )
    monkeypatch.setattr(st, "file_uploader", lambda *args, **kwargs: uploaded)
    previews: list[bytes] = []
    submitted: list[PreparedImage] = []
    monkeypatch.setattr(st, "image", lambda content, **kwargs: previews.append(content))

    def generate(self: AltTextGenerator, image: PreparedImage, *, context: str) -> str:
        submitted.append(image)
        return "Beschreibung des TIFF-Bildes"

    monkeypatch.setattr(AltTextGenerator, "generate_alt_text_for_image", generate)
    app = AppTest.from_file(str(APP)).run()
    app.button(key="generate_upload").click().run()

    assert not app.exception
    [prepared] = submitted
    assert previews
    assert all(preview == prepared.content for preview in previews)
    assert prepared.mime_type == "image/webp"
    with BytesIO(prepared.content) as buffer, Image.open(buffer) as image:
        assert image.format == "WEBP"
        assert image.size == (8, 4)
