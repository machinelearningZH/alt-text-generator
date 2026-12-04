import sys
from pathlib import Path
from threading import Event
from typing import Never

import pytest
from openpyxl import load_workbook

from _cli import cli
from _core import cli_processor
from _core.cli_processor import BatchProcessor
from _core.models import ImageInfo


@pytest.mark.parametrize("failure_on_startup", [False, True])
def test_cli_keeps_exception_details_out_of_console_output(
    failure_on_startup: bool,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    marker = "synthetic private failure detail"

    class FailingProcessor:
        def __init__(self) -> None:
            if failure_on_startup:
                raise ValueError(marker)

        def process_single_image(
            self, image_path_or_url: str, context: str, alt_text: str | None
        ) -> Never:
            raise RuntimeError(marker)

    monkeypatch.setattr(cli, "BatchProcessor", FailingProcessor)
    monkeypatch.setattr(sys, "argv", ["generate-alt-text-cli", "single", "image.png"])
    with pytest.raises(SystemExit) as exit_info:
        cli.main()

    assert exit_info.value.code == 1
    captured = capsys.readouterr()
    assert marker not in captured.out
    assert marker not in captured.err


def test_parallel_batch_keeps_input_order_when_second_result_finishes_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first_url = "https://example.test/first.png"
    second_url = "https://example.test/second.png"
    second_reported = Event()
    progress = []

    class Generator:
        def generate_alt_text(self, image: ImageInfo) -> str:
            if image.url == first_url:
                assert second_reported.wait(5), "Second image did not complete"
            return "Ein Bild"

    def on_progress(url: str, success: bool, alt_text: str | None) -> None:
        progress.append((url, success, alt_text))
        if url == second_url:
            second_reported.set()

    monkeypatch.setattr(cli_processor, "AltTextGenerator", Generator)
    results = BatchProcessor().process_url_list(
        [first_url, second_url], max_workers=2, progress_callback=on_progress
    )

    assert progress == [(second_url, True, "Ein Bild"), (first_url, True, "Ein Bild")]
    assert [result["url"] for result in results] == [first_url, second_url]


def test_single_passes_local_image_bytes_context_and_existing_alt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    image_path = tmp_path / "Weg am See.png"
    image_bytes = b"example image"
    image_path.write_bytes(image_bytes)

    class Generator:
        def generate_alt_text_from_bytes(
            self, content: bytes, *, context: str, current_alt: str | None
        ) -> str:
            assert content == image_bytes
            assert context == "Wanderroute am See"
            assert current_alt == "Ein Holzsteg"
            return "Holzsteg am See"

    monkeypatch.setattr(cli_processor, "AltTextGenerator", Generator)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "generate-alt-text-cli",
            "single",
            str(image_path),
            "--context",
            "Wanderroute am See",
            "--alt-text",
            "Ein Holzsteg",
        ],
    )
    cli.main()

    assert "Holzsteg am See" in capsys.readouterr().out


@pytest.mark.parametrize("authority", ["", "localhost"])
def test_single_accepts_local_file_uri(
    authority: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    image_path = tmp_path / "Weg #1.png"
    image_path.write_bytes(b"example image")
    image_uri = image_path.as_uri().replace("file://", f"file://{authority}", 1)

    class Generator:
        def generate_alt_text_from_bytes(
            self, content: bytes, *, context: str, current_alt: str | None
        ) -> str:
            assert content == b"example image"
            assert context == "Wanderroute am See"
            assert current_alt == "Ein Holzsteg"
            return "Holzsteg am See"

    monkeypatch.setattr(cli_processor, "AltTextGenerator", Generator)
    result = BatchProcessor().process_single_image(
        image_uri, "Wanderroute am See", "Ein Holzsteg"
    )

    assert result["url"] == image_path.resolve().as_uri()
    assert result["generated_alt_text"] == "Holzsteg am See"


def test_single_rejects_nonlocal_file_uri_without_accessing_disk_or_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Generator:
        pass

    def unexpected_path(path: str) -> Never:
        raise AssertionError("Nonlocal file URI reached the filesystem")

    monkeypatch.setattr(cli_processor, "AltTextGenerator", Generator)
    monkeypatch.setattr(cli_processor, "Path", unexpected_path)
    result = BatchProcessor().process_single_image(
        "file://example.test/share/image.png"
    )

    assert result["success"] is False
    assert result.get("error") == "Only local file URLs are supported"


def test_single_routes_long_http_url_without_querying_local_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = f"https://example.test/image.png?size={'a' * 8192}"

    class Generator:
        def generate_alt_text(self, image: ImageInfo) -> str:
            assert image.url == url
            return "Holzsteg am See"

    def unexpected_path(path: str) -> Never:
        raise AssertionError("Remote image URL reached the filesystem")

    monkeypatch.setattr(cli_processor, "AltTextGenerator", Generator)
    monkeypatch.setattr(cli_processor, "Path", unexpected_path)
    result = BatchProcessor().process_single_image(url)

    assert result["generated_alt_text"] == "Holzsteg am See"


def test_batch_writes_report_and_exits_nonzero_when_all_images_fail(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    image_url = "https://example.test/missing.png"
    input_file = tmp_path / "images.txt"
    input_file.write_text(f"   # Example image\n{image_url}\n", encoding="utf-8")
    output_file = tmp_path / "results.xlsx"

    class Generator:
        def generate_alt_text(self, image: ImageInfo) -> None:
            assert image.url == image_url

    monkeypatch.setattr(cli_processor, "AltTextGenerator", Generator)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "generate-alt-text-cli",
            "batch",
            str(input_file),
            "-o",
            str(output_file),
            "-f",
            "excel",
        ],
    )
    with pytest.raises(SystemExit) as exit_info:
        cli.main()

    assert exit_info.value.code == 1
    workbook = load_workbook(output_file)
    try:
        sheet = workbook["Alt Text Results"]
        assert sheet.max_row == 2
        assert sheet["A2"].value == image_url
        assert sheet["E2"].value == "Fehlgeschlagen"
    finally:
        workbook.close()


def test_websites_exports_failed_row_and_literal_text(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    website = "https://example.test/parks/"
    input_file = tmp_path / "websites.txt"
    input_file.write_text(f"{website}\n", encoding="utf-8")
    output_file = tmp_path / "results.xlsx"

    class Scraper:
        def scrape_page(self, url: str) -> list[ImageInfo]:
            assert url == website
            return [
                ImageInfo(url=f"{url}first.png", alt_text="=1+1", context="=1+2"),
                ImageInfo(url=f"{url}second.png", alt_text=""),
            ]

    class Generator:
        def generate_alt_text(self, image: ImageInfo) -> str | None:
            if image.url.endswith("first.png"):
                return "=1+3"
            return None

    monkeypatch.setattr(cli_processor, "WebScraper", Scraper)
    monkeypatch.setattr(cli_processor, "AltTextGenerator", Generator)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "generate-alt-text-cli",
            "websites",
            str(input_file),
            "-o",
            str(output_file),
            "-f",
            "excel",
        ],
    )
    cli.main()

    workbook = load_workbook(output_file)
    try:
        sheet = workbook["Website Alt Text Results"]
        header = {cell.value: cell.column for cell in sheet[1]}
        literal_values = {
            "original_alt_text": "=1+1",
            "context": "=1+2",
            "generated_alt_text": "=1+3",
        }
        for name, value in literal_values.items():
            cell = sheet.cell(2, header[name])
            assert cell.value == value
            assert cell.data_type == "s"
        assert sheet.cell(2, header["website_order"]).value == 1
        assert sheet.cell(2, header["status"]).value == "Erstellt"
        assert sheet.cell(3, header["image_url"]).value == f"{website}second.png"
        assert sheet.cell(3, header["alt_status"]).value == 'Leer (alt="")'
        assert sheet.cell(3, header["status"]).value == "Fehlgeschlagen"
    finally:
        workbook.close()
