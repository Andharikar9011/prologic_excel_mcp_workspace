"""Rank exact and full-text hits before bounded fuzzy suggestions."""

from decimal import Decimal, InvalidOperation
import json
from pathlib import PurePosixPath
import re

from rapidfuzz import fuzz, process

from .database import migrate_products
from .indexer import normalized
from .registry import SourceRegistry

FILTER_COLUMNS = {
    "source_id": "source_id", "sheet_name": "sheet_name", "manufacturer": "manufacturer_key",
    "category": "category_key", "currency": "currency_key",
}
MAX_FUZZY_CANDIDATES = 1500


def decimal_value(value: str) -> Decimal:
    try:
        number = Decimal(value)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("Price bounds must be finite decimal values.") from exc
    if not number.is_finite():
        raise ValueError("Price bounds must be finite decimal values.")
    return number


def compare_decimal(left, right):
    if left is None:
        return None
    a, b = Decimal(left), Decimal(right)
    return (a > b) - (a < b)


def product_result(row, *, raw=False):
    result = {key: row[key] for key in (
        "record_id", "product_name", "model", "manufacturer", "category", "unit",
        "currency", "description", "comment", "remarks", "serial_number",
    )}
    result["price"] = row["price_numeric"]
    result["price_raw"] = row["price_raw"]
    result["source"] = {
        "source_id": row["source_id"],
        "filename": PurePosixPath(row["file_path"]).name,
        "sheet_name": row["sheet_name"],
        "excel_row": row["excel_row"],
        "indexed_at": row["indexed_at"],
        "sha256": row["source_sha256"],
    }
    if raw:
        result["raw_values"] = json.loads(row["raw_json"])
    else:
        for field in ("description", "comment", "remarks"):
            if result[field]:
                result[field] = result[field][:500]
    return result


SELECT_PRODUCTS = """
    SELECT p.*, s.sha256 AS source_sha256, json_extract(s.metadata_json, '$.file_path') AS file_path
    FROM products p JOIN data_sources s ON p.source_id = s.source_id
"""


class CatalogSearch:
    def __init__(self, registry: SourceRegistry):
        self.registry = registry

    def search(
        self, query: str, *, source_id: str | None = None, sheet_name: str | None = None,
        manufacturer: str | None = None, category: str | None = None,
        currency: str | None = None, min_price: str | None = None, max_price: str | None = None,
        limit: int = 20, offset: int = 0,
    ) -> dict:
        key = normalized(query)
        if not key or len(query) > 250:
            raise ValueError("Enter a search query between 1 and 250 characters.")
        if not 1 <= limit <= 50 or not 0 <= offset <= 1000:
            raise ValueError("Use a limit of 1–50 and offset of 0–1000.")
        low = decimal_value(min_price) if min_price is not None else None
        high = decimal_value(max_price) if max_price is not None else None
        if low is not None and high is not None and low > high:
            raise ValueError("Minimum price exceeds maximum price.")
        values = locals()
        clauses, parameters = [], []
        for field, column in FILTER_COLUMNS.items():
            if values[field] is not None:
                clauses.append(f"p.{column} = ?")
                parameters.append(normalized(values[field]) if column.endswith("_key") else values[field])
        for operator, bound in ((">=", low), ("<=", high)):
            if bound is not None:
                clauses.append(f"decimal_compare(p.price_numeric, ?) {operator} 0")
                parameters.append(str(bound))
        filters = " AND ".join(clauses) or "1 = 1"
        tokens = re.findall(r"[^\W_]+", key)[:24]
        needed = offset + limit + 1
        hits = []

        with self.registry.connect() as connection:
            migrate_products(connection)
        with self.registry.connect() as connection, connection:
            connection.execute("BEGIN")
            connection.create_function("decimal_compare", 2, compare_decimal, deterministic=True)
            exact = connection.execute(
                SELECT_PRODUCTS + f"""WHERE (p.model_key = ? OR p.name_key = ?) AND {filters}
                ORDER BY CASE WHEN p.model_key = ? THEN 0 ELSE 1 END, p.record_id LIMIT ?""",
                [key, key, *parameters, key, needed],
            )
            hits.extend((row, "exact", 1.0, "Exact model or product name") for row in exact)
            if tokens and len(hits) < needed:
                expression = " AND ".join(f'"{token}"' for token in tokens)
                full_text = connection.execute(
                    SELECT_PRODUCTS + f"""JOIN products_fts ON products_fts.rowid = p.record_id
                    WHERE products_fts MATCH ? AND {filters}
                    AND p.model_key IS NOT ? AND p.name_key IS NOT ?
                    ORDER BY bm25(products_fts), p.record_id LIMIT ?""",
                    [expression, *parameters, key, key, needed - len(hits)],
                )
                hits.extend((row, "fts", 0.9, "All search tokens matched indexed fields") for row in full_text)
            if tokens and len(hits) < needed:
                hits.extend(self._fuzzy(connection, key, tokens, filters, parameters, hits))

        page = [
            {**product_result(row), "match_type": kind, "relevance": score, "match_explanation": reason}
            for row, kind, score, reason in hits[offset:offset + limit]
        ]
        return {
            "results": page, "limit": limit, "offset": offset,
            "has_more": len(hits) > offset + limit and offset + limit <= 1000,
            "explanation": "No matching catalog records on this page." if not page else None,
        }

    @staticmethod
    def _fuzzy(connection, key, tokens, filters, parameters, hits):
        prefixes = " OR ".join(f'"{token[:2]}"*' for token in tokens)
        candidates = list(connection.execute(
            SELECT_PRODUCTS + f"""JOIN products_fts ON products_fts.rowid = p.record_id
            WHERE products_fts MATCH ? AND {filters}
            ORDER BY bm25(products_fts), p.record_id LIMIT ?""",
            [prefixes, *parameters, MAX_FUZZY_CANDIDATES],
        ))
        if len(candidates) < MAX_FUZZY_CANDIDATES:
            candidates.extend(connection.execute(
                SELECT_PRODUCTS + f"WHERE {filters} ORDER BY p.record_id LIMIT ?",
                [*parameters, MAX_FUZZY_CANDIDATES - len(candidates)],
            ))
        seen = {row["record_id"] for row, *_ in hits}
        choices = {}
        by_id = {}
        for row in candidates:
            record_id = row["record_id"]
            if record_id in seen:
                continue
            by_id[record_id] = row
            choices[record_id, "combined"] = " ".join(
                str(row[field]).casefold() for field in ("manufacturer", "product_name", "model")
                if row[field]
            )
            if row["model_key"]:
                choices[record_id, "model"] = row["model_key"]
        matches = process.extract(key, choices, scorer=fuzz.WRatio, score_cutoff=72, limit=None)
        ranked = []
        for _, score, (record_id, _) in sorted(matches, key=lambda match: (-match[1], match[2])):
            if record_id in seen:
                continue
            seen.add(record_id)
            ranked.append((by_id[record_id], "fuzzy", round(score / 100, 3), "Similar model or product text"))
        return ranked

    def details(self, record_id: int) -> dict:
        with self.registry.connect() as connection:
            migrate_products(connection)
            row = connection.execute(SELECT_PRODUCTS + "WHERE p.record_id = ?", (record_id,)).fetchone()
        if row is None:
            raise ValueError(f"Unknown or superseded product record: {record_id}")
        return product_result(row, raw=True)
