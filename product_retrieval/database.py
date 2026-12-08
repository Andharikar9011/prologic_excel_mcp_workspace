"""SQLite product schema and FTS synchronization."""

PRODUCT_SCHEMA = (
    """CREATE TABLE products (
        record_id INTEGER PRIMARY KEY AUTOINCREMENT,
        source_id TEXT NOT NULL REFERENCES data_sources(source_id) ON DELETE CASCADE,
        sheet_name TEXT NOT NULL,
        excel_row INTEGER NOT NULL,
        product_name TEXT,
        model TEXT,
        model_key TEXT,
        name_key TEXT,
        manufacturer TEXT,
        manufacturer_key TEXT,
        category TEXT,
        category_key TEXT,
        unit TEXT,
        currency TEXT,
        currency_key TEXT,
        price_numeric TEXT,
        price_raw TEXT,
        description TEXT,
        comment TEXT,
        remarks TEXT,
        serial_number TEXT,
        raw_json TEXT NOT NULL,
        indexed_at TEXT NOT NULL,
        UNIQUE(source_id, sheet_name, excel_row)
    )""",
    "CREATE INDEX products_model ON products(model_key)",
    "CREATE INDEX products_name ON products(name_key)",
    "CREATE INDEX products_make ON products(manufacturer_key)",
    "CREATE INDEX products_category ON products(category_key)",
    "CREATE INDEX products_currency ON products(currency_key)",
    "CREATE INDEX products_price ON products(price_numeric)",
    """CREATE VIRTUAL TABLE products_fts USING fts5(
        product_name, model, manufacturer, description, category,
        content='products', content_rowid='record_id'
    )""",
    """CREATE TRIGGER products_insert AFTER INSERT ON products BEGIN
        INSERT INTO products_fts(rowid, product_name, model, manufacturer, description, category)
        VALUES (new.record_id, new.product_name, new.model, new.manufacturer, new.description, new.category);
    END""",
    """CREATE TRIGGER products_delete AFTER DELETE ON products BEGIN
        INSERT INTO products_fts(products_fts, rowid, product_name, model, manufacturer, description, category)
        VALUES ('delete', old.record_id, old.product_name, old.model, old.manufacturer, old.description, old.category);
    END""",
)


def migrate_products(connection):
    connection.execute("BEGIN IMMEDIATE")
    if connection.execute("PRAGMA user_version").fetchone()[0] == 0:
        for statement in PRODUCT_SCHEMA:
            connection.execute(statement)
        connection.execute("PRAGMA user_version = 1")
