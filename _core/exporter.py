import re
from abc import ABC, abstractmethod
from collections.abc import Iterable, Sequence
from datetime import datetime
from io import BytesIO
from itertools import chain

from openpyxl import Workbook
from openpyxl.utils import get_column_letter

from .config import config
from .models import ImageInfo, describe_alt_status

INVALID_XML_CHARACTERS = re.compile(
    r"[\x00-\x08\x0b-\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]"
)


def write_literal_workbook(
    headers: Sequence[str], rows: Iterable[Sequence[object]], *, sheet_name: str
) -> BytesIO:
    """Write an Excel sheet while keeping string cells literal."""
    workbook = Workbook()
    worksheet = workbook.active
    assert worksheet is not None
    worksheet.title = sheet_name
    widths = [0] * len(headers)

    for row_index, row in enumerate(chain((headers,), rows), start=1):
        for column_index, value in enumerate(row, start=1):
            cell = worksheet.cell(row=row_index, column=column_index)
            if isinstance(value, str):
                cell.value = INVALID_XML_CHARACTERS.sub("", value)
                cell.data_type = "s"
                cell.number_format = "@"
            else:
                cell.value = value

            if column_index <= len(widths) and cell.value is not None:
                widths[column_index - 1] = max(
                    widths[column_index - 1], len(str(cell.value))
                )

    for column_index, width in enumerate(widths, start=1):
        worksheet.column_dimensions[get_column_letter(column_index)].width = min(
            width + 2, 50
        )

    output = BytesIO()
    try:
        workbook.save(output)
        output.seek(0)
        return output
    except BaseException:
        output.close()
        raise
    finally:
        workbook.close()


class BaseExporter(ABC):
    """Abstract base class for data exporters."""

    @abstractmethod
    def prepare_data(self, images: list[ImageInfo]) -> list[dict[str, str]]:
        """Prepare image data for export."""

    @abstractmethod
    def create_file(self, images: list[ImageInfo]) -> BytesIO:
        """Create a file from image data and return it as BytesIO."""

    @abstractmethod
    def get_filename(self) -> str:
        """Generate a filename for the export."""


class ExcelExporter(BaseExporter):
    """Export image processing results to Excel."""

    def __init__(self) -> None:
        labels = config["excel"]
        self.columns = [
            labels["image_url"],
            labels["alt_text_bisher"],
            labels["vorgeschlagener_alt_text"],
            labels.get("alt_status", "Alt-Attribut"),
            labels.get("generation_status", "Status"),
        ]

    def prepare_data(self, images: list[ImageInfo]) -> list[dict[str, str]]:
        """Prepare image data with separate alt attribute and generation statuses."""
        data = []
        for image in images:
            values = (
                image.url,
                image.alt_text or "",
                image.suggested_alt_text,
                describe_alt_status(image.alt_text),
                "Erstellt" if image.suggested_alt_text else "Fehlgeschlagen",
            )
            data.append(dict(zip(self.columns, values, strict=True)))
        return data

    def create_file(self, images: list[ImageInfo]) -> BytesIO:
        """Create a workbook from image data."""
        rows = (
            [row[column] for column in self.columns]
            for row in self.prepare_data(images)
        )
        return write_literal_workbook(self.columns, rows, sheet_name="Alt Text Results")

    def get_filename(self) -> str:
        """Generate a filename for the export."""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        return f"alt_text_results_{timestamp}.xlsx"
