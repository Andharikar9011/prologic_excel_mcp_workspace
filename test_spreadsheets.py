from pathlib import Path
from zipfile import ZipFile

from openpyxl import Workbook

from product_retrieval.indexer import CatalogIndexer
from product_retrieval.registry import SourceMetadata, SourceRegistry, workbook_hash
from product_retrieval.search import CatalogSearch
from web.catalogs import preview_workbook
from web.rfq import extract_rows
from web.uploads import inspect_upload, upload_filename


def make_ods(path: Path, rows):
    # Begin the used range at C3 to exercise original worksheet coordinates.
    body = ['<table:table-row table:number-rows-repeated="2"/>']
    for row in rows:
        cells = ['<table:table-cell table:number-columns-repeated="2"/>']
        for value in row:
            if isinstance(value, int):
                cells.append(f'<table:table-cell office:value-type="float" office:value="{value}"/>')
            else:
                cells.append(f'<table:table-cell office:value-type="string"><text:p>{value}</text:p></table:table-cell>')
        body.append(f'<table:table-row>{"".join(cells)}</table:table-row>')
    with ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet")
        archive.writestr("META-INF/manifest.xml", """
<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0">
 <manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.spreadsheet"/>
 <manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>
</manifest:manifest>""".strip())
        archive.writestr("content.xml", f'''<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">
 <office:body><office:spreadsheet><table:table table:name="Source">
 {"".join(body)}</table:table></office:spreadsheet></office:body>
</office:document-content>''')


def test_ods_catalog_and_rfq_preserve_coordinates(tmp_path):
    path = tmp_path / "catalog.ods"
    make_ods(path, [("Name", "Model", "Price"), ("Industrial sensor", "0009", 0)])
    digest = workbook_hash(path)
    assert upload_filename(path.name, "catalog") == path.name
    assert inspect_upload(path, ".ods") == ["Source"]
    preview = preview_workbook(path)
    assert preview["sheets"][0]["header_row"] == 3
    assert preview["sheets"][0]["columns"]["model"] == 4

    registry = SourceRegistry(tmp_path / "catalog.db", tmp_path)
    CatalogIndexer(registry).register(SourceMetadata(source_id="ods", file_path=path.name, name="ODS"))
    product = CatalogSearch(registry).search("0009")["results"][0]
    assert (product["model"], product["price"]) == ("0009", "0")
    assert product["source"]["excel_row"] == 4
    assert workbook_hash(path) == digest

    rfq = tmp_path / "rfq.ods"
    make_ods(rfq, [("Field", "Value", "Unit"), ("Slat length", 950, "mm")])
    assert extract_rows(rfq)["slat length"][0]["cell"] == "D4"


def test_xltx_catalog_read(tmp_path):
    template = tmp_path / "catalog.xltx"
    book = Workbook()
    book.template = True
    book.active.append(["Name", "Model", "Price"])
    book.active.append(["Catalog item", "XLT-1", 250])
    book.save(template)
    book.close()
    assert preview_workbook(template)["sheets"][0]["columns"]["model"] == 2
