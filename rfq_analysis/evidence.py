"""Read addressable RFQ excerpts for local citation verification."""

from itertools import islice
from pathlib import Path
import subprocess
from xml.etree import ElementTree
from zipfile import ZipFile

from openpyxl.utils import get_column_letter

from product_retrieval.spreadsheets import READABLE_SPREADSHEETS, open_spreadsheet

from .contracts import Evidence, Extraction

ANALYSIS_FORMATS = READABLE_SPREADSHEETS | {".pdf", ".docx", ".txt", ".md", ".csv"}
LIMIT = 10000
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def read_evidence(path: Path) -> list[Evidence]:
    def entries():
        suffix = path.suffix.lower()
        if suffix in READABLE_SPREADSHEETS:
            with open_spreadsheet(path) as book:
                for sheet in book.worksheets:
                    for index, row in enumerate(sheet.iter_rows(max_col=100, max_row=LIMIT, values_only=True), 1):
                        for column, value in enumerate(row, 1):
                            if value is not None and str(value).strip():
                                yield f"{sheet.title}!{get_column_letter(column)}{index}", str(value)
                        if any(value is not None and str(value).strip() for value in row):
                            yield f"{sheet.title}!row {index}", " | ".join(str(value) if value is not None else "" for value in row)
        elif suffix == ".docx":
            with ZipFile(path) as archive:
                document = ElementTree.fromstring(archive.read("word/document.xml"))
            body = document.find(WORD + "body")
            if body is None:
                raise ValueError("The Word document has no body text.")
            for index, element in enumerate(body.iter(WORD + "p"), 1):
                content = "".join(node.text or "" for node in element.iter(WORD + "t"))
                yield f"paragraph {index}", content
            for table, element in enumerate(body.iter(WORD + "tbl"), 1):
                for row, item in enumerate(element.findall(WORD + "tr"), 1):
                    content = " | ".join(" ".join(node.text or "" for node in cell.iter(WORD + "t"))
                                         for cell in item.findall(WORD + "tc"))
                    yield f"table {table} row {row}", content
        elif suffix == ".pdf":
            try:
                result = subprocess.run(
                    ["pdftotext", "-layout", str(path), "-"], capture_output=True,
                    text=True, timeout=20, check=True,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                raise ValueError("Could not read the PDF. Verify that pdftotext is installed and the PDF is searchable.") from exc
            for index, content in enumerate(result.stdout.split("\f"), 1):
                yield f"page {index}", content
        elif suffix in {".txt", ".md", ".csv"}:
            with path.open(encoding="utf-8-sig") as stream:
                for index, content in enumerate(stream, 1):
                    yield f"line {index}", content
        else:
            raise ValueError("Use a searchable PDF, a DOCX, a text file, or a supported spreadsheet.")
    evidence = [Evidence(location=location, text=content[:30000]) for location, content in
                islice(((location, content) for location, content in entries() if content.strip()), LIMIT + 1)]
    if len(evidence) > LIMIT:
        raise ValueError("Document exceeds the 10,000-excerpt review limit.")
    if not evidence:
        raise ValueError("No readable text was found. Scanned pages need OCR.")
    return evidence


def verify_citations(extraction: Extraction, evidence: list[Evidence]) -> None:
    normalized = {item.location: " ".join(item.text.split()) for item in evidence}
    for item in extraction.items:
        citations = list(item.citations)
        for requirement in item.requirements:
            citations.extend(citation for candidate in requirement.candidates for citation in candidate.citations)
        for citation in citations:
            quote = " ".join(citation.quote.split())
            if not quote or quote not in normalized.get(citation.location, ""):
                raise ValueError(f"Unsupported citation at {citation.location}. Use the original source text.")
