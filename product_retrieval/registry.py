"""Persistent metadata for manually registered Excel sources."""

from __future__ import annotations

from contextlib import contextmanager
from hashlib import file_digest
from pathlib import Path
import sqlite3
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from .ingestion import HEADER_ALIASES, _find_header_row, clean_header
from .spreadsheets import READABLE_LABEL, READABLE_SPREADSHEETS, open_spreadsheet

ROOT = Path(__file__).resolve().parents[1]
ColumnNumber = Annotated[int, Field(strict=True, ge=1, le=16384)]


class SheetMapping(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sheet_name: str = Field(min_length=1)
    description: str = ""
    header_row: int | None = Field(default=None, strict=True, ge=1, le=1048575)
    columns: dict[str, ColumnNumber] | None = None
    header_labels: dict[str, str] | None = None


class SourceMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    file_path: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = ""
    category: str | None = None
    sheets: list[SheetMapping] | None = Field(default=None, min_length=1)


def workbook_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


class SourceRegistry:
    def __init__(
        self,
        database: Path = ROOT / "data" / "catalog.db",
        source_root: Path = ROOT / "data" / "sources",
    ):
        self.database = Path(database)
        self.source_root = Path(source_root).resolve()

    @contextmanager
    def connect(self):
        self.database.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.database)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS data_sources (
                    source_id TEXT PRIMARY KEY,
                    metadata_json TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    indexed_at TEXT
                )
            """)
            with connection:
                yield connection
        finally:
            connection.close()

    def resolve_source(self, file_path: str) -> Path:
        path = (self.source_root / file_path).resolve()
        if not path.is_relative_to(self.source_root):
            raise ValueError("Excel source must be inside the configured catalog directory.")
        if path.suffix.lower() not in READABLE_SPREADSHEETS:
            raise ValueError(f"Unsupported catalog format. Use {READABLE_LABEL}.")
        if not path.is_file():
            raise FileNotFoundError(f"Excel source does not exist: {path.name}")
        return path

    def prepare(self, metadata: SourceMetadata) -> tuple[SourceMetadata, str]:
        path = self.resolve_source(metadata.file_path)
        digest = workbook_hash(path)
        with open_spreadsheet(path) as workbook:
            mappings = metadata.sheets or [
                SheetMapping(sheet_name=name) for name in workbook.sheetnames
            ]
            resolved = []
            seen = set()
            for mapping in mappings:
                name = mapping.sheet_name
                if name in seen:
                    raise ValueError(f"Duplicate worksheet mapping: {name}")
                if name not in workbook.sheetnames:
                    raise ValueError(f"Unknown worksheet: {name}")
                seen.add(name)
                sheet = workbook[name]
                header_row, columns = mapping.header_row, mapping.columns
                if header_row is None and columns is None:
                    header_row, columns = _find_header_row(sheet)
                if header_row is None:
                    raise ValueError(f"Supply header_row with a manual column map for {name}.")
                header = next(sheet.iter_rows(
                    min_row=header_row, max_row=header_row, values_only=True,
                ), ())
                if columns is None:
                    columns = {
                        HEADER_ALIASES[label]: index
                        for index, value in enumerate(header, 1)
                        if (label := clean_header(value)) in HEADER_ALIASES
                    }
                if not {"product_name", "model"}.intersection(columns):
                    raise ValueError(f"Map product_name or model for {name}.")
                if set(columns) - set(HEADER_ALIASES.values()):
                    raise ValueError(f"Unknown canonical column in mapping for {name}.")
                if len(set(columns.values())) != len(columns):
                    raise ValueError(f"Map each field to a distinct column in {name}.")
                if any(index > len(header) or not clean_header(header[index - 1])
                       for index in columns.values()):
                    raise ValueError(f"A mapped header cell is empty or missing in {name}.")
                labels = {field: clean_header(header[index - 1]) for field, index in columns.items()}
                if mapping.header_labels is not None and mapping.header_labels != labels:
                    raise ValueError(f"Mapped headers changed in {name}; review the mapping.")
                resolved.append(mapping.model_copy(update={
                    "header_row": header_row, "columns": columns, "header_labels": labels,
                }))
        if workbook_hash(path) != digest:
            raise ValueError("Excel source changed during registration. Retry with a stable file.")
        return metadata.model_copy(update={
            "file_path": path.relative_to(self.source_root).as_posix(), "sheets": resolved,
        }), digest

    def register(self, metadata: SourceMetadata) -> dict:
        prepared, digest = self.prepare(metadata)
        with self.connect() as connection:
            self.insert(connection, prepared, digest)
        return self.describe(metadata.source_id)

    @staticmethod
    def insert(connection, metadata: SourceMetadata, digest: str) -> None:
        cursor = connection.execute(
            "INSERT INTO data_sources (source_id, metadata_json, sha256) VALUES (?, ?, ?) "
            "ON CONFLICT(source_id) DO NOTHING",
            (metadata.source_id, metadata.model_dump_json(), digest),
        )
        if cursor.rowcount == 0:
            raise ValueError(f"Source ID already exists: {metadata.source_id}")

    @staticmethod
    def _describe(row: sqlite3.Row) -> dict:
        metadata = SourceMetadata.model_validate_json(row["metadata_json"])
        return {
            **metadata.model_dump(),
            "file_name": Path(metadata.file_path).name,
            "sha256": row["sha256"],
            "indexed_at": row["indexed_at"],
            "status": "indexed" if row["indexed_at"] else "registered",
        }

    def list(self) -> list[dict]:
        with self.connect() as connection:
            return [self._describe(row) for row in connection.execute(
                "SELECT * FROM data_sources ORDER BY source_id"
            )]

    def describe(self, source_id: str) -> dict:
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM data_sources WHERE source_id = ?", (source_id,)
            ).fetchone()
        if row is None:
            raise ValueError(f"Unknown source ID: {source_id}")
        return self._describe(row)
