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
                content=b"Enter the reviewed slat length, then verify the motor power for this demo.",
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
                rfq_bytes = BytesIO(path.read_bytes())
                if suffix == "002":
                    with BytesIO() as edited:
                        book = load_workbook(rfq_bytes)
                        try:
                            book["RFQ"]["B4"] = None
                            book.save(edited)
                            rfq_bytes = BytesIO(edited.getvalue())
                        finally:
                            book.close()
                uploaded = await client.post(
                    "/api/uploads", params={"kind": "rfq", "filename": path.name},
                    headers={"Content-Type": "application/octet-stream"}, content=rfq_bytes.getvalue(),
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
                process_url = f"/api/workflows/{workflow_id}/process-plan"
                source = (await client.get(process_url)).json()
                citation = [{"location": "line 1", "quote": "Enter the reviewed slat length, then verify the motor power for this demo."}]
                slat = {"sheet": "Slat Conveyor_Costing_Summary", "cell": "H13"}
                process = await post(process_url, {
                    "expected_version": 0, "instructions_sha256": source["instructions"]["sha256"],
                    "template_sha256": source["template_sha256"], "steps": [
                        {"title": "Enter slat length", "action": "Use the reviewed length.", "writes": [slat],
                         "reads": [{"sheet": "Calculation sheet", "cell": "E9"}], "citations": citation},
                        {"title": "Verify motor power", "action": "Review the motor power shown.",
                         "reads": [{"sheet": "Calculation sheet", "cell": "E74"}], "citations": citation,
                         "decision": "Confirm the motor power for this demo." if suffix == "002" else ""},
                    ],
                }, 201)
                assert process["version"] == 1
                context = {key: saved["plan"][key] for key in ("template_id", "rfq_id", "workflow")}
                context["workflow_id"] = workflow_id
                context["workbook_review"] = {"keep_remaining": True}
                review = await post("/api/runs/review", context, 200)
                assert review["blockers"] == []
                assert review["process_plan"]["instructions"]["filename"] == "demo-process.txt"
                assert review["process_plan"]["version"] == 1
                approved = await post("/api/runs/approve", {**context, "fingerprint": review["fingerprint"]}, 201)
                run_path = f'/api/runs/{approved["run_id"]}'
                await post(run_path + "/calculate", {}, 202)
                if suffix == "002":
                    target = "Slat Conveyor_Costing_Summary!H13"
                    pending = (await client.get(run_path + "/calculate")).json()
                    assert pending["status"] == "paused", pending
                    assert pending["result"]["process_step"]["step"] == 1
                    assert pending["result"]["missing_values"] == [target]
                    assert pending["result"]["input_units"][target] == "mm"
                    assert pending["result"]["reads"] == [{"cell": "Calculation sheet!E9", "value": 12}]
                    assert (await post(run_path + "/calculate", {}, 200))["status"] == "paused"
                    assert (await client.get(run_path + "/download/workbook")).status_code == 409
                    values = {target: {"action": "change", "kind": "number", "value": "950"}}
                    await post(run_path + "/resume", {"step": 2, "values": values}, 400)
                    await post(run_path + "/resume", {
                        "step": 1, "values": {target: {"action": "change", "kind": "text", "value": "950"}},
                    }, 400)
                    await post(run_path + "/resume", {"step": 1, "values": values}, 202)
                    pending = (await client.get(run_path + "/calculate")).json()
                    assert pending["status"] == "paused", pending
                    assert pending["result"]["process_step"]["step"] == 2
                    assert pending["result"]["completed_steps"][0]["writes"][target]["value"] == "950"
                    assert round(pending["result"]["reads"][0]["value"], 2) == 23.42
                    await post(run_path + "/resume", {"step": 2}, 400)
                    await post(run_path + "/resume", {"step": 2, "confirmed": True, "note": "Reviewed demo motor power."}, 202)
                result = (await client.get(run_path + "/calculate")).json()
                assert result["status"] == "completed", result
                bundle = await client.get(run_path + "/download/bundle")
                assert bundle.status_code == 200
                with ZipFile(BytesIO(bundle.content)) as archive:
                    audit = json.loads(archive.read(f'costing-run-{approved["run_id"]}-audit.json'))
                    workbook = load_workbook(BytesIO(archive.read(audit["artifacts"]["workbook"]["filename"])))
                    try:
                        assert workbook[slat["sheet"]][slat["cell"]].value == (950 if suffix == "002" else 1000)
                        assert workbook["Calculation sheet"]["E74"].data_type == "f"
                    finally:
                        workbook.close()
                assert audit["approved_inputs"]["process_plan"] == review["process_plan"]
                steps = audit["calculation"]["process_steps"]
                assert [step["step"] for step in steps] == [1, 2]
                if suffix == "002":
                    assert steps[1]["confirmed"]
                    assert steps[1]["note"] == "Reviewed demo motor power."
            runs = (await client.get("/api/runs")).json()["runs"]
            first, second = reversed(runs)
            for run, expected in [(first, (23.42, 4836776.36)), (second, (26.09, 4892825.36))]:
                outputs = run["result"]["outputs"]
                assert round(outputs["Calculation sheet"]["E74"]["value"], 2) == expected[0]
                assert round(outputs["Slat Conveyor_Costing_Summary"]["L23"]["value"], 2) == expected[1]

    asyncio.run(exercise())
    assert workbook_hash(SAMPLE) == before


def test_ai_costing_approval_and_both_missing_value_sources(tmp_path, monkeypatch):
    from test_rfq_analysis import workbook_bytes

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    monkeypatch.setattr(workbook_engine, "SESSION_DIR", sessions)
    app = create_app(SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources"))
    source_book = load_workbook(BytesIO(workbook_bytes("mm")))
    sheet = source_book["Input"]
    sheet["C5"] = 3
    sheet["C6"] = 4
    sheet["C7"] = "=SUM(C5:C6,C8)"
    source_book.create_sheet("Summary")["B1"] = "=Input!C7+Input!C5"
    file = BytesIO()
    source_book.save(file)
    source_book.close()
    template_data = file.getvalue()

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
            rfq = await upload("rfq", "requirements.txt", b"EMS job\nPitch: 300 mm\nNominal load: 450 kg\nPeak load: 700 kg\nNumber of stations: 7\n")
            await post("/api/mappings/draft", {"template_id": template, "fields": [
                {"label": "Total", "sheet": "Input", "cell": "C3", "role": "output"},
                {"label": "Workbook inputs total", "sheet": "Summary", "cell": "B1", "role": "output"},
                {"label": "Carrier rate", "sheet": "Input", "cell": "C4", "role": "rate", "unit": "each"},
            ]}, 201)
            extraction = await post(f"/api/analysis/rfqs/{rfq}/extractions", {"provider": "test", "items": [
                {"id": "ems", "name": "EMS", "proposed_family": "EMS",
                 "citations": [{"location": "line 1", "quote": "EMS job"}], "requirements": [
                     {"id": "pitch", "label": "Pitch", "candidates": [
                         {"number": "300", "unit": "mm", "citations": [{"location": "line 2", "quote": "300 mm"}]},
                     ]},
                     {"id": "stations", "label": "Number of stations", "candidates": [
                         {"number": "7", "citations": [{"location": "line 5", "quote": "Number of stations: 7"}]},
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
                    {"requirement_id": "load", "sheet": "Input", "cell": "C2", "label_cell": "A2",
                     "unit_cell": "B2", "expected_unit": "g"},
                ], "derived_fields": [
                    {"label": "Track length", "sheet": "Input", "cell": "C1", "label_cell": "A1",
                     "unit_cell": "B1", "expected_unit": "mm", "expression": "([Number of stations] * [Pitch]) + [constant:End allowance]",
                     "constants": {"End allowance": {"value": "20", "unit": "mm"}},
                     "operand_units": {"stations": "each"}},
                ],
            }, 201)
            rate = {"kind": "manual", "name": "Approved carrier price", "value": "125", "unit": "each",
                    "currency": "USD"}
            context = {"rfq_id": rfq, "template_id": template, "ai": {
                "proposal_id": proposal["proposal_id"], "resolutions": {"Input!C4": rate},
            }}
            pending = await post("/api/runs/review", context)
            by_cell = {field["target_cell"]: field for field in pending["fields"]}
            calculated = by_cell["C1"]["candidates"][0]
            assert calculated["value"] == "2120"
            assert calculated["kind"] == "formula"
            assert calculated["constants"] == [
                {"name": "End allowance", "value": "20", "unit": "mm", "source": "operator"},
            ]
            assert calculated["operands"][0]["cited_unit"] == ""
            assert calculated["operands"][0]["unit"] == "each"
            assert pending["ai_review"]["unmapped_requirements"] == []
            assert by_cell["C2"]["requires_destination_unit"]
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
            context["workbook_review"] = {"keep_remaining": True, "choices": {
                "Input!C5": {"action": "keep"},
                "Input!C6": {"action": "change", "value": "10", "kind": "number"},
            }}
            inspected = await post("/api/runs/review", context)
            discovered = {entry["key"]: entry for entry in inspected["workbook_inputs"]}
            assert "Input!C7" not in discovered
            assert discovered["Input!C8"]["kind"] == "blank"
            assert discovered["Input!C5"]["value"] == 3 and discovered["Input!C5"]["decision"] == "keep"
            assert discovered["Input!C6"]["value"] == 4 and discovered["Input!C6"]["decision"] == "change"
            rfq_choice = {"kind": "rfq", "candidate": 1}
            for choice, extras, expected in ((cited, [supplement, other], 2620), (manual, [], 2870),
                                             (rfq_choice, [], 2820)):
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
                decisions = approved["workbook_values"]["decisions"]
                assert [(entry["key"], entry["action"], entry["original_value"]) for entry in decisions] == [
                    ("Input!C5", "keep", 3), ("Input!C6", "change", 4),
                ]
                assert {source["upload_id"] for source in approved["ai_review"]["supplementary_sources"]} == set(extras)
                approved_cells = {field["target_cell"]: field for field in approved["fields"]}
                assert approved_cells["C1"]["candidates"][0] == calculated
                assert approved_cells["C2"]["confirmed_destination_unit"] == "kg"
                source = approved_cells["C2"]["candidates"][0]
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
                    assert formulas["Input"]["C1"].value == 2120
                    assert formulas["Input"]["C3"].value == "=SUM(C1:C2)"
                    assert formulas["Input"]["C7"].value == "=SUM(C5:C6,C8)"
                    assert values["Input"]["C5"].value == 3
                    assert values["Input"]["C6"].value == 10
                    assert values["Summary"]["B1"].value == 16
                finally:
                    values.close()
                    formulas.close()
            assert app.state.uploads.path(app.state.uploads.get(template, "template")).read_bytes() == template_data

    asyncio.run(exercise())


def test_rfq_job_calculates_selected_products_and_retries_one(tmp_path, monkeypatch):
    from test_rfq_analysis import workbook_bytes

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    monkeypatch.setattr(workbook_engine, "SESSION_DIR", sessions)
    app = create_app(SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources"))
    recalculate = workbook_engine.recalculate
    calls = []

    def fail_second_once(session_id):
        calls.append(session_id)
        if len(calls) == 2:
            return {"success": False, "error": "Synthetic temporary calculation failure"}
        return recalculate(session_id)

    monkeypatch.setattr(workbook_engine, "recalculate", fail_second_once)

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            async def post(path, payload, status=200):
                response = await client.post(path, json=payload)
                assert response.status_code == status, response.text
                return response.json()

            async def upload(kind, name, contents):
                reply = await client.post("/api/uploads", params={"kind": kind, "filename": name}, content=contents,
                                          headers={"Content-Type": "application/octet-stream"})
                assert reply.status_code == 201, reply.text
                return reply.json()["upload_id"]

            rfq = await upload("rfq", "products.txt", b"Slat conveyor 2 m\nEMS 3 m\nTransfer car\n")
            products = [
                {"id": item, "name": name, "citations": [{"location": f"line {line}", "quote": name}],
                 "requirements": [{"id": item + "-length", "label": "Track length", "candidates": [
                     {"number": str(length), "unit": "m", "citations": [
                         {"location": f"line {line}", "quote": f"{length} m"},
                     ]},
                 ]}] if length else []}
                for line, (item, name, length) in enumerate(
                    (("slat", "Slat conveyor", 2), ("ems", "EMS", 3), ("transfer", "Transfer car", 0)), 1)
            ]
            extraction = await post(f"/api/analysis/rfqs/{rfq}/extractions",
                                    {"provider": "test", "items": products}, 201)
            job = await post("/api/rfq-jobs", {"extraction_id": extraction["extraction_id"]}, 201)
            path = f'/api/rfq-jobs/{job["job_id"]}'
            selected = []
            drafts = []
            different_rfq = await upload("rfq", "previous.txt", b"An earlier job")
            for item, unit in (("slat", "mm"), ("ems", "m")):
                template_id = await upload("template", f"{item}.xlsx", workbook_bytes(unit))
                await post("/api/mappings/draft", {"template_id": template_id, "fields": [
                    {"label": "Total", "sheet": "Input", "cell": "C3", "role": "output"},
                ]}, 201)
                refs = {"rfq": different_rfq if item == "slat" else "", "template": template_id}
                workflow_path = "/api/workflows" if item == "slat" else "/api/workflows?reusable=1"
                workflow = await post(workflow_path, {
                    "name": item, "nodes": [{"id": kind, "kind": kind, "x": 0, "y": 0, "ref": refs.get(kind, "")}
                        for kind in ("rfq", "template", "analyzer", "approval", "engine", "output")],
                    "edges": [{"source": left, "target": right} for left, right in (
                        ("rfq", "analyzer"), ("template", "analyzer"), ("analyzer", "approval"),
                        ("approval", "engine"), ("engine", "output"),
                    )],
                }, 201)
                job = await post(f"{path}/items/{item}/assignment", {
                    "workflow_id": workflow["workflow_id"], "revision": job["revision"],
                })
                proposal = await post(f'/api/analysis/extractions/{extraction["extraction_id"]}/mappings', {
                    "template_id": template_id, "item_id": item, "proposed_family": item, "fields": [
                        {"requirement_id": item + "-length", "sheet": "Input", "cell": "C1",
                         "label_cell": "A1", "unit_cell": "B1", "expected_unit": unit},
                    ],
                }, 201)
                drafts.append({
                    "template_id": template_id, "item_id": item, "proposed_family": item,
                    "fields": [
                        {"requirement_id": item + "-length", "sheet": "Input", "cell": "C1",
                         "label_cell": "A1", "unit_cell": "B1", "expected_unit": unit},
                    ],
                    "derived_fields": [{
                        "label": "Shared length", "sheet": "Input", "cell": "C4",
                        "label_cell": "A1", "unit_cell": "B1", "expected_unit": unit,
                        "source_item_id": "slat", "expression": "square(sqrt(4)) * [Track length]",
                    }],
                })
                review = {"item_id": item, "ai": {"proposal_id": proposal["proposal_id"]}}
                preview = await post(path + "/review", review)
                assert not preview["blockers"]
                selected.append({**review, "fingerprint": preview["fingerprint"]})

            endpoint = f'/api/analysis/extractions/{extraction["extraction_id"]}/mapping-batch'
            invalid = {**drafts[1], "derived_fields": [{**drafts[1]["derived_fields"][0], "cell": "C3"}]}
            await post(endpoint, {"mappings": [drafts[0], invalid]}, 400)
            mapped = await post(endpoint, {"mappings": drafts}, 201)
            assert [draft["version"] for draft in mapped["mappings"]] == [2, 2]
            for entry, draft in zip(selected, mapped["mappings"]):
                entry["ai"]["proposal_id"] = draft["proposal_id"]
                preview = await post(path + "/review", {"item_id": entry["item_id"], "ai": entry["ai"]})
                assert not preview["blockers"]
                entry["fingerprint"] = preview["fingerprint"]
            await post(path + "/calculate", {"products": [selected[0], {**selected[1], "fingerprint": "0" * 64}]}, 400)
            assert not calls
            assert [item["status"] for item in (await client.get(path)).json()["items"]] == [
                "needs_review", "needs_review", "needs_workflow",
            ]
            batch = await post(path + "/calculate", {"products": selected}, 202)
            assert [product["status"] for product in batch["products"]] == ["queued", "queued"]
            await post(path + "/calculate", {"products": selected}, 202)
            assert len(calls) == 2
            assert [item["status"] for item in (await client.get(path)).json()["items"]] == [
                "completed", "failed", "needs_workflow",
            ]
            partial = await client.get(path + "/download")
            assert partial.status_code == 200
            with ZipFile(BytesIO(partial.content)) as archive:
                summary = json.loads(archive.read("rfq-job-summary.json"))
                assert summary["status"] == "partially_costed"
                assert [i["id"] for i in summary["products"] if "workbook" in i] == ["slat"]

            await post(path + "/items/ems/retry", {}, 202)
            assert len(calls) == 3
            exported = await client.get(path + "/download")
            assert exported.status_code == 200
            with ZipFile(BytesIO(exported.content)) as archive:
                summary = json.loads(archive.read("rfq-job-summary.json"))
                assert [item["status"] for item in summary["products"]] == ["completed", "completed", "needs_workflow"]
                for item, expected in zip(summary["products"][:2], (2000, 3)):
                    audit = json.loads(archive.read(item["audit"]))
                    assert audit["approved_inputs"]["job_product"] == {"job_id": job["job_id"], "item_id": item["id"]}
                    with BytesIO(archive.read(item["workbook"])) as data:
                        book = load_workbook(data, data_only=True)
                        assert book["Input"]["C3"].value == expected
                        assert book["Input"]["C4"].value == (8000 if item["id"] == "slat" else 8)
                        book.close()

    asyncio.run(exercise())


def test_comau_shared_workbook_acceptance(tmp_path, monkeypatch):
    """Verify reviewed reference cases without making business decisions for other lines."""
    names = ("COSTING_COMAU_RFQ", "COSTING_COMAU_TEMPLATE")
    if not all(os.environ.get(name) for name in names):
        pytest.skip("Set COSTING_COMAU_RFQ and COSTING_COMAU_TEMPLATE to run the Comau workbook check.")
    rfq_file, source = (Path(os.environ[name]) for name in names)
    original_hashes = [workbook_hash(path) for path in (rfq_file, source)]
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    monkeypatch.setattr(workbook_engine, "SESSION_DIR", sessions)
    app = create_app(SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources"))

    benchmarks = [
        ("1.2", [7], "198816.493524"),
        ("1.5", [28], "207952.667048"),
        ("2", [9, 19, 37, 42], "210025.067048"),
        ("3", [31], "224062.600572"),
        ("5.2", [10, 15, 23, 29, 35, 40, 47, 52], "254966.62762"),
    ]
    turn_tables = [("90", [18, 24, 30, 43], "786255.52762"), ("180", [8], "812177.02762")]

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            async def post(path, data, status=200):
                response = await client.post(path, json=data)
                assert response.status_code == status, response.text
                return response.json()

            async def upload(kind, file):
                response = await client.post("/api/uploads", params={"kind": kind, "filename": file.name},
                                             headers={"Content-Type": "application/octet-stream"},
                                             content=file.read_bytes())
                assert response.status_code == 201, response.text
                return response.json()["upload_id"]

            rfq_id = await upload("rfq", rfq_file)
            template_id = await upload("template", source)
            job = await post("/api/rfq-jobs/from-spreadsheet", {"rfq_id": rfq_id, "layout": {
                "sheet": "Tool_List", "first_row": 5, "last_row": 55, "description": "D", "quantity": "E",
                "heading_rows": [5, 13, 21, 26, 33, 39, 45, 50],
            }}, 201)
            base = f'/api/rfq-jobs/{job["job_id"]}'
            mapping_path = f"/api/templates/{template_id}/calculators"

            def field(sheet, cell, label, unit, role="input"):
                return {"sheet": sheet, "cell": cell, "label": label, "role": role, "unit": unit}

            # The reference values compare raw workbook amounts. Currency is not inferred.
            await post(mapping_path, {"template_id": template_id, "template_sha256": original_hashes[1],
                "base_version": 0, "reviewed": True, "calculators": [
                    {"id": "prb", "label": "PRB", "fields": [
                        field("PRB", "D5", "Length", "m"), field("PRB", "D6", "Width", "mm"),
                        field("PRB", "E16", "Unit cost", "workbook cost unit", "output"),
                    ]},
                    {"id": "tt", "label": "Turn table", "fields": [
                        field("TT cost", "D5", "Radius", "m"), field("TT cost", "D6", "Angle", "degrees"),
                        field("TT cost", "E16", "Unit cost", "workbook cost unit", "output"),
                    ]},
                ], "products": [{"id": "tt-prb", "label": "Turn table plus PRB", "components": [
                    {"calculator_id": "tt", "count": 1}, {"calculator_id": "prb", "count": 1},
                ]}]}, 201)

            review_request = {"template_id": template_id, "mapping_version": 1}
            initial = await post(f"{base}/questionnaire", review_request)
            answers = []

            def answer(question, rows, choice, **values):
                answers.append({"question": question, "rows": rows, "choice": choice, **values})

            for length, rows, _ in benchmarks:
                answer("mapping", rows, "select", option="calculator:prb")
                answer("prb:PRB:D5", rows, "enter", value=length, unit="m")
                answer("prb:PRB:D6", rows, "enter", value="1300", unit="mm")
            for angle, rows, _ in turn_tables:
                answer("mapping", rows, "select", option="product:tt-prb")
                answer("tt:count", rows, "confirm")
                answer("prb:count", rows, "confirm")
                answer("tt:TT cost:D5", rows, "keep")
                answer("tt:TT cost:D6", rows, "enter", value=angle, unit="degrees")
                answer("prb:PRB:D5", rows, "enter", value="5.2", unit="m")
                answer("prb:PRB:D6", rows, "enter", value="1300", unit="mm")

            review = await post(f"{base}/questionnaire", {**review_request, "base_version": 0,
                "context": initial["context"], "answers": answers})
            result = await post(f"{base}/shared-calculation", {**review_request,
                "context": review["context"], "version": review["version"], "approved": True})
            assert result["blocked"] == []
            assert len(result["completed"]) == 7
            assert len(result["pending"]) == 23
            lookups = {line["row"]: group for group in result["completed"] for line in group["lines"]}
            for _, rows, expected in benchmarks + turn_tables:
                for row in rows:
                    group = lookups[row]
                    assert float(group["unit_cost"]) == pytest.approx(float(expected), abs=1e-6, rel=0)
                    assert [line["row"] for line in group["lines"]] == rows
            assert sum(int(line["quantity"]) for line in lookups[10]["lines"]) == 132
            from decimal import Decimal
            totals = [Decimal(line["extended_cost"]) for group in result["completed"] for line in group["lines"]]
            assert float(sum(totals)) == pytest.approx(43278873.458996, abs=1e-6, rel=0)

            export = await client.get(f'{base}/shared-calculation/{result["result_id"]}/download')
            assert export.status_code == 200, export.text
            from contextlib import closing
            with closing(load_workbook(BytesIO(export.content))) as book:
                assert book["PRB"]["E16"].value == "=G48"
                assert book["Costing Summary"].max_row == 54  # 51 RFQ lines, header, subtotal, exclusions.
                sheet = book["Costing Summary"]
                assert sheet["K3"].value == "Unresolved"  # RFQ row 6
                assert sheet["J7"].value == "=E7*H7"  # RFQ row 10
                assert sheet["G7"].hyperlink.location.startswith("'Finalized Calculations'!")
                assert "23" in sheet["D54"].value
                assert any("external workbook reference" in str(row[1]) for row in book["Costing Audit"].values)

    asyncio.run(exercise())
    assert [workbook_hash(path) for path in (rfq_file, source)] == original_hashes


def test_shared_checkpoint_reports_unrelated_errors_and_preserves_formulas(tmp_path, monkeypatch):
    from web.shared_calculation import run_component

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    monkeypatch.setattr(workbook_engine, "SESSION_DIR", sessions)
    source = tmp_path / "formula-check.xlsx"
    book = Workbook()
    sheet = book.active
    sheet["A1"] = 2
    sheet["B1"] = "=A1*3"
    sheet["C1"] = "=#REF!"
    sheet["D1"] = "=C1+1"
    book.save(source)
    book.close()
    digest = workbook_hash(source)

    def configuration(cell):
        return {"instructions_id": None,
                "outputs": [{"sheet": "Sheet", "cell": cell, "unit": "test"}],
                "inputs": [{"field": {"sheet": "Sheet", "cell": "A1"},
                            "decision": "enter", "value": "5"}]}

    result = run_component(source, digest, configuration("B1"))
    assert result["unit_cost"] == "15"
    assert {entry["cell"] for entry in result["other_formula_errors"]} >= {"C1", "D1"}
    with pytest.raises(ValueError, match="broken reference"):
        run_component(source, digest, configuration("D1"))
    assert workbook_hash(source) == digest
    assert not list(sessions.iterdir())
