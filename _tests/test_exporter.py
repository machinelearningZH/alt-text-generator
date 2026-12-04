from openpyxl import load_workbook

from _core.config import config
from _core.exporter import ExcelExporter
from _core.models import ImageInfo


def test_page_export_preserves_literal_alt_text_and_generation_status() -> None:
    images = [
        ImageInfo(
            url="https://example.test/bridge.png",
            alt_text="=1+1",
            suggested_alt_text="=1+\x012",
        ),
        ImageInfo(url="https://example.test/decorative.png", alt_text=""),
        ImageInfo(url="https://example.test/missing.png"),
    ]

    with ExcelExporter().create_file(images) as output:
        workbook = load_workbook(output)
        try:
            sheet = workbook["Alt Text Results"]
            headers = {cell.value: cell.column for cell in sheet[1]}
            literal_values = {
                "alt_text_bisher": "=1+1",
                "vorgeschlagener_alt_text": "=1+2",
            }
            for key, value in literal_values.items():
                cell = sheet.cell(2, headers[config["excel"][key]])
                assert cell.value == value
                assert cell.data_type == "s"

            alt_status_column = headers[
                config["excel"].get("alt_status", "Alt-Attribut")
            ]
            status_column = headers[config["excel"].get("generation_status", "Status")]
            assert [
                sheet.cell(row, alt_status_column).value for row in range(2, 5)
            ] == [
                "Vorhanden",
                'Leer (alt="")',
                "Fehlt",
            ]
            assert [sheet.cell(row, status_column).value for row in range(2, 5)] == [
                "Erstellt",
                "Fehlgeschlagen",
                "Fehlgeschlagen",
            ]
        finally:
            workbook.close()
