fresh_dir="$(mktemp -d "$PWD/data/fresh-workspace-XXXXXX")"
echo "Fresh workspace: $fresh_dir"
EXCEL_CATALOG_DB="$fresh_dir/catalog.db" \
EXCEL_CATALOG_DIR="$fresh_dir/sources" \
.venv/bin/python -m web