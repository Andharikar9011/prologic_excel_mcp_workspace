"""Opt-in acceptance test with real LibreOffice and synthetic costing inputs."""

import asyncio
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from shutil import which
from zipfile import ZipFile

import httpx
from openpyxl import Workbook, load_workbook
import pytest

from excel import workbook_engine
from product_retrieval.registry import SourceRegistry, workbook_hash
from web.app import create_app
from web.mappings import SAMPLE

DEMO = Path(__file__).parent / "data" / "demo"

pytestmark = pytest.mark.skipif(
    os.environ.get("COSTING_TEST_LIBREOFFICE") != "1" or not (which("libreoffice") or which("soffice")),
    reason="set COSTING_TEST_LIBREOFFICE=1 on a host that can run LibreOffice",
)


def make_workbook(rows=None):
    book = Workbook()
    if rows is None:
        sample = load_workbook(SAMPLE)
        try:
            book._external_links.append(deepcopy(sample._external_links[3]))
        finally:
            sample.close()
        sheet = book.active
        sheet.title = "Demo costing"
        sheet["E39"] = "='[1]8. Technical comparison'!L120"
        sheet["B6"] = "=B4*B5*E39"
    else:
        for row in rows:
            book.active.append(row)
    output = BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()


def test_acceptance_rfq_to_download(tmp_path, monkeypatch):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    monkeypatch.setattr(workbook_engine, "SESSION_DIR", sessions)
    registry = SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources")
    app = create_app(registry)
    template_data = make_workbook()

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            async def post(path, payload, expected=200):
                response = await client.post(path, json=payload)
                assert response.status_code == expected, response.text
                return response.json()

            async def upload(kind, filename, content):
                response = await client.post("/api/uploads", params={"kind": kind, "filename": filename},
                                             headers={"Content-Type": "application/octet-stream"}, content=content)
                assert response.status_code == 201, response.text
                return response.json()

            template = await upload("template", "synthetic-costing.xlsx", template_data)
            instructions = await upload("instructions", "demo.txt", b"Follow the reviewed synthetic cell mapping.")
            rfq = await upload("rfq", "acceptance-rfq.xlsx", make_workbook([
                ("Field", "Value", "Unit"), ("Slat length", 950, "mm"), ("Conveyor length", 80, "m"),
                ("Sensor quantity", 2, "each"), ("Requested catalog model", "DEMO-SEN-20", ""),
            ]))
            context = {"template_id": template["upload_id"], "rfq_id": rfq["upload_id"]}
            fields = [
                {"label": label, "sheet": "Demo costing", "cell": cell, "role": role, "unit": unit}
                for label, cell, role, unit in [
                    ("Slat length", "B2", "input", "mm"), ("Conveyor length", "B3", "input", "m"),
                    ("Sensor quantity", "B4", "input", "each"), ("Sensor rate", "B5", "rate", "each"),
                    ("Test total", "B6", "output", "INR"),
                ]
            ]
            mapping = await post("/api/mappings/draft", {
                "template_id": context["template_id"], "instructions_id": instructions["upload_id"], "fields": fields,
            }, 201)
            await post("/api/mappings/dependencies", {
                "template_id": context["template_id"], "sheet": "Demo costing", "cell": "E39",
                "value": "2.5", "unit": "dimensionless",
            })
            first = await upload("catalog", "demo-a.xlsx", (DEMO / "DEMO_Cost_Centre_A.xlsx").read_bytes())
            second = await upload("catalog", "demo-b.xlsx", make_workbook([
                ("Item", "SKU", "Company", "Unit code", "ISO", "Rate"),
                ("Inductive sensor 20 mm", "DEMO-SEN-20", "Demo Components", "each", "INR", 1490),
            ]))
            await post("/api/catalogs/register", {
                "file": "upload:" + first["upload_id"], "source_id": "demo-a", "name": "Demo A",
            }, 201)
            await post("/api/catalogs/register", {
                "file": "upload:" + second["upload_id"], "source_id": "demo-b", "name": "Demo B",
                "sheets": [{"sheet_name": "Sheet", "header_row": 1, "columns": {
                    "product_name": 1, "model": 2, "manufacturer": 3, "unit": 4, "currency": 5, "unit_price": 6,
                }}],
            }, 201)
            review = await post("/api/rfq/extract", context)
            assert [field["candidates"][0]["cell"] for field in review["fields"]] == ["B2", "B3", "B4"]
            model = "DEMO-SEN-20"
            search = await client.get("/api/catalogs/search", params={"query": model})
            matches = [item for item in search.json()["results"] if item["match_type"] == "exact"]
            assert {item["price"] for item in matches} == {"1250", "1490"}
            chosen = next(item for item in matches if item["source"]["source_id"] == "demo-b")
            approval = await post("/api/rfq/prices", {
                **context, "query": model, "mapping_version": mapping["version"],
                "record_id": chosen["record_id"], "catalog_sha256": chosen["source"]["sha256"],
            }, 201)
            pending = await post("/api/runs/review", context)
            assert pending["blockers"]  # A recorded catalog approval still needs a destination assignment.
            context["prices"] = {"Demo costing!B5": approval["approval_id"]}
            complete = await post("/api/runs/review", context)
            assert complete["blockers"] == []
            run = await post("/api/runs/approve", {**context, "fingerprint": complete["fingerprint"]}, 201)
            endpoint = f'/api/runs/{run["run_id"]}'
            await post(endpoint + "/calculate", {}, 202)
            progress = (await client.get(endpoint + "/calculate")).json()
            assert progress["status"] == "completed", progress
            assert progress["result"]["outputs"]["Demo costing"]["B6"]["value"] == 7450
            assert (await client.get("/api/runs")).json()["runs"][0]["status"] == "completed"

            response = await client.get(endpoint + "/download/bundle")
            assert response.status_code == 200, response.text
            with ZipFile(BytesIO(response.content)) as bundle:
                workbook = bundle.read(f'costing-run-{run["run_id"]}.xlsx')
                audit = json.loads(bundle.read(f'costing-run-{run["run_id"]}-audit.json'))
                assert any(name.startswith("approved-sources/") for name in bundle.namelist())
            assert audit["artifacts"]["workbook"]["sha256"] == sha256(workbook).hexdigest()
            assert audit["approved_inputs"]["catalog_rates"][0]["product"]["source"]["excel_row"] == 2
            values = load_workbook(BytesIO(workbook), data_only=True)
            formulas = load_workbook(BytesIO(workbook), data_only=False)
            try:
                assert values["Demo costing"]["E39"].value == 2.5
                assert values["Demo costing"]["B6"].value == 7450
                assert formulas["Demo costing"]["B6"].value == "=B4*B5*E39"
                assert formulas["Demo costing"]["E39"].value.endswith("!L120")
            finally:
                values.close()
                formulas.close()
            assert workbook_hash(app.state.uploads.path(template)) == sha256(template_data).hexdigest()

    asyncio.run(exercise())
