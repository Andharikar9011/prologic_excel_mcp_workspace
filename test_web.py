import asyncio
from pathlib import Path

import httpx

from product_retrieval.registry import SourceRegistry
from web.app import create_app


def test_workspace_shell(tmp_path):
    async def exercise():
        app = create_app(SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources"))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            assert "Costing workspace" in (await client.get("/")).text
            assert (await client.get("/static/workspace.js")).status_code == 200
            workspace = (await client.get("/api/workspace")).json()
            assert workspace["template"]["filename"] == "slat_conveyor_source.xlsm"
            assert workspace["catalogs"] == []

    asyncio.run(exercise())


def test_upload_versions_and_validation(tmp_path):
    async def exercise():
        app = create_app(SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources"))
        template = (Path(__file__).parent / "workbooks/input/slat_conveyor_source.xlsm").read_bytes()
        headers = {"Content-Type": "application/octet-stream"}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            query = {"kind": "template", "filename": "conveyor.xlsm"}
            first = await client.post("/api/uploads", params=query, headers=headers, content=template)
            assert first.status_code == 201, first.text
            assert len(first.json()["sheets"]) == 5
            assert (await client.post("/api/uploads", params=query, headers=headers, content=template)).status_code == 409
            replacement = {**query, "replaces": first.json()["upload_id"]}
            assert (await client.post("/api/uploads", params=replacement, headers=headers, content=b"bad")).status_code == 400
            second = await client.post("/api/uploads", params=replacement, headers=headers, content=template)
            assert second.status_code == 201, second.text
            assert second.json()["version"] == 2
            assert app.state.uploads.path(first.json()).read_bytes() == template
            assert (await client.post("/api/uploads", params=replacement, headers=headers, content=template)).status_code == 409
            bad_path = {**query, "filename": "../conveyor.xlsm"}
            assert (await client.post("/api/uploads", params=bad_path, headers=headers, content=template)).status_code == 400
            response = (await client.get("/api/workspace")).json()
            assert response["template"]["origin"] == "Uploaded · version 2"
            assert [item["is_latest"] for item in response["uploads"]] == [1, 0]

    asyncio.run(exercise())


def test_catalog_ui_api_registration_and_refresh(tmp_path):
    from io import BytesIO

    from openpyxl import Workbook

    def workbook(headers, model="IFM-123", price="14.50"):
        book = Workbook()
        book.active.append(headers)
        book.active.append(["Inductive sensor", model, price, "EUR"])
        payload = BytesIO()
        book.save(payload)
        return payload.getvalue()

    async def exercise():
        root = tmp_path / "sources"
        root.mkdir()
        auto = ["Name", "Model", "Price", "Currency"]
        manual = ["Item title", "Part number", "Rate", "ISO"]
        (root / "first.xlsx").write_bytes(workbook(auto))
        registry = SourceRegistry(tmp_path / "catalog.db", root)
        app = create_app(registry)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            async def upload_catalog(data, replaces=None):
                params = {"kind": "catalog", "filename": "second.xlsx"}
                if replaces:
                    params["replaces"] = replaces
                result = await client.post("/api/uploads", params=params,
                                           headers={"Content-Type": "application/octet-stream"}, content=data)
                assert result.status_code == 201, result.text
                return "upload:" + result.json()["upload_id"]

            first = await client.post("/api/catalogs/preview", json={"file": "local:first.xlsx"})
            assert first.json()["sheets"][0]["columns"]["model"] == 2
            traversal = await client.post("/api/catalogs/preview", json={"file": "local:../first.xlsx"})
            assert traversal.status_code == 400
            result = await client.post("/api/catalogs/register", json={
                "file": "local:first.xlsx", "name": "First", "source_id": "first",
            })
            assert result.status_code == 201, result.text

            second = await upload_catalog(workbook(manual, price="22"))
            files = (await client.get("/api/catalogs/files")).json()["files"]
            assert {file["key"] for file in files} == {"local:first.xlsx", second}
            preview = await client.post("/api/catalogs/preview", json={"file": second})
            assert preview.json()["sheets"][0]["header_row"] is None
            assert preview.json()["sheets"][0]["rows"][0]["cells"][1] == "Part number"
            result = await client.post("/api/catalogs/register", json={
                "file": second, "name": "Second", "source_id": "second", "sheets": [{
                    "sheet_name": "Sheet", "header_row": 1,
                    "columns": {"product_name": 1, "model": 2, "unit_price": 3, "currency": 4},
                }],
            })
            assert result.status_code == 201, result.text
            combined = (await client.get("/api/catalogs/search?query=IFM-123")).json()["results"]
            assert [(row["source"]["filename"], row["source"]["excel_row"], row["price"]) for row in combined] == [
                ("first.xlsx", 2, "14.50"), ("second.xlsx", 2, "22"),
            ]

            bad = await upload_catalog(workbook(auto), second.split(":")[1])
            failed = await client.post("/api/catalogs/refresh", json={"source_id": "second", "file": bad})
            assert failed.status_code == 400
            assert "headers changed" in failed.json()["error"]
            assert (await client.get("/api/catalogs/search?query=IFM-123")).json()["results"] == combined
            assert registry.describe("second")["sha256"] == result.json()["sha256"]

            good = await upload_catalog(workbook(manual, model="IFM-124", price="25"), bad.split(":")[1])
            refreshed = await client.post("/api/catalogs/refresh", json={"source_id": "second", "file": good})
            assert refreshed.status_code == 200, refreshed.text
            assert good.split(":")[1] in registry.describe("second")["file_path"]
            found = (await client.get("/api/catalogs/search?query=IFM-124&source_id=second")).json()["results"]
            assert [(row["match_type"], row["price"]) for row in found] == [("exact", "25")]

    asyncio.run(exercise())


def test_mapping_draft_versions_and_formula_protection(tmp_path):
    async def exercise():
        app = create_app(SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources"))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            instructions = await client.post(
                "/api/uploads", params={"kind": "instructions", "filename": "Demo instructions.txt"},
                headers={"Content-Type": "application/octet-stream"}, content=b"Demo workflow",
            )
            assert instructions.status_code == 201
            page = await client.get("/")
            assert '<option value="">Bundled conveyor template</option>' in page.text
            assert f'<option value="{instructions.json()["upload_id"]}">Demo instructions.txt (version 1)</option>' in page.text
            path = "/api/mappings/draft"
            draft = (await client.get(path)).json()
            assert draft["version"] is None
            assert {field["cell"] for field in draft["fields"]} >= {"H13", "H17"}
            payload = {key: draft[key] for key in ("template_id", "instructions_id", "fields")}
            assert (await client.post(path, json=payload)).json()["version"] == 1
            result = await client.post(path, json={**payload, "fields": [{
                "label": "External ratio", "sheet": "Calculation sheet", "cell": "E39", "role": "input",
            }]})
            assert result.status_code == 400
            assert "contains a formula" in result.json()["error"]
            assert (await client.get(path)).json()["version"] == 1
            assert (await client.post(path, json=payload)).json()["version"] == 2
            assert (await client.get(path)).json()["status"] == "draft"

    asyncio.run(exercise())


def test_dependency_mapping_and_immutable_template(tmp_path):
    from io import BytesIO

    from openpyxl import Workbook
    from web.mappings import SAMPLE

    before = SAMPLE.read_bytes()

    async def exercise():
        app = create_app(SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources"))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            endpoint = "/api/mappings/dependencies"
            report = (await client.get(endpoint)).json()
            assert len(report["tabs"]) == 5
            assert any(link["sheet"] == "Slat Conveyor_Work_out" for link in report["internal"])
            dependency = report["external"][0]
            formula = dependency["formula"]
            assert dependency["cell"] == "E39"
            assert dependency["reference"]["cell"] == "L120"
            assert dependency["status"] == "unresolved"
            key = {"template_id": "sample", "sheet": "Calculation sheet", "cell": "E39"}
            response = await client.post(endpoint, json={**key, "value": "2.5151312086203665"})
            assert response.status_code == 400
            response = await client.post(endpoint, json={**key, "value": "2.5151312086203665", "unit": "dimensionless"})
            assert response.json()["resolution"]["value"] == "2.5151312086203665"

            book = Workbook()
            book.active.title = "8. Technical comparison"
            book.active["L120"] = 2.5
            payload = BytesIO()
            book.save(payload)
            response = await client.post(
                "/api/uploads", params={"kind": "supplement", "filename": "Technical Sheet_VS_02.xlsx"},
                headers={"Content-Type": "application/octet-stream"}, content=payload.getvalue(),
            )
            assert response.status_code == 201
            upload_id = response.json()["upload_id"]
            saved = await client.post(endpoint, json={**key, "supplement_id": upload_id})
            assert saved.status_code == 200, saved.text
            dependency = (await client.get(endpoint)).json()["external"][0]
            assert dependency["formula"] == formula
            assert dependency["resolution"]["upload_id"] == upload_id
            assert dependency["resolution"]["version"] == 1
            assert (await client.post(endpoint, json=key)).json()["status"] == "unresolved"

    asyncio.run(exercise())
    assert SAMPLE.read_bytes() == before


def test_rfq_extracts_demo_and_flags_conflicts(tmp_path):
    from io import BytesIO

    from openpyxl import Workbook
    from web.mappings import SAMPLE

    before = SAMPLE.read_bytes()

    async def exercise():
        app = create_app(SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources"))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            async def extract(filename, content):
                uploaded = await client.post("/api/uploads", params={"kind": "rfq", "filename": filename},
                                             headers={"Content-Type": "application/octet-stream"}, content=content)
                assert uploaded.status_code == 201, uploaded.text
                result = await client.post("/api/rfq/extract", json={
                    "template_id": "sample", "rfq_id": uploaded.json()["upload_id"],
                })
                assert result.status_code == 200, result.text
                return result.json()

            demo = Path(__file__).parent / "data/demo/DEMO_RFQ-001.xlsx"
            result = await extract(demo.name, demo.read_bytes())
            assert [(field["status"], field["candidates"][0]["value"], field["candidates"][0]["cell"])
                    for field in result["fields"]] == [
                ("ready_for_review", "950", "B4"), ("ready_for_review", "80", "B5"),
            ]
            assert any(item["value"] == "DEMO-SEN-20" for item in result["other_fields"])

            workbook = Workbook()
            sheet = workbook.active
            sheet.append(["Field", "Value", "Unit"])
            sheet.append(["Slat length", 950, "mm"])
            sheet.append(["Slat length", 900, "mm"])
            sheet.append(["Conveyor length", 80000, "mm"])
            payload = BytesIO()
            workbook.save(payload)
            flagged = await extract("conflict.xlsx", payload.getvalue())
            assert [item["status"] for item in flagged["fields"]] == ["conflict", "unit_mismatch"]
            assert len(flagged["fields"][0]["candidates"]) == 2
            sheet.delete_rows(4)
            payload = BytesIO()
            workbook.save(payload)
            missing = await extract("missing.xlsx", payload.getvalue())
            assert missing["fields"][1]["status"] == "missing"
    asyncio.run(exercise())
    assert SAMPLE.read_bytes() == before


def test_rfq_price_approval_preserves_exact_catalog_version(tmp_path):
    demo = Path(__file__).parent / "data" / "demo"

    async def exercise():
        registry = SourceRegistry(tmp_path / "catalog.db", demo)
        app = create_app(registry)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            for suffix in ("A", "B"):
                registered = await client.post("/api/catalogs/register", json={
                    "file": f"local:DEMO_Cost_Centre_{suffix}.xlsx", "name": f"Demo {suffix}",
                    "source_id": f"demo-{suffix.lower()}",
                })
                assert registered.status_code == 201, registered.text
            rfq = demo / "DEMO_RFQ-001.xlsx"
            uploaded = await client.post("/api/uploads", params={"kind": "rfq", "filename": rfq.name},
                                         headers={"Content-Type": "application/octet-stream"}, content=rfq.read_bytes())
            assert uploaded.status_code == 201
            rfq_id = uploaded.json()["upload_id"]
            model = "DEMO-SEN-20"
            search = await client.get("/api/catalogs/search", params={"query": model})
            hits = [item for item in search.json()["results"] if item["match_type"] == "exact"]
            assert {item["price"] for item in hits} == {"1250", "1490"}
            chosen = next(item for item in hits if item["source"]["source_id"] == "demo-b")
            approval = {
                "rfq_id": rfq_id, "template_id": "sample", "mapping_version": None,
                "query": model, "record_id": chosen["record_id"], "catalog_sha256": chosen["source"]["sha256"],
            }
            endpoint = "/api/rfq/prices"
            saved = await client.post(endpoint, json=approval)
            assert saved.status_code == 201, saved.text
            price = saved.json()["product"]
            assert (price["price"], price["currency"], price["unit"]) == ("1490", "INR", "each")
            assert price["source"]["excel_row"] == 2
            assert price["source"]["sha256"] == chosen["source"]["sha256"]
            search = await client.get("/api/catalogs/search", params={"query": "DEMO-SEN-30"})
            unavailable = next(item for item in search.json()["results"] if item["match_type"] == "exact")
            rejected = await client.post(endpoint, json={**approval, "record_id": unavailable["record_id"]})
            assert rejected.status_code == 400
            assert "price, currency, and unit" in rejected.json()["error"]
            refreshed = await client.post("/api/catalogs/refresh", json={"source_id": "demo-b"})
            assert refreshed.status_code == 200
            assert (await client.post(endpoint, json=approval)).status_code == 400
            history = await client.get(endpoint, params={"rfq_id": rfq_id, "template_id": "sample"})
            assert history.json()["approvals"] == [saved.json()]

    asyncio.run(exercise())


def test_run_review_binds_versions_and_rejects_stale_approval(tmp_path, monkeypatch):
    from openpyxl import load_workbook
    from excel import workbook_engine
    from web import calculation
    from web.mappings import SAMPLE

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    monkeypatch.setattr(workbook_engine, "SESSION_DIR", sessions)
    source_before = SAMPLE.read_bytes()
    demo = Path(__file__).parent / "data" / "demo"

    async def exercise():
        app = create_app(SourceRegistry(tmp_path / "catalog.db", demo))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            rfq = demo / "DEMO_RFQ-001.xlsx"
            uploaded = await client.post("/api/uploads", params={"kind": "rfq", "filename": rfq.name},
                                         headers={"Content-Type": "application/octet-stream"}, content=rfq.read_bytes())
            context = {"template_id": "sample", "rfq_id": uploaded.json()["upload_id"]}
            preview = "/api/runs/review"
            approve = "/api/runs/approve"
            result = await client.post(preview, json=context)
            assert result.status_code == 200, result.text
            assert any("writable catalog rate cell" in item for item in result.json()["blockers"])
            assert (await client.post(approve, json={**context, "fingerprint": result.json()["fingerprint"]})).status_code == 400

            # Synthetic test-only destination. The production workbook rate cell still needs owner review.
            mapping = (await client.get("/api/mappings/draft")).json()
            field = {"label": "Test catalog rate", "sheet": "Material_Rate", "cell": "ZZ400",
                     "role": "rate", "unit": "each"}
            saved = await client.post("/api/mappings/draft", json={
                "template_id": "sample", "fields": [*mapping["fields"], field],
            })
            assert saved.status_code == 201, saved.text
            dependency = {"template_id": "sample", "sheet": "Calculation sheet", "cell": "E39",
                          "unit": "dimensionless"}
            assert (await client.post("/api/mappings/dependencies", json={
                **dependency, "value": "2.5151312086203665",
            })).status_code == 200
            assert (await client.post("/api/catalogs/register", json={
                "file": "local:DEMO_Cost_Centre_A.xlsx", "source_id": "demo-a", "name": "Demo",
            })).status_code == 201
            found = (await client.get("/api/catalogs/search", params={"query": "DEMO-SEN-20"})).json()["results"][0]
            price = await client.post("/api/rfq/prices", json={
                **context, "query": "DEMO-SEN-20", "mapping_version": 1, "record_id": found["record_id"],
                "catalog_sha256": found["source"]["sha256"],
            })
            assert price.status_code == 201, price.text
            context["prices"] = {"Material_Rate!ZZ400": price.json()["approval_id"]}
            reviewed = (await client.post(preview, json=context)).json()
            assert reviewed["blockers"] == []
            assert reviewed["catalog_rates"][0]["product"]["price"] == "1250"
            out_of_scope = await client.post(preview, json={**context, "workflow": {"catalogs": [], "supplements": []}})
            assert any("connected catalog" in blocker for blocker in out_of_scope.json()["blockers"])
            connected = await client.post(preview, json={**context, "workflow": {"catalogs": ["demo-a"]}})
            assert connected.json()["blockers"] == []
            assert connected.json()["connected_sources"]["catalogs"][0]["sha256"] == found["source"]["sha256"]
            assert (await client.post("/api/mappings/dependencies", json={**dependency, "value": "2.5"})).status_code == 200
            stale = await client.post(approve, json={**context, "fingerprint": reviewed["fingerprint"]})
            assert stale.status_code == 400, stale.text
            assert "changed" in stale.json()["error"]
            current = (await client.post(preview, json=context)).json()
            approved = await client.post(approve, json={**context, "fingerprint": current["fingerprint"]})
            assert approved.status_code == 201, approved.text
            assert approved.json()["status"] == "approved_for_calculation"
            status = f'/api/runs/{approved.json()["run_id"]}'
            assert (await client.get(status)).json()["status"] == "approved_for_calculation"
            endpoint = status + "/calculate"
            assert (await client.get(endpoint)).json()["status"] == "pending"
            monkeypatch.setattr(workbook_engine, "recalculate", lambda _: {
                "success": False, "error": "Recalculation produced Excel errors.",
                "formula_errors": [{"sheet": "Calculation sheet", "cell": "E40", "error": "#VALUE!"}],
            })
            assert (await client.post(endpoint, json={})).status_code == 202
            failed = (await client.get(endpoint)).json()
            assert failed["status"] == "failed"
            assert failed["result"]["formula_errors"][0]["cell"] == "E40"

            def inspect_prepared(session_id):
                book = load_workbook(workbook_engine._session_path(session_id))
                try:
                    assert book["Slat Conveyor_Costing_Summary"]["H13"].value == 950
                    assert book["Slat Conveyor_Costing_Summary"]["H17"].value == 80
                    assert book["Material_Rate"]["ZZ400"].value == 1250
                    assert book["Calculation sheet"]["E39"].value == "='[4]8. Technical comparison'!L120"
                    cache = book._external_links[3].externalBook.sheetDataSet.sheetData[0].row[0].cell[0]
                    assert cache.v == "2.5"
                finally:
                    book.close()
                return {"success": True}

            monkeypatch.setattr(workbook_engine, "recalculate", inspect_prepared)
            monkeypatch.setattr(calculation, "restore_local_link_targets", lambda _: None)
            monkeypatch.setattr(calculation, "verify_external_results", lambda *_: None)
            monkeypatch.setattr(workbook_engine, "final_results", lambda *_: {"results": {
                "Slat Conveyor_Costing_Summary": {"L23": {"value": 10, "formula": "=O71"}},
            }})
            assert (await client.post(endpoint, json={})).status_code == 202
            completed = (await client.get(endpoint)).json()
            assert completed["status"] == "completed", completed
            assert completed["result"]["verified_external"][0]["value"] == 2.5
            assert (await client.post(endpoint, json={})).status_code == 200
            assert SAMPLE.read_bytes() == source_before

            assert (await client.post("/api/mappings/dependencies", json={**dependency, "value": "2.6"})).status_code == 200
            assert (await client.get(status)).json()["status"] == "needs_review"
            assert (await client.post(endpoint, json={})).status_code == 409
            with app.state.registry.connect() as connection:
                snapshot = connection.execute("SELECT snapshot_json FROM costing_runs").fetchone()[0]
                assert found["source"]["sha256"] in snapshot
                assert "Material_Rate!ZZ400" in snapshot

    asyncio.run(exercise())


def test_run_history_and_portable_downloads(tmp_path, monkeypatch):
    from copy import deepcopy
    from hashlib import sha256
    from io import BytesIO
    import json
    from zipfile import ZipFile

    from openpyxl import Workbook, load_workbook
    from excel import workbook_engine
    from excel.approved_inputs import stage_external_links
    from web.calculation import create_schema
    from web.mappings import SAMPLE
    from web.runs import ensure_runs_table

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    monkeypatch.setattr(workbook_engine, "SESSION_DIR", sessions)
    session_id = "export-test"
    path = sessions / f"{session_id}.xlsx"
    source = load_workbook(SAMPLE)
    template_link = deepcopy(source._external_links[3])
    source.close()
    book = Workbook()
    book.active["A1"] = "='[1]8. Technical comparison'!L120"
    book._external_links.append(template_link)
    stage_external_links(book, sessions / f"{session_id}_links", {(0, "8. Technical comparison", "L120"): 2.5})
    book.save(path)
    book.close()
    before = path.read_bytes()

    async def exercise():
        registry = SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources")
        app = create_app(registry)
        with registry.connect() as connection:
            ensure_runs_table(connection)
            create_schema(connection)
            stamp = "2026-12-07T00:00:00+00:00"
            snapshot = {"rfq": {"filename": "DEMO.xlsx", "version": 1}, "mapping_version": 1,
                        "external": [{"sheet": "Sheet", "cell": "A1"}]}
            for run_id in (1, 2):
                connection.execute("INSERT INTO costing_runs VALUES (?, ?, ?, ?)",
                                   (run_id, str(run_id), stamp, json.dumps(snapshot)))
            connection.execute("INSERT INTO run_calculations VALUES (?, ?, ?, ?, ?, ?)", (
                1, "attempt", "completed", stamp, session_id, json.dumps({"outputs": {
                    "Sheet": {"A1": {"value": 2.5, "formula": "='[1]8. Technical comparison'!L120"}},
                }}),
            ))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            history = (await client.get("/api/runs")).json()["runs"]
            assert [(run["run_id"], run["status"]) for run in history] == [(2, "approved"), (1, "completed")]
            assert (await client.get("/api/runs/2/download/workbook")).status_code == 409
            assert (await client.get("/api/runs/999/download/workbook")).status_code == 404
            assert (await client.get("/api/runs/1/download/other")).status_code == 404
            workbook = await client.get("/api/runs/1/download/workbook")
            audit = await client.get("/api/runs/1/download/audit")
            bundle = await client.get("/api/runs/1/download/bundle")
            assert [item.status_code for item in (workbook, audit, bundle)] == [200, 200, 200]
            assert "attachment" in workbook.headers["content-disposition"]
            assert audit.json()["artifacts"]["workbook"]["sha256"] == sha256(workbook.content).hexdigest()
            assert audit.json()["calculation"]["outputs"]["Sheet"]["A1"]["value"] == 2.5
            with ZipFile(BytesIO(bundle.content)) as archive:
                assert archive.read("costing-run-1.xlsx") == workbook.content
                assert json.loads(archive.read("costing-run-1-audit.json")) == audit.json()
                assert "approved-sources/approved-source-1.xlsx" in archive.namelist()
            with ZipFile(BytesIO(workbook.content)) as archive:
                relationships = archive.read("xl/externalLinks/_rels/externalLink1.xml.rels")
                assert b'approved-sources/approved-source-1.xlsx' in relationships
                assert b"file://" not in relationships
            downloaded = load_workbook(BytesIO(workbook.content))
            assert downloaded.active["A1"].value == "='[1]8. Technical comparison'!L120"
            downloaded.close()
            assert path.read_bytes() == before

    asyncio.run(exercise())


def test_delete_upload_removes_version_from_workspace_choices(tmp_path):
    async def exercise():
        app = create_app(SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources"))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            headers = {"Content-Type": "application/octet-stream"}
            query = {"kind": "instructions", "filename": "procedure.txt"}
            first = (await client.post("/api/uploads", params=query, content=b"First", headers=headers)).json()
            second = (await client.post("/api/uploads", params={**query, "replaces": first["upload_id"]},
                                        content=b"Second", headers=headers)).json()
            deleted = f'/api/uploads/{second["upload_id"]}'
            assert (await client.delete(deleted)).json()["status"] == "deleted"
            assert (await client.delete(deleted)).status_code == 404
            visible = (await client.get("/api/workspace")).json()["uploads"]
            assert [(item["upload_id"], item["is_latest"]) for item in visible] == [(first["upload_id"], 1)]
            assert second["upload_id"] not in (await client.get("/")).text
            assert app.state.uploads.path(second).read_bytes() == b"Second"

            denied = await client.post("/api/uploads", params={**query, "replaces": second["upload_id"]},
                                       content=b"Invalid version", headers=headers)
            assert denied.status_code == 400
            replacement = (await client.post("/api/uploads", params={**query, "replaces": first["upload_id"]},
                                             content=b"Third", headers=headers)).json()
            assert replacement["version"] == 3
            for item in (first, replacement):
                assert (await client.delete(f'/api/uploads/{item["upload_id"]}')).status_code == 200
            assert (await client.post("/api/uploads", params=query, content=b"New series", headers=headers)).status_code == 201

    asyncio.run(exercise())


def test_rfq_edit_updates_and_adds_fields_in_a_new_version(tmp_path):
    from io import BytesIO

    from openpyxl import Workbook, load_workbook

    async def exercise():
        app = create_app(SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources"))
        book = Workbook()
        sheet = book.active
        sheet.title = "Request"
        sheet.append(["Field", "Value"])
        sheet.append(["Slat length", 900])
        sheet.append(["Check", "=1+1"])
        payload = BytesIO()
        book.save(payload)
        book.close()
        before = payload.getvalue()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
            uploaded = await client.post("/api/uploads", params={"kind": "rfq", "filename": "editable.xlsx"},
                                         headers={"Content-Type": "application/octet-stream"}, content=before)
            assert uploaded.status_code == 201
            original = uploaded.json()
            request = {"rfq_id": original["upload_id"], "rows": [
                {"sheet": "Request", "cell": "B2", "label": "Slat length", "value": "950", "unit": "mm"},
                {"label": "Conveyor length", "value": "80", "unit": "m"},
            ]}
            denied = await client.post("/api/rfq/edit", json={**request, "rows": [
                {"sheet": "Request", "cell": "B3", "label": "Check", "value": "4"},
            ]})
            assert denied.status_code == 400
            assert "formula" in denied.json()["error"]
            saved = await client.post("/api/rfq/edit", json=request)
            assert saved.status_code == 201, saved.text
            assert saved.json()["version"] == 2
            assert app.state.uploads.path(original).read_bytes() == before
            rfq_id = saved.json()["upload_id"]
            reviewed = await client.post("/api/rfq/extract", json={"template_id": "sample", "rfq_id": rfq_id})
            assert reviewed.status_code == 200, reviewed.text
            values = [(field["status"], field["candidates"][0]["value"]) for field in reviewed.json()["fields"]]
            assert values == [("ready_for_review", "950"), ("ready_for_review", "80")]
            downloaded = await client.get(f"/api/rfq/{rfq_id}/download")
            assert downloaded.status_code == 200
            assert "attachment" in downloaded.headers["content-disposition"]
            book = load_workbook(BytesIO(downloaded.content))
            assert book["Request"]["B2"].value == 950
            assert book["Request"]["B3"].value == "=1+1"
            assert book["Request"]["C4"].value == "m"
            book.close()
            assert (await client.post("/api/rfq/edit", json=request)).status_code == 400

    asyncio.run(exercise())
