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


def test_compare_two_conveyor_demo_rfqs(tmp_path, monkeypatch):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    monkeypatch.setattr(workbook_engine, "SESSION_DIR", sessions)
    app = create_app(SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources"))
    before = workbook_hash(SAMPLE)

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            async def post(path, data, code):
                response = await client.post(path, json=data)
                assert response.status_code == code, response.text
                return response.json()

            instructions = await client.post(
                "/api/uploads", params={"kind": "instructions", "filename": "demo-process.txt"},
                headers={"Content-Type": "application/octet-stream"},
                content=b"Use the reviewed conveyor demo mapping for this test.",
            )
            assert instructions.status_code == 201
            instructions_id = instructions.json()["upload_id"]
            mapping = (await client.get("/api/mappings/draft", params={"preset": "conveyor-demo"})).json()
            await post("/api/mappings/draft", {
                "template_id": "sample", "fields": mapping["fields"], "instructions_id": instructions_id,
            }, 201)
            await post("/api/mappings/dependencies", {
                "template_id": "sample", "sheet": "Calculation sheet", "cell": "E39",
                "value": "2.5151312086203665", "unit": "dimensionless",
            }, 200)
            for suffix in ("002", "003"):
                path = DEMO / f"DEMO_RFQ-{suffix}_Conveyor_and_Motor.xlsx"
                uploaded = await client.post(
                    "/api/uploads", params={"kind": "rfq", "filename": path.name},
                    headers={"Content-Type": "application/octet-stream"}, content=path.read_bytes(),
                )
                assert uploaded.status_code == 201, uploaded.text
                rfq_id = uploaded.json()["upload_id"]
                nodes = [
                    {"id": kind, "kind": kind, "x": index * 100, "y": 50,
                     "ref": {"rfq": rfq_id, "template": "sample", "instructions": instructions_id}.get(kind, "")}
                    for index, kind in enumerate(("rfq", "template", "instructions", "analyzer", "approval", "engine", "output"))
                ]
                links = [
                    ("rfq", "analyzer"), ("template", "analyzer"), ("instructions", "analyzer"), ("analyzer", "approval"),
                    ("approval", "engine"), ("engine", "output"),
                ]
                graph = {"name": f"Demo {suffix}", "nodes": nodes,
                         "edges": [{"source": source, "target": target} for source, target in links]}
                invalid = {**graph, "edges": [
                    edge for edge in graph["edges"] if edge != {"source": "approval", "target": "engine"}
                ] + [{"source": "output", "target": "engine"}]}
                checked = await post("/api/workflows/validate", invalid, 200)
                assert checked["plan"] is None and len(checked["errors"]) == 2
                saved = await post("/api/workflows", graph, 201)
                assert saved["plan"]["instructions_id"] == instructions_id
                workflow_id = saved["workflow_id"]
                reopened = await client.get(f"/api/workflows/{workflow_id}")
                assert reopened.json()["plan"] == saved["plan"]
                context = {key: saved["plan"][key] for key in ("template_id", "rfq_id", "workflow")}
                context["workflow_id"] = workflow_id
                review = await post("/api/runs/review", context, 200)
                assert review["blockers"] == []
                approved = await post("/api/runs/approve", {**context, "fingerprint": review["fingerprint"]}, 201)
                run_path = f'/api/runs/{approved["run_id"]}'
                await post(run_path + "/calculate", {}, 202)
                result = (await client.get(run_path + "/calculate")).json()
                assert result["status"] == "completed", result
                assert (await client.get(run_path + "/download/bundle")).status_code == 200
            runs = (await client.get("/api/runs")).json()["runs"]
            first, second = reversed(runs)
            for run, expected in [(first, (950, 23.42, 4836776.36)), (second, (1000, 26.09, 4892825.36))]:
                assert float(next(item["value"] for item in run["inputs"] if item["cell"] == "H13")) == expected[0]
                outputs = run["result"]["outputs"]
                assert round(outputs["Calculation sheet"]["E74"]["value"], 2) == expected[1]
                assert round(outputs["Slat Conveyor_Costing_Summary"]["L23"]["value"], 2) == expected[2]

    asyncio.run(exercise())
    assert workbook_hash(SAMPLE) == before


def test_ai_costing_approval_and_both_missing_value_sources(tmp_path, monkeypatch):
    from test_rfq_analysis import workbook_bytes

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    monkeypatch.setattr(workbook_engine, "SESSION_DIR", sessions)
    app = create_app(SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources"))
    template_data = workbook_bytes("mm")

    async def exercise():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            async def post(path, data, status=200):
                response = await client.post(path, json=data)
                assert response.status_code == status, response.text
                return response.json()

            async def upload(kind, filename, data):
                response = await client.post("/api/uploads", params={"kind": kind, "filename": filename},
                                             headers={"Content-Type": "application/octet-stream"}, content=data)
                assert response.status_code == 201, response.text
                return response.json()["upload_id"]

            template = await upload("template", "costing.xlsx", template_data)
            rfq = await upload("rfq", "requirements.txt", b"EMS job\nTrack length: 2.1 m\nNominal load: 450 kg\nPeak load: 700 kg\n")
            await post("/api/mappings/draft", {"template_id": template, "fields": [
                {"label": "Total", "sheet": "Input", "cell": "C3", "role": "output"},
                {"label": "Carrier rate", "sheet": "Input", "cell": "C4", "role": "rate", "unit": "each"},
            ]}, 201)
            extraction = await post(f"/api/analysis/rfqs/{rfq}/extractions", {"provider": "test", "items": [
                {"id": "ems", "name": "EMS", "proposed_family": "EMS",
                 "citations": [{"location": "line 1", "quote": "EMS job"}], "requirements": [
                     {"id": "length", "label": "Track length", "candidates": [
                         {"number": "2.1", "unit": "m", "citations": [{"location": "line 2", "quote": "2.1 m"}]},
                     ]},
                     {"id": "load", "label": "Carrier load", "question": "Which load should be used?", "candidates": [
                             {"number": str(value), "unit": "kg", "citations": [
                                 {"location": f"line {line}", "quote": f"{value} kg"},
                             ]} for line, value in ((3, 450), (4, 700))
                         ]},
                 ]},
            ]}, 201)
            proposal = await post(f'/api/analysis/extractions/{extraction["extraction_id"]}/mappings', {
                "template_id": template, "item_id": "ems", "proposed_family": "EMS", "fields": [
                    {"requirement_id": "length", "sheet": "Input", "cell": "C1", "label_cell": "A1",
                     "unit_cell": "B1", "expected_unit": "mm"},
                    {"requirement_id": "load", "sheet": "Input", "cell": "C2", "label_cell": "A2",
                     "unit_cell": "B2", "expected_unit": "g"},
                ],
            }, 201)
            rate = {"kind": "manual", "name": "Approved carrier price", "value": "125", "unit": "each",
                    "currency": "USD"}
            context = {"rfq_id": rfq, "template_id": template, "ai": {
                "proposal_id": proposal["proposal_id"], "resolutions": {"Input!C4": rate},
            }}
            pending = await post("/api/runs/review", context)
            assert pending["fields"][0]["candidates"][0]["value"] == "2100"
            assert pending["fields"][1]["requires_destination_unit"]
            assert pending["blockers"] == [
                "Carrier load (Input!C2): Confirm the workbook destination unit in the review dialog.",
            ]
            await post("/api/runs/approve", {**context, "fingerprint": pending["fingerprint"]}, 400)
            supplement = await upload("supplement", "load.xlsx", make_workbook([("Carrier load", 500, "kg")]))
            other = await upload("supplement", "notes.xlsx", make_workbook([("Other value", 1)]))
            values = (await client.get(f"/api/analysis/supplements/{supplement}/values",
                                       params={"query": "Carrier load"})).json()["values"]
            assert [(item["cell"], item["value"]) for item in values] == [("B1", "500")]
            manual = {"kind": "manual", "name": "Approved carrier load", "value": "750", "unit": "kg"}
            cited = {"kind": "supplement", "upload_id": supplement, "sheet": "Sheet", "cell": "B1", "unit": "kg"}
            context["ai"]["resolutions"]["Input!C2"] = manual
            assert (await post("/api/runs/review", context))["blockers"] == pending["blockers"]
            context["ai"]["destination_units"] = {"Input!C2": "kg"}
            rfq_choice = {"kind": "rfq", "candidate": 1}
            for choice, extras, expected in ((cited, [supplement, other], 2600), (manual, [], 2850),
                                             (rfq_choice, [], 2800)):
                context["ai"].update(resolutions={"Input!C2": choice, "Input!C4": rate},
                                     supplementary_uploads=extras)
                preview = await post("/api/runs/review", context)
                assert preview["blockers"] == []
                await post("/api/runs/approve", {**context, "fingerprint": pending["fingerprint"]}, 400)
                run = await post("/api/runs/approve", {**context, "fingerprint": preview["fingerprint"]}, 201)
                path = f'/api/runs/{run["run_id"]}'
                await post(path + "/calculate", {}, 202)
                progress = (await client.get(path + "/calculate")).json()
                assert progress["status"] == "completed", progress
                response = await client.get(path + "/download/bundle")
                assert response.status_code == 200, response.text
                with ZipFile(BytesIO(response.content)) as bundle:
                    audit = json.loads(bundle.read(f'costing-run-{run["run_id"]}-audit.json'))
                    workbook = bundle.read(f'costing-run-{run["run_id"]}.xlsx')
                approved = audit["approved_inputs"]
                assert {source["upload_id"] for source in approved["ai_review"]["supplementary_sources"]} == set(extras)
                assert approved["fields"][1]["confirmed_destination_unit"] == "kg"
                source = approved["fields"][1]["candidates"][0]
                assert source["kind"] == choice["kind"]
                if extras:
                    assert (source["filename"], source["sheet"], source["cell"]) == ("load.xlsx", "Sheet", "B1")
                elif source["kind"] == "manual":
                    assert (source["name"], source["type"]) == ("Approved carrier load", "variable_value")
                else:
                    assert source["citations"] == [{"location": "line 4", "quote": "700 kg"}]
                approved_rate = approved["catalog_rates"][0]["resolution"]
                assert (approved_rate["type"], approved_rate["currency"]) == ("product_value", "USD")
                values = load_workbook(BytesIO(workbook), data_only=True)
                formulas = load_workbook(BytesIO(workbook), data_only=False)
                try:
                    assert values["Input"]["C3"].value == expected
                    assert values["Input"]["C4"].value == 125
                    assert formulas["Input"]["C3"].value == "=SUM(C1:C2)"
                finally:
                    values.close()
                    formulas.close()
            assert app.state.uploads.path(app.state.uploads.get(template, "template")).read_bytes() == template_data

    asyncio.run(exercise())
