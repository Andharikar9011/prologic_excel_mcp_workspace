import asyncio

import httpx

from product_retrieval.registry import SourceRegistry
from test_rfq_analysis import workbook_bytes
from web.app import create_app


def test_reviewed_calculator_sets_are_versioned_and_validate_cells(tmp_path):
    async def exercise():
        registry = SourceRegistry(tmp_path / "catalog.db", tmp_path / "sources")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(registry)),
                                     base_url="http://127.0.0.1") as client:
            async def upload(name, content, replaces=None):
                params = {"kind": "template", "filename": name}
                if replaces:
                    params["replaces"] = replaces
                response = await client.post("/api/uploads", params=params,
                                             headers={"Content-Type": "application/octet-stream"}, content=content)
                assert response.status_code == 201, response.text
                return response.json()["upload_id"]

            template_id = await upload("costs.xlsx", workbook_bytes(4))
            path = f"/api/templates/{template_id}/calculators"
            empty = (await client.get(path)).json()
            fields = [
                {"sheet": "Input", "cell": "B1", "label": "Length", "role": "input", "unit": "m"},
                {"sheet": "Input", "cell": "C3", "label": "Unit cost", "role": "output", "unit": "INR"},
            ]
            payload = {
                "template_id": template_id, "template_sha256": empty["template_sha256"],
                "base_version": 0, "reviewed": True,
                "calculators": [{"id": key, "label": key, "fields": fields} for key in ("prb", "tt")],
                "products": [{"id": "combined", "label": "Combined", "components": [
                    {"calculator_id": "prb", "count": 2}, {"calculator_id": "tt", "count": 1},
                ]}],
            }
            saved = await client.post(path, json=payload)
            assert saved.status_code == 201, saved.text
            assert saved.json()["version"] == 1
            assert (await client.post(path, json=payload)).status_code == 400
            payload["base_version"] = 1
            fields[0]["cell"] = "C3"
            invalid = await client.post(path, json=payload)
            assert invalid.status_code == 400 and "contains a formula" in invalid.text
            fields[0]["cell"] = "B1"
            del payload["products"][0]["components"][0]["count"]
            assert (await client.post(path, json=payload)).status_code == 400
            payload["products"][0]["components"][0]["count"] = 1
            assert (await client.post(path, json=payload)).json()["version"] == 2
            assert (await client.get(path + "?version=1")).json() == saved.json()
            replacement = await upload("costs.xlsx", workbook_bytes(7), replaces=template_id)
            newer = (await client.get(f"/api/templates/{replacement}/calculators")).json()
            assert newer["version"] == 0 and newer["template_sha256"] != empty["template_sha256"]

    asyncio.run(exercise())
