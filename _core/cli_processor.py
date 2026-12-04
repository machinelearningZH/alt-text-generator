import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from io import BytesIO
from pathlib import Path
from typing import NotRequired, TypedDict
from urllib.parse import urlsplit
from urllib.request import url2pathname

from .config import config
from .exporter import ExcelExporter, write_literal_workbook
from .llm_processing import AltTextGenerator
from .logger import get_logger
from .models import ImageInfo, describe_alt_status
from .web_scraper import WebScraper

logger = get_logger(__name__)


class ImageResult(TypedDict):
    """Result of attempting alt-text generation for a single image."""

    url: str
    context: str
    original_alt_text: str | None
    alt_status: str
    generated_alt_text: str | None
    success: bool
    error: NotRequired[str]
    source_website: NotRequired[str]
    website_order: NotRequired[int]


def _create_result(
    image: ImageInfo, generated_alt_text: str | None = None, *, error: str | None = None
) -> ImageResult:
    result: ImageResult = {
        "url": image.url,
        "context": image.context,
        "original_alt_text": image.alt_text,
        "alt_status": describe_alt_status(image.alt_text),
        "generated_alt_text": generated_alt_text,
        "success": bool(generated_alt_text),
    }
    if error is not None:
        result["error"] = error
    return result


def _read_url_list(file_path: str) -> list[str]:
    try:
        with Path(file_path).open(encoding="utf-8") as url_file:
            lines = (line.strip() for line in url_file)
            return [line for line in lines if line and not line.startswith("#")]
    except (OSError, UnicodeError) as error:
        logger.error("Could not read URL list (%s)", type(error).__name__)
        return []


class BatchProcessor:
    """Handles batch processing of images for alt text generation."""

    def __init__(self) -> None:
        """Initialize the batch processor."""
        self.generator = AltTextGenerator()
        self.max_workers = config["llm"]["max_workers"]

    def _process_parallel(
        self,
        images: list[ImageInfo],
        progress_callback: Callable[[ImageInfo, bool, str | None], None] | None,
        max_workers: int | None,
    ) -> list[ImageResult]:
        """Report completions as they finish and return results in input order."""
        if not images:
            return []

        workers = self.max_workers if max_workers is None else max_workers
        ordered_results: list[ImageResult | None] = [None] * len(images)
        with ThreadPoolExecutor(max_workers=workers) as executor:
            indices = {
                executor.submit(self.generator.generate_alt_text, image): index
                for index, image in enumerate(images)
            }
            for future in as_completed(indices):
                index = indices[future]
                image = images[index]
                try:
                    generated_alt_text = future.result()
                except Exception as error:  # noqa: BLE001
                    # A failed image must not interrupt the rest of the batch.
                    result = _create_result(
                        image, error=f"Image processing failed ({type(error).__name__})"
                    )
                else:
                    result = _create_result(image, generated_alt_text)
                ordered_results[index] = result
                if progress_callback is not None:
                    progress_callback(
                        image, result["success"], result["generated_alt_text"]
                    )

        return [result for result in ordered_results if result is not None]

    def process_single_image(
        self, image_path_or_url: str, context: str = "", alt_text: str | None = None
    ) -> ImageResult:
        """Process a local image path, local file URI, or remote image URL."""
        image = ImageInfo(url=image_path_or_url, context=context, alt_text=alt_text)
        try:
            normalized_url = image.url.lower()
            if normalized_url.startswith(("http://", "https://")):
                return _create_result(image, self.generator.generate_alt_text(image))

            local_input = image_path_or_url
            if normalized_url.startswith("file://"):
                uri = urlsplit(image.url)
                local_input = url2pathname(uri.path)
                if (
                    uri.netloc.lower() not in {"", "localhost"}
                    or uri.query
                    or uri.fragment
                    or local_input.startswith(("//", "\\\\"))
                ):
                    return _create_result(
                        image, error="Only local file URLs are supported"
                    )

            local_path = Path(local_input)
            if local_path.is_file():
                image.url = local_path.resolve().as_uri()
                max_bytes = config["images"].get("max_download_bytes", 20_971_520)
                with local_path.open("rb") as image_file:
                    image_bytes = image_file.read(max_bytes + 1)
                if len(image_bytes) > max_bytes:
                    return _create_result(
                        image, error=f"Image exceeds the {max_bytes}-byte limit"
                    )
                generated_alt_text = self.generator.generate_alt_text_from_bytes(
                    image_bytes, context=image.context, current_alt=image.alt_text
                )
            else:
                generated_alt_text = self.generator.generate_alt_text(image)
        except (OSError, ValueError) as error:
            # Use the same failure result for local reads and generation failures.
            return _create_result(
                image, error=f"Image processing failed ({type(error).__name__})"
            )

        return _create_result(image, generated_alt_text)

    def process_url_list(
        self,
        urls: list[str],
        context: str = "",
        max_workers: int | None = None,
        progress_callback: Callable[[str, bool, str | None], None] | None = None,
    ) -> list[ImageResult]:
        """Process multiple image URLs in parallel."""
        images = [ImageInfo(url=url, context=context) for url in urls]

        def report_progress(
            image: ImageInfo, success: bool, alt_text: str | None
        ) -> None:
            if progress_callback is not None:
                progress_callback(image.url, success, alt_text)

        return self._process_parallel(images, report_progress, max_workers)

    def process_urls_from_file(
        self,
        file_path: str,
        context: str = "",
        max_workers: int | None = None,
        progress_callback: Callable[[str, bool, str | None], None] | None = None,
    ) -> list[ImageResult]:
        """Process multiple image URLs from a text file."""
        return self.process_url_list(
            _read_url_list(file_path), context, max_workers, progress_callback
        )

    def scrape_and_process_webpage(
        self,
        url: str,
        max_workers: int | None = None,
        progress_callback: Callable[[ImageInfo, bool, str | None], None] | None = None,
    ) -> list[ImageResult]:
        """Scrape images from a webpage and generate alt texts."""
        images = WebScraper().scrape_page(url)
        if not images:
            return []
        return self._process_parallel(images, progress_callback, max_workers)

    def process_websites_from_file(
        self,
        file_path: str,
        max_workers: int | None = None,
        progress_callback: Callable[[str, int, int], None] | None = None,
    ) -> list[ImageResult]:
        """Process pages listed in a text file in their original order."""
        urls = _read_url_list(file_path)
        all_results = []
        for index, url in enumerate(urls, start=1):
            if progress_callback is not None:
                progress_callback(url, index, len(urls))
            try:
                website_results = self.scrape_and_process_webpage(url, max_workers)
            except Exception as error:  # noqa: BLE001
                logger.error(
                    "Website %d could not be processed (%s)",
                    index,
                    type(error).__name__,
                )
                website_results = [
                    _create_result(
                        ImageInfo(url=url), error="Website processing failed"
                    )
                ]

            for result in website_results:
                result["source_website"] = url
                result["website_order"] = index
            all_results.extend(website_results)

        return all_results

    def export_results(
        self, results: list[ImageResult], output_file: str, format_type: str = "json"
    ) -> bool:
        """Export successful and failed image results to a file."""
        output_path = Path(output_file)
        try:
            match format_type.lower():
                case "json":
                    with output_path.open("w", encoding="utf-8") as output:
                        json.dump(results, output, indent=2, ensure_ascii=False)
                case "excel":
                    if not results:
                        logger.warning("No results to export")
                        return False
                    with self._create_excel_file(results) as workbook:
                        output_path.write_bytes(workbook.getvalue())
                case _:
                    logger.error("Unsupported export format")
                    return False
        except (OSError, TypeError, ValueError, KeyError) as error:
            logger.error("Could not export results (%s)", type(error).__name__)
            return False

        return True

    def _create_excel_file(self, results: list[ImageResult]) -> BytesIO:
        if not any(result.get("source_website") for result in results):
            images = [
                ImageInfo(
                    url=result["url"],
                    alt_text=result.get("original_alt_text"),
                    context=result.get("context", ""),
                    suggested_alt_text=result.get("generated_alt_text") or "",
                )
                for result in results
            ]
            return ExcelExporter().create_file(images)

        headers = (
            "source_website",
            "image_url",
            "original_alt_text",
            "generated_alt_text",
            "context",
            "website_order",
            "alt_status",
            "status",
            "error",
        )
        rows = (
            (
                result.get("source_website", ""),
                result["url"],
                result.get("original_alt_text"),
                result.get("generated_alt_text"),
                result.get("context", ""),
                result.get("website_order"),
                result.get("alt_status")
                or describe_alt_status(result.get("original_alt_text")),
                "Erstellt" if result["success"] else "Fehlgeschlagen",
                result.get("error", ""),
            )
            for result in results
        )
        return write_literal_workbook(
            headers, rows, sheet_name="Website Alt Text Results"
        )
