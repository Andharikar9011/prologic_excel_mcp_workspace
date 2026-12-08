"""Immutable, versioned workspace uploads."""

from datetime import datetime, timezone
from hashlib import file_digest
import json
from pathlib import Path
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from openpyxl.utils.exceptions import InvalidFileException

from product_retrieval.registry import SourceRegistry
from product_retrieval.spreadsheets import READABLE_SPREADSHEETS, open_spreadsheet

EXCEL = {".xlsx", ".xlsm"}
DOCUMENTS = {".pdf", ".docx", ".txt", ".md"}
FORMATS = {
    "template": EXCEL,
    "instructions": DOCUMENTS,
    "rfq": READABLE_SPREADSHEETS | DOCUMENTS | {".csv"},
    "catalog": READABLE_SPREADSHEETS,
    "supplement": EXCEL,
}
MAX_BYTES = 25 * 1024 * 1024
MAX_EXPANDED_BYTES = 200 * 1024 * 1024


class UploadConflict(ValueError):
    pass


def upload_filename(filename: str, kind: str) -> str:
    filename = filename.strip()
    if (not filename or len(filename) > 180 or filename.startswith(".")
            or any(c in filename for c in '/\\:<>|?*"') or any(ord(c) < 32 for c in filename)):
        raise ValueError("Enter a valid filename without folders.")
    if kind not in FORMATS or Path(filename).suffix.lower() not in FORMATS[kind]:
        raise ValueError("This file type is unavailable for the selected category.")
    return filename


def inspect_upload(path: Path, suffix: str) -> list[str]:
    try:
        if suffix in (READABLE_SPREADSHEETS - {".xls"}) or suffix == ".docx":
            with ZipFile(path) as archive:
                if sum(entry.file_size for entry in archive.infolist()) > MAX_EXPANDED_BYTES:
                    raise ValueError("The expanded Office file exceeds 200 MB.")
                if suffix == ".docx" and "word/document.xml" not in archive.namelist():
                    raise ValueError("The file is not a Word document.")
            if suffix == ".docx":
                return []
        if suffix in READABLE_SPREADSHEETS:
            with open_spreadsheet(path, suffix=suffix) as book:
                if not book.sheetnames:
                    raise ValueError("The workbook has no worksheets.")
                return list(book.sheetnames)
        elif suffix == ".pdf":
            with path.open("rb") as file:
                if not file.read(5) == b"%PDF-":
                    raise ValueError("The file is not a PDF.")
        else:
            text = path.read_text(encoding="utf-8-sig")
            if not text.strip() or "\x00" in text:
                raise ValueError("Upload a non-empty UTF-8 text file.")
    except (BadZipFile, InvalidFileException, KeyError, SyntaxError, UnicodeError, OSError) as exc:
        raise ValueError("The file could not be read as the selected format.") from exc
    return []


class UploadStore:
    def __init__(self, registry: SourceRegistry):
        self.registry = registry

    def root(self, kind: str) -> Path:
        if kind == "catalog":
            return self.registry.source_root / ".workspace-uploads"
        return self.registry.database.parent.resolve() / "workspace_uploads"

    @staticmethod
    def _create_schema(connection):
        connection.execute("""
            CREATE TABLE IF NOT EXISTS workspace_uploads (
                upload_id TEXT PRIMARY KEY, kind TEXT NOT NULL, filename TEXT NOT NULL,
                series_id TEXT NOT NULL, version INTEGER NOT NULL,
                uploaded_at TEXT NOT NULL, sha256 TEXT NOT NULL, byte_size INTEGER NOT NULL,
                sheets TEXT NOT NULL, UNIQUE(series_id, version)
            )
        """)
        connection.execute("CREATE INDEX IF NOT EXISTS uploads_kind ON workspace_uploads(kind, filename)")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS deleted_uploads (
                upload_id TEXT PRIMARY KEY REFERENCES workspace_uploads(upload_id),
                deleted_at TEXT NOT NULL
            )
        """)

    @staticmethod
    def _public(row):
        result = dict(row)
        result["sheets"] = json.loads(result["sheets"])
        return result

    def list(self) -> list[dict]:
        with self.registry.connect() as connection:
            self._create_schema(connection)
            rows = connection.execute("""
                SELECT u.*, NOT EXISTS (
                    SELECT 1 FROM workspace_uploads newer
                    WHERE newer.series_id = u.series_id AND newer.version > u.version
                    AND newer.upload_id NOT IN (SELECT upload_id FROM deleted_uploads)
                ) AS is_latest
                FROM workspace_uploads u
                WHERE u.upload_id NOT IN (SELECT upload_id FROM deleted_uploads)
                ORDER BY uploaded_at DESC, upload_id DESC
            """)
            return [self._public(row) for row in rows]

    def get(self, upload_id: str, kind: str) -> dict:
        with self.registry.connect() as connection:
            self._create_schema(connection)
            row = connection.execute(
                """SELECT * FROM workspace_uploads WHERE upload_id = ? AND kind = ?
                AND upload_id NOT IN (SELECT upload_id FROM deleted_uploads)""", (upload_id, kind),
            ).fetchone()
        if row is None:
            raise ValueError("Choose an uploaded file from the workspace.")
        return self._public(row)

    def delete(self, upload_id: str) -> bool:
        """Remove an upload from active use while retaining its historical evidence."""
        with self.registry.connect() as connection:
            self._create_schema(connection)
            cursor = connection.execute("""
                INSERT INTO deleted_uploads (upload_id, deleted_at)
                SELECT upload_id, ? FROM workspace_uploads WHERE upload_id = ?
                ON CONFLICT(upload_id) DO NOTHING
            """, (datetime.now(timezone.utc).isoformat(), upload_id))
            return cursor.rowcount == 1

    def path(self, upload: dict) -> Path:
        return self.root(upload["kind"]) / upload["upload_id"] / upload["filename"]

    def save(self, temp: Path, kind: str, name: str, replaces: str | None) -> dict:
        sheets = inspect_upload(temp, Path(name).suffix.lower())
        upload_id = uuid4().hex
        with temp.open("rb") as file:
            digest = file_digest(file, "sha256").hexdigest()
        size = temp.stat().st_size
        destination = self.root(kind) / upload_id / name
        moved = False
        try:
            with self.registry.connect() as connection:
                self._create_schema(connection)
                connection.execute("BEGIN IMMEDIATE")
                series_id, version = upload_id, 1
                if replaces:
                    original = connection.execute("""
                        SELECT kind, series_id, version FROM workspace_uploads WHERE upload_id = ?
                        AND upload_id NOT IN (SELECT upload_id FROM deleted_uploads)
                    """, (replaces,)).fetchone()
                    if original is None or original["kind"] != kind:
                        raise ValueError("Choose an earlier upload of the same file category.")
                    latest = connection.execute("""
                        SELECT max(version) FROM workspace_uploads WHERE series_id = ?
                        AND upload_id NOT IN (SELECT upload_id FROM deleted_uploads)
                    """, (original["series_id"],)).fetchone()[0]
                    if latest != original["version"]:
                        raise UploadConflict("That upload has a newer version. Select the current version.")
                    series_id = original["series_id"]
                    version = connection.execute(
                        "SELECT max(version) + 1 FROM workspace_uploads WHERE series_id = ?", (series_id,),
                    ).fetchone()[0]
                if connection.execute("""
                    SELECT 1 FROM workspace_uploads WHERE kind = ? AND filename = ? COLLATE NOCASE
                    AND series_id <> ? AND upload_id NOT IN (SELECT upload_id FROM deleted_uploads)
                    LIMIT 1
                """, (kind, name, series_id)).fetchone():
                    raise UploadConflict("That filename already exists. Choose its latest version to replace.")
                destination.parent.mkdir()
                temp.replace(destination)
                moved = True
                connection.execute("INSERT INTO workspace_uploads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                    upload_id, kind, name, series_id, version, datetime.now(timezone.utc).isoformat(),
                    digest, size, json.dumps(sheets),
                ))
        except Exception:
            if moved:
                destination.unlink(missing_ok=True)
            if destination.parent.exists():
                destination.parent.rmdir()
            raise
        return self.get(upload_id, kind)
