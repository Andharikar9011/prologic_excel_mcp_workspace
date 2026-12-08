"""Read-only spreadsheet access with original worksheet coordinates."""

from contextlib import contextmanager
from dataclasses import dataclass
from itertools import islice, repeat
from pathlib import Path

from openpyxl import load_workbook
from python_calamine import CalamineError, CalamineWorkbook, SheetTypeEnum

OPEN_XML = frozenset({".xlsx", ".xlsm", ".xltx", ".xltm"})
ALTERNATE = frozenset({".xls", ".xlsb", ".ods"})
READABLE_SPREADSHEETS = OPEN_XML | ALTERNATE
READABLE_LABEL = ", ".join(sorted(READABLE_SPREADSHEETS))


@dataclass(frozen=True)
class ReadCell:
    value: object
    data_type: str = ""


class ReadSheet:
    def __init__(self, sheet):
        self.sheet = sheet
        self.title = sheet.name
        self.max_row, self.max_column = (number + 1 for number in (sheet.end or (-1, -1)))

    def iter_rows(self, *, min_row=1, max_row=None, max_col=None, values_only=False):
        if max_row is not None and max_row < min_row:
            return
        start_col = self.sheet.start[1] if self.sheet.start is not None else 0
        for row in islice(self.sheet.iter_rows(), min_row - 1, max_row):
            # Calamine includes leading empty rows, while columns start at the used range.
            leading = repeat(None, min(start_col, max_col) if max_col is not None else start_col)
            values = [*leading, *(
                None if value == "" else int(value) if isinstance(value, float) and value.is_integer() else value
                for value in row
            )]
            if max_col is not None:
                values = values[:max_col] + [None] * max(0, max_col - len(values))
            yield tuple(values) if values_only else tuple(ReadCell(value) for value in values)


class ReadWorkbook:
    def __init__(self, workbook):
        self.workbook = workbook
        self.sheetnames = [sheet.name for sheet in workbook.sheets_metadata if sheet.typ == SheetTypeEnum.WorkSheet]

    def __getitem__(self, name):
        return ReadSheet(self.workbook.get_sheet_by_name(name))

    @property
    def worksheets(self):
        return (self[name] for name in self.sheetnames)


@contextmanager
def open_spreadsheet(path: Path, *, suffix: str | None = None):
    suffix = suffix or path.suffix.lower()
    if suffix not in READABLE_SPREADSHEETS:
        raise ValueError(f"Unsupported spreadsheet format. Use {READABLE_LABEL}.")
    with path.open("rb") as stream:
        if suffix in OPEN_XML:
            workbook = load_workbook(stream, read_only=True, data_only=True, keep_links=False)
            try:
                yield workbook
            finally:
                workbook.close()
        else:
            try:
                with CalamineWorkbook.from_filelike(stream) as workbook:
                    yield ReadWorkbook(workbook)
            except CalamineError as exc:
                raise ValueError("The spreadsheet could not be read. Check its format and encryption.") from exc
