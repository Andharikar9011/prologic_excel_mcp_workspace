import asyncio
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

import httpx
from openpyxl import Workbook

from product_retrieval.registry import SourceRegistry
from rfq_analysis.contracts import exact_conversion
from rfq_analysis.evidence import read_evidence
from web.app import create_app


def test_exact_conversions():
    assert exact_conversion(Decimal("210"), "m", "mm") == Decimal("210000")
    assert exact_conversion(Decimal("7.5"), "m/min", "mm/min") == Decimal("7500")
    assert exact_conversion(Decimal("90"), "s", "min") == Decimal("1.5")
    assert exact_conversion(Decimal("1"), "s", "min") is None
    assert exact_conversion(Decimal("8"), "JPH", "m/min") is None
    assert exact_conversion(Decimal("800"), "kg", "mm") is None
    assert exact_conversion(Decimal("800"), "", "kg") is None


def test_docx_citation_location(tmp_path):
    path = tmp_path / "ems.docx"
    with ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", """
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:body><w:p><w:r><w:t>Track data</w:t></w:r></w:p>
<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Track length</w:t></w:r></w:p></w:tc>
<w:tc><w:p><w:r><w:t>210 m</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
</w:body></w:document>""")
    excerpts = {item.location: item.text for item in read_evidence(path)}
    assert excerpts["paragraph 1"] == "Track data"
    assert excerpts["table 1 row 1"] == "Track length | 210 m"


def workbook_bytes(unit):
    book = Workbook()
    sheet = book.active
    sheet.title = "Input"
    sheet["A1"] = "Track length"
    sheet["B1"] = unit
    sheet["A2"] = "Carrier load"
    sheet["B2"] = "kg"
    sheet["A3"] = "Total"
    sheet["C3"] = "=SUM(C1:C2)"
    payload = BytesIO()
    book.save(payload)
    book.close()
    return payload.getvalue()


def test_extraction_is_saved_before_any_workbook_and_mapping_reuses_it(tmp_path):
    async def exercise():
        registry = SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources")
        app = create_app(registry)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            async def upload(kind, filename, content, replaces=None):
                params = {"kind": kind, "filename": filename}
                if replaces:
                    params["replaces"] = replaces
                reply = await client.post("/api/uploads", params=params, content=content,
                                          headers={"Content-Type": "application/octet-stream"})
                assert reply.status_code == 201, reply.text
                return reply.json()["upload_id"]

            rfq = await upload("rfq", "ems.txt", b"Electrified Monorail System\nTrack length: 210 m\nLoad: 500 kg\nLoad: 750 kg\n")
            rfq_url = f"/api/analysis/rfqs/{rfq}"
            evidence = (await client.get(rfq_url + "/evidence")).json()["evidence"]
            assert evidence[1] == {"location": "line 2", "text": "Track length: 210 m"}
            length_citation = {"location": "line 2", "quote": "210 m"}
            length = {"id": "length", "label": "Track length", "candidates": [
                {"number": "210", "unit": "m", "citations": [length_citation]},
            ]}
            proposal = {"provider": "test", "items": [
                {"id": "ems", "name": "EMS", "proposed_family": "EMS",
                 "citations": [{"location": "line 1", "quote": "Electrified Monorail System"}],
                 "requirements": [length, {
                     "id": "load", "label": "Carrier load", "question": "Which load does the workbook require?",
                     "candidates": [
                         {"number": str(n), "unit": "kg",
                          "citations": [{"location": f"line {line}", "quote": f"{n} kg"}]}
                         for n, line in ((500, 3), (750, 4))
                     ],
                 }]},
            ]}
            endpoint = rfq_url + "/extractions"
            length_citation["location"] = "line 9"
            assert (await client.post(endpoint, json=proposal)).status_code == 400
            length_citation["location"] = "line 2"
            saved = await client.post(endpoint, json=proposal)
            assert saved.status_code == 201, saved.text
            first = saved.json()
            assert first["version"] == 1
            assert not [item for item in app.state.uploads.list() if item["kind"] == "template"]
            assert (await client.post(endpoint, json=proposal)).json()["version"] == 2
            extracted = f'/api/analysis/extractions/{first["extraction_id"]}'
            assert (await client.get(extracted)).json()["extraction"] == first["extraction"]

            payload = workbook_bytes("mm")
            template_id = await upload("template", "ems.xlsx", payload)
            mapping = {"template_id": template_id, "item_id": "ems", "proposed_family": "EMS", "fields": [
                {"requirement_id": "length", "sheet": "Input", "cell": "C1", "label_cell": "A1",
                 "unit_cell": "B1", "expected_unit": "mm"},
                {"requirement_id": "load", "sheet": "Input", "cell": "C2", "label_cell": "A2",
                 "unit_cell": "B2", "expected_unit": "kg"},
            ]}
            mapped_endpoint = extracted + "/mappings"
            saved = await client.post(mapped_endpoint, json=mapping)
            assert saved.status_code == 201, saved.text
            result = saved.json()
            field = result["fields"][0]
            assert result["status"] == "draft"
            assert (field["original_value"], field["value"], field["automatic_conversion"]) == ("210", "210000", True)
            assert result["fields"][1]["status"] == "needs_review"
            assert (await client.get(f'/api/analysis/mappings/{result["proposal_id"]}')).json()["fields"] == result["fields"]
            mapping["fields"][0]["cell"] = "C3"
            denied = await client.post(mapped_endpoint, json=mapping)
            assert denied.status_code == 400
            assert "formula" in denied.json()["error"]
            mapping["fields"][0].update(cell="C1", expected_unit="cm")
            unverified = await client.post(mapped_endpoint, json=mapping)
            assert unverified.json()["fields"][0]["status"] == "needs_review"
            assert app.state.uploads.path(app.state.uploads.get(template_id, "template")).read_bytes() == payload

            mapping["template_id"] = await upload("template", "ems.xlsx", workbook_bytes("m"), replaces=template_id)
            mapping["fields"][0]["expected_unit"] = "m"
            remapped = await client.post(mapped_endpoint, json=mapping)
            assert remapped.status_code == 201, remapped.text
            assert remapped.json()["fields"][0]["value"] == "210"
            assert remapped.json()["version"] == 1

    asyncio.run(exercise())


def test_codex_routes_pass_evidence_and_save_generated_proposals(tmp_path):
    from rfq_analysis.contracts import Extraction, MappingProposal

    class DemoProvider:
        unit_cell = "B1"

        def extract(self, evidence):
            assert [(row.location, row.text) for row in evidence] == [
                ("line 1", "Quote one EMS."), ("line 2", "Track length: 210 m"),
            ]
            return Extraction.model_validate({"provider": "codex-test", "items": [{
                "id": "ems", "name": "EMS", "citations": [{"location": "line 1", "quote": "Quote one EMS."}],
                "requirements": [{"id": "track", "label": "Track length", "candidates": [{
                    "number": "210", "unit": "m", "citations": [{"location": "line 2", "quote": "210 m"}],
                }]}],
            }]})

        def propose_mapping(self, extraction, template_id, workbook_evidence, item_id):
            assert extraction.items[0].requirements[0].id == "track"
            assert any(item.location == "Input!A1" and '"C1"' in item.text for item in workbook_evidence)
            assert item_id == "ems"
            return MappingProposal.model_validate({
                "template_id": template_id, "item_id": item_id, "proposed_family": "EMS", "fields": [{
                    "requirement_id": "track", "sheet": "Input", "cell": "C1", "label_cell": "A1",
                    "unit_cell": self.unit_cell, "expected_unit": "mm",
                }],
            })

    async def exercise():
        app = create_app(SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources"))
        app.state.analysis_provider = DemoProvider()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            async def upload(kind, filename, content):
                response = await client.post("/api/uploads", params={"kind": kind, "filename": filename},
                                             headers={"Content-Type": "application/octet-stream"}, content=content)
                assert response.status_code == 201, response.text
                return response.json()["upload_id"]

            rfq = await upload("rfq", "demo.txt", b"Quote one EMS.\nTrack length: 210 m\n")
            generated = await client.post(f"/api/analysis/rfqs/{rfq}/codex", json={})
            assert generated.status_code == 201, generated.text
            extraction_id = generated.json()["extraction_id"]
            assert generated.json()["extraction"]["provider"] == "codex-test"

            template_id = await upload("template", "ems.xlsx", workbook_bytes("mm"))
            mapped = await client.post(f"/api/analysis/extractions/{extraction_id}/codex-mapping",
                                       json={"template_id": template_id, "item_id": "ems"})
            assert mapped.status_code == 201, mapped.text
            assert mapped.json()["fields"][0]["value"] == "210000"
            app.state.analysis_provider.unit_cell = "Z99"
            mapped = await client.post(f"/api/analysis/extractions/{extraction_id}/codex-mapping",
                                       json={"template_id": template_id, "item_id": "ems"})
            assert mapped.status_code == 201, mapped.text
            field = mapped.json()["fields"][0]
            assert field["status"] == "needs_review" and field["unit_cell"] is None
            reused = await client.post(f"/api/analysis/rfqs/{rfq}/codex", json={"reuse_saved": True})
            assert reused.json()["reused"] and reused.json()["extraction_id"] == extraction_id


            nodes = [
                {"id": kind, "kind": kind, "x": 0, "y": 0, "ref": {"rfq": rfq, "template": template_id}.get(kind, "")}
                for kind in ("rfq", "template", "analyzer", "approval", "engine", "output")
            ]
            links = [("rfq", "analyzer"), ("template", "analyzer"), ("analyzer", "approval"),
                     ("approval", "engine"), ("engine", "output")]
            graph = await client.post("/api/workflows", json={
                "name": "Text RFQ", "nodes": nodes, "edges": [{"source": left, "target": right} for left, right in links],
            })
            assert graph.status_code == 201, graph.text
            generated = await client.post(f"/api/analysis/rfqs/{rfq}/codex",
                                           json={"workflow_id": graph.json()["workflow_id"]})
            assert generated.status_code == 201, generated.text
            assert generated.json()["version"] == 2

    asyncio.run(exercise())


def test_codex_excerpts_keep_citation_anchors_and_omit_contact_details():
    from rfq_analysis.codex_provider import extraction_excerpts
    from rfq_analysis.contracts import Evidence

    excerpts = extraction_excerpts([
        Evidence(location="line 1", text="Email: sales@example.test"),
        Evidence(location="page 2", text="Phone: 555-0101\nTrack length: 210 m\nContact via buyer@example.test"),
    ])
    assert excerpts == [{"location": "page 2", "text": "Track length: 210 m\nContact via [email omitted]"}]


def test_codex_repairs_invalid_candidate_once_without_echoing_response(monkeypatch):
    import json
    from pathlib import Path
    from types import SimpleNamespace

    from rfq_analysis import codex_provider
    from rfq_analysis.contracts import Evidence

    candidate = {"number": "5", "text": "private invalid response", "unit": "JPH", "qualifier": "minimum",
                 "citations": [{"location": "table 1 row 1", "quote": "Minimum 5 JPH"}]}
    payload = {"provider": "codex", "items": [
        {"id": "conveyor", "name": "Conveyor", "citations": candidate["citations"], "requirements": [
            {"id": "speed", "label": "Speed", "candidates": [candidate]},
        ]},
    ]}
    prompts = []

    def run(command, *, input, **kwargs):
        prompts.append(input)
        if len(prompts) == 2:
            candidate["text"] = None
        Path(command[command.index("--output-last-message") + 1]).write_text(json.dumps(payload))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(codex_provider, "codex_command", lambda: "codex")
    monkeypatch.setattr(codex_provider.subprocess, "run", run)
    extraction = codex_provider.CodexProvider().extract([
        Evidence(location="table 1 row 1", text="Conveyor | Minimum 5 JPH"),
    ])
    assert len(prompts) == 2
    assert "Use a number, text, or a bounded range" in prompts[1]
    assert "private invalid response" not in prompts[1]
    assert extraction.items[0].requirements[0].candidates[0].qualifier == "minimum"


def test_codex_reports_stage_and_schema_field_if_retry_fails(monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace

    import pytest
    from rfq_analysis import codex_provider
    from rfq_analysis.contracts import Evidence

    calls = []

    def run(command, **kwargs):
        calls.append(command)
        Path(command[command.index("--output-last-message") + 1]).write_text(
            '{"provider":"codex","items":[],"private field name":"untrusted value"}'
        )
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(codex_provider, "codex_command", lambda: "codex")
    monkeypatch.setattr(codex_provider.subprocess, "run", run)
    with pytest.raises(ValueError, match="RFQ extraction.*items: too_short") as error:
        codex_provider.CodexProvider().extract([Evidence(location="line 1", text="Demo")])
    assert len(calls) == 2
    assert "private field name" not in str(error.value)
    assert "untrusted value" not in str(error.value)


def test_codex_login_requires_local_origin_and_reports_sign_in(tmp_path, monkeypatch):
    from threading import Event
    from types import SimpleNamespace

    from web import codex_login

    complete = Event()
    calls = []

    def run(command, **options):
        calls.append((command, options))
        if command[-1] == "login":
            assert complete.wait(5)
            return SimpleNamespace(returncode=0)
        return SimpleNamespace(
            returncode=0 if complete.is_set() else 1,
            stdout="Logged in using ChatGPT" if complete.is_set() else "",
            stderr="",
        )

    monkeypatch.setattr(codex_login, "codex_command", lambda: "codex")
    monkeypatch.setattr(codex_login.subprocess, "run", run)

    async def exercise():
        registry = SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources")
        app = create_app(registry)
        path = "/api/codex/login"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            response = await client.post(path, json={}, headers={"Origin": "https://example.test"})
            assert response.status_code == 403
            assert not calls
            assert (await client.get(path)).json() == {"state": "signed_out"}
            assert (await client.post(path, json={})).json() == {"state": "pending"}
            assert (await client.post(path, json={})).json() == {"state": "pending"}
            complete.set()
            for _ in range(40):
                if (await client.get(path)).json() == {"state": "signed_in"}:
                    break
                await asyncio.sleep(0.01)
            else:
                raise AssertionError("Sign-in never completed")
            assert [command for command, _ in calls].count(["codex", "login"]) == 1

    asyncio.run(exercise())


def test_rfq_job_binds_two_products_to_distinct_reusable_workflows(tmp_path):
    registry = SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources")

    async def exercise():
        def transport():
            return httpx.ASGITransport(app=create_app(registry))

        async with httpx.AsyncClient(transport=transport(), base_url="http://127.0.0.1") as client:
            async def upload(kind, name, content):
                response = await client.post("/api/uploads", params={"kind": kind, "filename": name},
                                             headers={"Content-Type": "application/octet-stream"}, content=content)
                assert response.status_code == 201, response.text
                return response.json()["upload_id"]

            async def post(path, data, status):
                response = await client.post(path, json=data)
                assert response.status_code == status, response.text
                return response.json()

            rfq = await upload("rfq", "job.txt", b"Slat conveyor\nEMS\nTransfer car\n")
            previous_rfq = await upload("rfq", "previous.txt", b"Older RFQ")
            templates = [await upload("template", f"costing-{unit}.xlsx", workbook_bytes(unit))
                         for unit in ("mm", "m")]
            workflow_ids = []
            kinds = ("rfq", "template", "analyzer", "approval", "engine", "output")
            edges = (("rfq", "analyzer"), ("template", "analyzer"), ("analyzer", "approval"),
                     ("approval", "engine"), ("engine", "output"))
            for template_id in templates:
                refs = {"rfq": previous_rfq, "template": template_id}
                workflow = await post("/api/workflows", {
                    "name": f"Workflow {len(workflow_ids) + 1}",
                    "nodes": [{"id": kind, "kind": kind, "x": 0, "y": 0, "ref": refs.get(kind, "")} for kind in kinds],
                    "edges": [{"source": source, "target": target} for source, target in edges],
                }, 201)
                workflow_ids.append(workflow["workflow_id"])

            extraction = await post(f"/api/analysis/rfqs/{rfq}/extractions", {
                "provider": "test", "items": [
                    {"id": name, "name": label, "citations": [{"location": f"line {line}", "quote": label}]}
                    for line, (name, label) in enumerate(
                        [("slat", "Slat conveyor"), ("ems", "EMS"), ("transfer", "Transfer car")], 1)
                ],
            }, 201)
            create = {"extraction_id": extraction["extraction_id"]}
            job = await post("/api/rfq-jobs", create, 201)
            assert (await post("/api/rfq-jobs", create, 201))["job_id"] == job["job_id"]
            path = f'/api/rfq-jobs/{job["job_id"]}'
            for item_id, workflow_id in zip(("slat", "ems"), workflow_ids):
                assignment = {"workflow_id": workflow_id, "revision": job["revision"]}
                assigned_path = f"{path}/items/{item_id}/assignment"
                job = await post(assigned_path, assignment, 200)
                await post(assigned_path, {**assignment, "workflow_id": None}, 400)
                assert (await client.get(f"/api/workflows/{workflow_id}")).json()["plan"]["rfq_id"] == previous_rfq

        async with httpx.AsyncClient(transport=transport(), base_url="http://127.0.0.1") as reopened:
            saved = (await reopened.get(path)).json()
            assert saved == job
            products = saved["items"]
            assert [item["status"] for item in products] == ["needs_review", "needs_review", "needs_workflow"]
            assert [item["assignment"]["template_id"] for item in products[:2]] == templates
            assert all(item["assignment"]["rfq_id"] == rfq for item in products[:2])
            assert products[2]["citations"] == [{"location": "line 3", "quote": "Transfer car"}]

    asyncio.run(exercise())


def test_formula_uses_cited_quantities_and_rejects_invalid_operations():
    import pytest
    from rfq_analysis.contracts import Requirement
    from rfq_analysis.formulas import formula_source

    requirements = {
        key: Requirement(id=key, label=label, candidates=[{
            "number": value, "unit": unit, "citations": [{"location": "line 1", "quote": value}],
        }]) for key, label, value, unit in [
            ("station-count", "Number of stations", "15", "stations"),
            ("pitch", "Pitch", "2500", "mm/station"),
        ]
    }
    result = formula_source("=([Number of stations] - 1) * [Pitch] / 2", {}, requirements, "m")
    assert result["value"] == "17.5"
    assert result["operands"][0]["requirement_id"] == "station-count"
    for expression, unit, message in [
        ("[Pitch] / 0", "m", "divides by zero"),
        ("[Number of stations] + [Pitch]", "m", "matching units"),
        ("[Pitch]", "kg", "does not match"),
        ("[Pitch] ** 2", "m", "basic arithmetic"),
        ("SUM([Pitch])", "m", "Unknown function"),
        ("[Missing]", "m", "Unknown RFQ variable"),
    ]:
        with pytest.raises(ValueError, match=message):
            formula_source(expression, {}, requirements, unit)


def test_formula_functions_constants_and_material_units():
    import pytest
    from rfq_analysis.contracts import FormulaConstant
    from rfq_analysis.formulas import formula_source

    def source(expression, unit="dimensionless", constants=None):
        return formula_source(expression, {}, {}, unit, constants=constants)

    assert source("add(subtract(7, 3), multiply(divide(12, 3), square(2)))")["value"] == "20"
    assert source("sqrt(square(4)) + cuberoot(cube(-3)) + factorial(4)")["value"] == "25"
    assert source("cbrt(27) - 3")["value"] == "0"
    assert source("cbrt(2)")["value"] == "1.25992104989487"
    assert source("divide(τ, π)")["value"] == "2"
    gravity = source("gravity", "m/s²")
    assert gravity["value"] == "9.80665"
    assert gravity["constants"] == [
        {"name": "gravity", "value": "9.80665", "unit": "m/s^2", "source": "standard"},
    ]
    assert source("lightspeed", "m/s")["value"] == "299792458"
    modulus = source("[constant:Young’s modulus] / 2", "MPa", {
        "Young’s modulus": FormulaConstant(value="200", unit="GPa"),
    })
    assert modulus["value"] == "100000"
    assert modulus["constants"][0]["source"] == "operator"
    with pytest.raises(ValueError, match="verified value"):
        source("[constant:Young’s modulus]", "GPa")
    with pytest.raises(ValueError, match="compatible unit powers"):
        source("sqrt(gravity)")
    with pytest.raises(ValueError, match="nonnegative"):
        source("sqrt(-1)")
    with pytest.raises(ValueError, match="dimensionless whole"):
        source("factorial(2.5)")


def test_process_plan_is_reviewed_versioned_and_bound_to_saved_workflow(tmp_path):
    from rfq_analysis.process_contracts import ProcessSteps

    class DemoProvider:
        def propose_process_plan(self, evidence, worksheets, fields):
            assert evidence[0]["text"] == "Confirm the conveyor length."
            assert worksheets == ["Input"]
            return ProcessSteps.model_validate({"steps": [{
                "title": "Confirm conveyor length", "action": "Check the value before updating the workbook.",
                "writes": [{"sheet": "Input", "cell": "C1"}],
                "citations": [{"location": "line 1", "quote": "Confirm the conveyor length."}],
            }]})

    async def exercise():
        app = create_app(SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources"))
        app.state.analysis_provider = DemoProvider()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            async def post(path, content, expected):
                response = await client.post(path, json=content)
                assert response.status_code == expected, response.text
                return response.json()

            async def upload(kind, filename, data):
                reply = await client.post("/api/uploads", params={"kind": kind, "filename": filename}, content=data,
                                          headers={"Content-Type": "application/octet-stream"})
                assert reply.status_code == 201, reply.text
                return reply.json()["upload_id"]

            instructions = await upload("instructions", "procedure.txt", b"Confirm the conveyor length.")
            template_id = await upload("template", "conveyor.xlsx", workbook_bytes("m"))
            refs = {"instructions": instructions, "template": template_id}
            kinds = ("rfq", "template", "instructions", "analyzer", "approval", "engine", "output")
            edges = (("rfq", "analyzer"), ("template", "analyzer"), ("instructions", "analyzer"),
                     ("analyzer", "approval"), ("approval", "engine"), ("engine", "output"))
            saved = await post("/api/workflows?reusable=1", {
                "name": "Slat process example",
                "nodes": [{"id": kind, "kind": kind, "x": 0, "y": 0, "ref": refs.get(kind, "")} for kind in kinds],
                "edges": [{"source": source, "target": target} for source, target in edges],
            }, 201)
            path = f'/api/workflows/{saved["workflow_id"]}/process-plan'
            setup = (await client.get(path)).json()
            assert setup["instructions"]["version"] == 1
            assert setup["approved"] is None
            proposal = await post(path + "/propose", {}, 200)
            approval = {
                **proposal, "expected_version": 0, "instructions_sha256": setup["instructions"]["sha256"],
                "template_sha256": setup["template_sha256"],
            }
            step = approval["steps"][0]
            step["writes"][0]["cell"] = "C3"
            await post(path, approval, 400)
            step["writes"][0]["cell"] = "C1"
            assert (await post(path, approval, 201))["version"] == 1
            await post(path, approval, 400)
            reopened = (await client.get(path)).json()
            assert reopened["approved"]["steps"] == approval["steps"]
            assert reopened["approved"]["version"] == 1

    asyncio.run(exercise())


def test_spreadsheet_lines_reopen_with_source_evidence(tmp_path, monkeypatch):
    from excel import workbook_engine
    from openpyxl import load_workbook

    attempts = []

    def recalculate(session_id, *, checkpoint_cells, dependency_cells):
        with load_workbook_for_test(session_id) as workbook:
            assert workbook["Input"]["B1"].value == 8
            assert workbook["Input"]["C3"].value == "=SUM(C1:C2)"
        assert checkpoint_cells == {("Input", "C3")}
        attempts.append(session_id)
        assert checkpoint_cells <= dependency_cells
        return {"success": len(attempts) > 1, "error": "Temporary failure", "warnings": [],
                "checkpoint_results": {"Input": {"C3": {"value": 12, "formula": "=SUM(C1:C2)"}}}}

    def load_workbook_for_test(session_id):
        from contextlib import closing
        return closing(load_workbook(workbook_engine._session_path(session_id)))

    monkeypatch.setattr(workbook_engine, "recalculate", recalculate)

    async def exercise():
        registry = SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources")
        app = create_app(registry)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            upload = await client.post("/api/uploads", params={"kind": "rfq", "filename": "lines.xlsx"},
                                       headers={"Content-Type": "application/octet-stream"},
                                       content=workbook_bytes(2))
            assert upload.status_code == 201, upload.text
            rfq = upload.json()["upload_id"]
            extraction = await client.post(f"/api/analysis/rfqs/{rfq}/extractions", json={
                "provider": "test", "items": [{"id": "track", "name": "Track",
                    "citations": [{"location": "Input!A1", "quote": "Track length"}]}],
            })
            assert extraction.status_code == 201, extraction.text
            job = await client.post("/api/rfq-jobs", json={"extraction_id": extraction.json()["extraction_id"]})
            assert job.status_code == 201, job.text
            path = f"/api/rfq-jobs/{job.json()['job_id']}"
            result = await client.post(f"{path}/lines", json={
                "sheet": "Input", "first_row": 1, "last_row": 2,
                "description": "A", "quantity": "B",
            })
            assert result.status_code == 200, result.text
            saved = (await client.get(path)).json()["line_import"]
            assert saved == result.json()
            first, second = saved["lines"]
            assert first["quantity"] == "2"
            assert first["evidence"] == {"A1": "Track length", "B1": "2"}
            assert second["reason"] == "Confirm the quantity."
            template = await client.post("/api/uploads", params={"kind": "template", "filename": "cost.xlsx"},
                                         headers={"Content-Type": "application/octet-stream"},
                                         content=workbook_bytes(7))
            template_id = template.json()["upload_id"]
            discovery_path = f"/api/templates/{template_id}/suggest-calculators"

            def discover_calculators(model, descriptions, sheets, existing):
                assert descriptions == ["Track length"]
                assert not existing
                assert sheets[0]["sheet"] == "Input"
                return model.model_validate({"calculators": []})

            monkeypatch.setattr(app.state.analysis_provider, "discover_calculators", discover_calculators)
            discovery = await client.post(discovery_path, json={
                "job_id": job.json()["job_id"], "product_row": 1, "sheet": "Input",
            })
            assert discovery.status_code == 200, discovery.text
            assert discovery.json()["base_version"] == 0
            mapping_path = f"/api/templates/{template_id}/calculators"
            empty = (await client.get(mapping_path)).json()
            mapping = await client.post(mapping_path, json={
                "template_id": template_id, "template_sha256": empty["template_sha256"],
                "base_version": 0, "reviewed": True,
                "calculators": [{"id": "base", "label": "Base", "fields": [
                    {"label": "Length", "sheet": "Input", "cell": "B1", "role": "input", "unit": "m"},
                    {"label": "Cost", "sheet": "Input", "cell": "C3", "role": "output", "unit": "INR"},
                ]}],
                "products": [{"id": "combined", "label": "Combined",
                              "components": [{"calculator_id": "base", "count": 1}]}],
            })
            assert mapping.status_code == 201, mapping.text
            endpoint = f"{path}/questionnaire"
            request = {"template_id": template_id, "mapping_version": 1}
            preview = (await client.post(endpoint, json=request)).json()
            def propose_shared_rows(model, rows, mappings):
                assert rows[0]["description"] == "Track length"
                assert any(item["mapping"] == "calculator:base" for item in mappings)
                return model.model_validate({"rows": [
                    {"row": 1, "mapping": "calculator:base", "inputs": []},
                ]})

            monkeypatch.setattr(app.state.analysis_provider, "propose_shared_rows", propose_shared_rows)
            proposal = await client.post(f"{path}/codex-extraction", json=request)
            assert proposal.status_code == 200, proposal.text
            assert proposal.json()["suggestions"][0]["option"] == "calculator:base"
            assert (await client.post(endpoint, json=request)).json() == preview

            save = {**request, "base_version": 0, "context": preview["context"], "answers": [
                {"question": "mapping", "rows": [1, 2], "choice": "select", "option": "product:combined"},
                {"question": "base:count", "rows": [1, 2], "choice": "confirm"},
                {"question": "base:count", "rows": [1], "choice": "enter", "value": "2", "unit": "count"},
                {"question": "base:Input:B1", "rows": [1, 2], "choice": "keep"},
                {"question": "base:Input:B1", "rows": [1], "choice": "enter", "value": "8", "unit": "m"},
            ]}
            response = await client.post(endpoint, json=save)
            assert response.status_code == 200, response.text
            review = response.json()
            assert review["version"] == 1
            first, second = review["rows"]
            assert first["status"] == "ready_for_review" and first["components"][0]["count"] == "2"
            assert first["components"][0]["inputs"][0]["value"] == "8"
            assert second["status"] == "needs_answer" and second["pending"][0]["id"] == "quantity"
            assert "confirmed decisions" in review["codex_prompt"]
            assert (await client.post(endpoint, json=request)).json() == review
            assert (await client.post(endpoint, json=save)).status_code == 400
            run_endpoint = f"{path}/shared-calculation"
            run = {**request, "context": review["context"], "version": review["version"], "approved": True}
            assert (await client.post(run_endpoint, json={**run, "approved": False})).status_code == 400
            failed = await client.post(run_endpoint, json=run)
            assert failed.status_code == 200, failed.text
            assert failed.json()["blocked"][0]["components"][0]["error"] == "Temporary failure"
            completed = await client.post(run_endpoint, json=run)
            assert completed.status_code == 200, completed.text
            result = completed.json()
            assert result["completed"][0]["unit_cost"] == "24"
            assert result["completed"][0]["lines"][0]["extended_cost"] == "48"
            assert result["pending"][0]["line"]["row"] == 2
            repeated = (await client.post(run_endpoint, json=run)).json()
            assert repeated["completed"] == result["completed"]
            download = f"{run_endpoint}/{result['result_id']}/download"
            assert (await client.get(download.removesuffix("/download"))).json() == result
            artifact = await client.get(download)
            assert artifact.status_code == 200, artifact.text
            from contextlib import closing
            with closing(load_workbook(BytesIO(artifact.content))) as output:
                assert output["Input"]["C3"].value == "=SUM(C1:C2)"
                assert output["Input"]["B1"].value == 7
                finalized = output["Finalized Calculations"]
                assert finalized["I2"].value == 12 and finalized["K2"].value == 24
                summary = output["Costing Summary"]
                assert summary["H2"].value == "='Finalized Calculations'!K2"
                assert summary["J2"].value == "=E2*H2"
                assert summary["K3"].value == "Unresolved" and summary["J3"].value is None
                assert summary["J4"].value.startswith("=SUMIF(")
                audit = dict(output["Costing Audit"].values)
                assert audit["Codex prompt (part 1)"].startswith("Review the following job data")
            save["base_version"] = 1
            assert (await client.post(endpoint, json=save)).status_code == 200
            assert (await client.get(download)).status_code == 400
            assert len(attempts) == 2 and attempts[0] != attempts[1]



    asyncio.run(exercise())
