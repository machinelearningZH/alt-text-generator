import pytest
from openpyxl import load_workbook

from _core.config import config
from _core.exporter import ExcelExporter
from _core.models import ImageInfo


def test_page_export_preserves_literal_alt_text_and_independent_statuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(config["excel"], "alt_status", "Alt-Attribut")
    monkeypatch.setitem(config["excel"], "generation_status", "Entwurf")
    bridge = "https://example.test/bridge.png"
    decorative = "https://example.test/decorative.png"
    missing = "https://example.test/missing.png"
    images = [
        ImageInfo(bridge, alt_text="=1+1", suggested_alt_text="=1+\x012"),
        ImageInfo(decorative, alt_text=""),
        ImageInfo(missing, suggested_alt_text="Ein Holzsteg"),
    ]

    with ExcelExporter().create_file(images) as output:
        workbook = load_workbook(output)
        try:
            sheet = workbook["Alt Text Results"]
            headers, *rows = sheet.values

            assert headers[-2:] == ("Alt-Attribut", "Entwurf")
            assert rows == [
                (bridge, "=1+1", "=1+2", "Vorhanden", "Erstellt"),
                (decorative, None, None, 'Leer (alt="")', "Fehlgeschlagen"),
                (missing, None, "Ein Holzsteg", "Fehlt", "Erstellt"),
            ]
            assert sheet["B2"].data_type == sheet["C2"].data_type == "s"
        finally:
            workbook.close()
