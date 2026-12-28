import asyncio
from io import BytesIO

import httpx
from openpyxl import Workbook, load_workbook

from excel import workbook_engine

from product_retrieval.registry import SourceRegistry
from web.app import create_app


def test_workbook_plan_draft_persists_and_rejects_formula_writes(tmp_path, monkeypatch):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    monkeypatch.setattr(workbook_engine, "SESSION_DIR", sessions)
    async def exercise():
        app = create_app(SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources"))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as client:
            async def upload(name, kind, rows):
                workbook = Workbook()
                for row in rows:
                    workbook.active.append(row)
                buffer = BytesIO()
                workbook.save(buffer)
                response = await client.post("/api/uploads", params={"kind": kind, "filename": name},
                                             headers={"Content-Type": "application/octet-stream"},
                                             content=buffer.getvalue())
                assert response.status_code == 201, response.text
                return response.json()["upload_id"]

            rfq = await upload("rfq.xlsx", "rfq", [["Description", "Quantity"], ["Conveyor 2 m", 1]])
            primary = await upload("mechanical.xlsx", "template", [[1, "=A1*10"]])
            secondary = await upload("electrical.xlsx", "template", [[1, "=A1*20"]])
            for workbook_id in (primary, secondary):
                path = f"/api/templates/{workbook_id}/calculators"
                mapping = (await client.get(path)).json()
                response = await client.post(path, json={
                    "template_id": workbook_id, "template_sha256": mapping["template_sha256"],
                    "base_version": 0, "reviewed": True, "calculators": [{
                        "id": "conveyor", "label": "Conveyor", "fields": [
                            {"sheet": "Sheet", "cell": "A1", "label": "Length", "role": "input", "unit": "m"},
                            {"sheet": "Sheet", "cell": "B1", "label": "Cost", "role": "output", "unit": "INR"},
                        ],
                    }],
                })
                assert response.status_code == 201, response.text
            setup = {"primary_workbook_id": primary, "instructions": "Review both conveyor costs.",
                     "workbooks": [{"upload_id": secondary, "label": "Electrical", "role": "costing"}]}
            response = await client.post("/api/rfq-jobs/from-spreadsheet", json={
                "rfq_id": rfq, "layout": {"sheet": "Sheet", "first_row": 2, "last_row": 2,
                                           "description": "A", "quantity": "B"}, "workbook_setup": setup,
            })
            assert response.status_code == 201, response.text
            job = f'/api/rfq-jobs/{response.json()["job_id"]}'
            invalid = False
            calculate = False

            class Provider:
                def propose_workbook_workflow(self, model, instructions, evidence):
                    assert instructions == setup["instructions"]
                    assert len(evidence["workbooks"]) == 2
                    if calculate:
                        return model.model_validate({
                            "steps": [
                                {"id": "write", "title": "Set RFQ input", "operation": {"kind": "write", "rfq_row": 2,
                                    "inputs": [{"workbook_id": primary, "sheet": "Sheet", "cell": "A1"}]}},
                                {"id": "first", "title": "Recalculate mechanical", "depends_on": ["write"],
                                 "operation": {"kind": "recalculate", "workbook_id": primary,
                                               "outputs": [{"sheet": "Sheet", "cell": "B1"}]}},
                                {"id": "partial", "title": "Export mechanical", "depends_on": ["first"],
                                 "operation": {"kind": "export", "workbook_id": primary, "allow_partial": True}},
                                {"id": "transfer", "title": "Transfer outputs", "depends_on": ["partial"],
                                 "checkpoint_before": {"kind": "approval", "prompt": "Confirm the mechanical subtotal."},
                                 "operation": {"kind": "transfer",
                                               "source": {"workbook_id": primary, "sheet": "Sheet", "cell": "B1"},
                                               "destination": {"workbook_id": secondary, "sheet": "Sheet", "cell": "A1"}}},
                                {"id": "second", "title": "Recalculate destination", "depends_on": ["transfer"],
                                 "operation": {"kind": "recalculate", "workbook_id": secondary,
                                               "outputs": [{"sheet": "Sheet", "cell": "B1"}]}},
                                {"id": "final", "title": "Export destination", "depends_on": ["second"],
                                 "operation": {"kind": "export", "workbook_id": secondary}},
                            ],
                            "assignments": [{"row": 2, "workbook_id": primary, "calculator_id": "conveyor",
                                             "inputs": []}],
                            "issues": [],
                        })
                    return model.model_validate({
                        "steps": [{"id": "write", "title": "Set inputs", "operation": {
                            "kind": "write", "inputs": [{"workbook_id": primary, "sheet": "Sheet",
                                                        "cell": "B1" if invalid else "A1"}],
                        }, "checkpoint_before": {"kind": "approval", "prompt": "Confirm the inputs."}}],
                        "assignments": [{"row": 2, "workbook_id": key, "calculator_id": "conveyor",
                                         "inputs": [{"sheet": "Sheet", "cell": "A1", "quote": quote}]}
                                        for key, quote in [(primary, "2 m"), (secondary, "5 m")]],
                        "issues": [],
                    })

            app.state.analysis_provider = Provider()
            response = await client.post(job + "/workbook-plan", json={})
            assert response.status_code == 200, response.text
            draft = response.json()
            assert [item["questions"][0]["value"] for item in draft["assignments"]] == ["2", None]
            assert (await client.get(job + "/workbook-plan")).json() == {"draft": draft, "stale": False}
            invalid = True
            response = await client.post(job + "/workbook-plan", json={})
            assert response.status_code == 400 and "writable" in response.text
            assert (await client.get(job + "/workbook-plan")).json()["draft"] == draft
            run_path = job + "/workbook-plan/run"
            paused = (await client.post(run_path, json={"revision": draft["revision"]})).json()
            assert paused["status"] == "paused" and not paused["completed_steps"]
            calculate = True
            fresh = (await client.post(job + "/workbook-plan", json={})).json()
            assert (await client.post(run_path, json={"revision": draft["revision"]})).status_code == 400
            before = {item["upload_id"]: app.state.uploads.path(item).read_bytes()
                      for item in app.state.uploads.list()}
            recalculations = []
            recalculate = workbook_engine.recalculate

            def fail_once(session_id, **kwargs):
                recalculations.append(session_id)
                if len(recalculations) == 2:
                    return {"success": False, "error": "Synthetic recalculation failure"}
                return recalculate(session_id, **kwargs)

            monkeypatch.setattr(workbook_engine, "recalculate", fail_once)
            run = (await client.post(run_path, json={"revision": fresh["revision"]})).json()
            assert run["status"] == "paused" and run["current_step"] == "write"
            assert run["requested_inputs"][0]["unit"] == "m"
            resume_path = job + "/workbook-plan/continue"
            decision = {"revision": fresh["revision"], "step_id": "write", "action": "resume",
                        "values": {run["requested_inputs"][0]["key"]: "2"}, "note": "Approved length"}
            assert (await client.post(resume_path, json={**decision, "values": {}})).status_code == 400
            run = (await client.post(resume_path, json=decision)).json()
            assert run["status"] == "paused" and run["completed_steps"] == ["write", "first", "partial"]
            assert len(recalculations) == 1
            download_prefix = run_path + "/" + fresh["revision"]
            assert (await client.get(download_prefix + "/export/final")).status_code == 404
            partial = await client.get(download_prefix + "/export/partial")
            assert partial.status_code == 200, partial.text
            with BytesIO(partial.content) as stream:
                workbook = load_workbook(stream, data_only=True)
                assert workbook["Sheet"]["B1"].value == 20
                assert workbook["Workflow Audit"]["B3"].value == "paused"
                workbook.close()
            assert (await client.get(run_path + "/" + fresh["revision"])).json() == run
            assert (await client.post(resume_path, json=decision)).status_code == 400
            run = (await client.post(resume_path, json={
                "revision": fresh["revision"], "step_id": "transfer", "action": "resume",
            })).json()
            assert run["status"] == "failed" and run["current_step"] == "second"
            assert run["completed_steps"] == ["write", "first", "partial", "transfer"]
            run = (await client.post(resume_path, json={
                "revision": fresh["revision"], "step_id": "second", "action": "retry",
            })).json()
            assert run["status"] == "completed", run
            assert run["transfers"][0]["value"] == 20
            assert run["outputs"][-1]["value"] == 400
            assert run["inputs"][0]["evidence"] == [{"operator_note": "Approved length"}]
            assert len(recalculations) == 3
            deliverable = await client.get(download_prefix + "/export/final")
            assert deliverable.status_code == 200, deliverable.text
            for data_only, expected in [(False, "=A1*20"), (True, 400)]:
                with BytesIO(deliverable.content) as stream:
                    workbook = load_workbook(stream, data_only=data_only)
                    assert workbook["Sheet"]["A1"].value == 20
                    assert workbook["Sheet"]["B1"].value == expected
                    assert any(row[0] == "Transfer" and row[4] == 20
                               for row in workbook["Workflow Audit"].values)
                    workbook.close()
            audit = await client.get(download_prefix + "/audit")
            assert audit.status_code == 200 and audit.json()["transfers"] == run["transfers"]
            assert len(recalculations) == 3
            assert (await client.post(run_path, json={"revision": fresh["revision"]})).json() == run
            assert (await client.get(run_path + "/" + fresh["revision"])).json() == run
            assert not list(sessions.iterdir())
            assert all(app.state.uploads.path(item).read_bytes() == before[item["upload_id"]]
                       for item in app.state.uploads.list())
            assert (await client.post(job + "/workbook-setup", json={**setup, "instructions": "Revised."})).status_code == 200
            assert (await client.get(job + "/workbook-plan")).json()["stale"] is True

    asyncio.run(exercise())


def test_recalculate_approved_direct_external_reference(tmp_path, monkeypatch):
    from contextlib import closing
    from copy import deepcopy

    from openpyxl import load_workbook

    from product_retrieval.registry import workbook_hash
    from rfq_analysis.workflow_contracts import WorkbookWorkflowPlan
    from web.mappings import SAMPLE
    from web.workflow_execution import execute_workflow

    sessions = tmp_path / "sessions"
    sessions.mkdir()
    monkeypatch.setattr(workbook_engine, "SESSION_DIR", sessions)
    source = tmp_path / "calculator.xlsx"
    supplement = tmp_path / "rates.xlsx"
    with closing(load_workbook(SAMPLE)) as sample:
        link = deepcopy(sample._external_links[3])
    link.file_link.Target = (tmp_path / "previous.xlsx").as_uri()
    with closing(Workbook()) as book:
        book.active["A1"] = "='[1]8. Technical comparison'!L120"
        book.active["B1"] = "=A1*2"
        book._external_links.append(link)
        book.save(source)
    with closing(Workbook()) as book:
        book.active.title = "8. Technical comparison"
        book.active["L120"] = 7
        book.save(supplement)
    paths = {"cost": source, "rates": supplement}
    plan = WorkbookWorkflowPlan.model_validate({
        "instructions_sha256": "0" * 64,
        "workbooks": [{"id": key, "label": key, "sha256": workbook_hash(path)} for key, path in paths.items()],
        "steps": [
            {"id": "link", "title": "Bind approved rate", "operation": {"kind": "resolve_reference",
             "workbook_id": "cost", "reference_workbook_id": "rates", "reference": "previous.xlsx"}},
            {"id": "cost", "title": "Recalculate", "depends_on": ["link"], "operation": {"kind": "recalculate",
             "workbook_id": "cost", "outputs": [{"sheet": "Sheet", "cell": "B1"}]}},
        ],
    })
    result = {key: [] for key in ("completed_steps", "inputs", "outputs", "transfers", "requested_exports")}
    execute_workflow(plan, {"assignments": []}, paths, {"cost": {"role": "costing"}, "rates": {"role": "supplement"}}, result)
    assert result["status"] == "completed"
    assert result["outputs"][0]["value"] == 14
    assert result["transfers"][0]["source"]["cell"] == "L120"
    assert not list(sessions.iterdir())
