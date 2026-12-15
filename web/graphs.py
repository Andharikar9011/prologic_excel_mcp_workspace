"""Validate and persist visual workflows over the approved costing operations."""

import json
from pathlib import Path
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import JSONResponse

from rfq_analysis.evidence import ANALYSIS_FORMATS

from .catalogs import catalog_action

KINDS = Literal["rfq", "template", "catalog", "supplement", "instructions", "analyzer", "lookup", "approval", "engine", "output"]
FILE_KINDS = {"rfq", "template", "catalog", "supplement", "instructions"}
REQUIRED = ("rfq", "template", "analyzer", "approval", "engine", "output")
EDGES = {
    ("rfq", "analyzer"), ("template", "analyzer"), ("instructions", "analyzer"), ("analyzer", "approval"),
    ("analyzer", "lookup"), ("catalog", "lookup"), ("lookup", "approval"),
    ("approval", "engine"), ("supplement", "engine"), ("engine", "output"),
}


class GraphNode(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)

    id: str = Field(min_length=1, max_length=100)
    kind: KINDS
    x: float
    y: float
    ref: str = Field(default="", max_length=100)
    note: str = Field(default="", max_length=2000)


class GraphEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str = Field(max_length=100)
    target: str = Field(max_length=100)


class Graph(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=100)
    nodes: list[GraphNode] = Field(max_length=60)
    edges: list[GraphEdge] = Field(max_length=120)


def build_plan(request, graph, *, allow_unbound_rfq=False):
    errors = []
    nodes = {node.id: node for node in graph.nodes}
    kinds = {kind: [node for node in graph.nodes if node.kind == kind] for kind in (*REQUIRED, "catalog", "lookup", "supplement", "instructions")}
    uploads = {row["upload_id"]: row for row in request.app.state.uploads.list()}
    catalogs = {row["source_id"] for row in request.app.state.registry.list() if row["indexed_at"]}
    if len(nodes) != len(graph.nodes):
        errors.append("Node identifiers must be unique.")
    for kind in REQUIRED:
        if len(kinds[kind]) != 1:
            errors.append(f"Add exactly one {kind} node.")
    if len(kinds["lookup"]) != bool(kinds["catalog"]):
        errors.append("Connect indexed catalogs through one Catalog Lookup node, or remove the unused lookup.")
    if len(kinds["instructions"]) > 1:
        errors.append("Connect one process instructions file per workflow.")
    if len(kinds["catalog"]) > 25 or len(kinds["supplement"]) > 25:
        errors.append("Connect up to 25 catalog and 25 supplementary inputs.")
    for kind in FILE_KINDS:
        refs = [node.ref for node in kinds[kind]]
        if len(set(refs)) != len(refs):
            errors.append(f"Each {kind} node must use a distinct source.")
        for ref in refs:
            if kind == "rfq" and not ref and allow_unbound_rfq:
                continue
            if kind == "catalog":
                valid = ref in catalogs
            elif kind == "template" and ref == "sample":
                valid = True
            else:
                item = uploads.get(ref)
                valid = item and item["kind"] == kind and item["is_latest"]
                if valid and kind == "rfq":
                    valid = Path(item["filename"]).suffix.lower() in ANALYSIS_FORMATS
            if not valid:
                errors.append(f"Choose a current {kind} file for each {kind} node.")

    connections = set()
    for edge in graph.edges:
        left, right = nodes.get(edge.source), nodes.get(edge.target)
        if left is None or right is None or (left.kind, right.kind) not in EDGES:
            errors.append("Remove incompatible or disconnected edges.")
            continue
        if (left.id, right.id) in connections:
            errors.append("Remove duplicate connections.")
        connections.add((left.id, right.id))

    required_pairs = [
        ("rfq", "analyzer"), ("template", "analyzer"), ("instructions", "analyzer"), ("analyzer", "approval"),
        ("approval", "engine"), ("supplement", "engine"), ("engine", "output"),
    ]
    if kinds["lookup"]:
        required_pairs += [("analyzer", "lookup"), ("catalog", "lookup"), ("lookup", "approval")]
    for source, target in required_pairs:
        for left in kinds[source]:
            if not any((left.id, right.id) in connections for right in kinds[target]):
                errors.append(f"Connect {source} to {target}.")
    if errors:
        return {"errors": list(dict.fromkeys(errors)), "plan": None}
    # Valid edges always run forward through this ordering, so cycles are impossible.
    order = ("rfq", "template", "catalog", "supplement", "instructions", "analyzer", "lookup", "approval", "engine", "output")
    return {"errors": [], "plan": {
        "rfq_id": kinds["rfq"][0].ref, "template_id": kinds["template"][0].ref,
        "instructions_id": kinds["instructions"][0].ref if kinds["instructions"] else None,
        "workflow": {"catalogs": sorted(node.ref for node in kinds["catalog"]),
                     "supplements": sorted(node.ref for node in kinds["supplement"])},
        "steps": [node.id for kind in order for node in kinds[kind]],
    }}


def ensure_graphs(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS workflow_graphs (
            workflow_id TEXT PRIMARY KEY, name TEXT NOT NULL, saved_at TEXT NOT NULL,
            graph_json TEXT NOT NULL, plan_json TEXT NOT NULL
        )
    """)


def get_graph(request, workflow_id):
    with request.app.state.registry.connect() as connection:
        ensure_graphs(connection)
        row = connection.execute("SELECT * FROM workflow_graphs WHERE workflow_id = ?", (workflow_id,)).fetchone()
    if row is None:
        raise ValueError("Unknown saved workflow.")
    return row


async def validate_graph(request):
    return await catalog_action(request, Graph, lambda graph: build_plan(request, graph))


async def save_graph(request):
    def save(graph):
        checked = build_plan(request, graph, allow_unbound_rfq=request.query_params.get("reusable") == "1")
        if checked["errors"]:
            raise ValueError(" ".join(checked["errors"]))
        workflow_id = uuid4().hex
        date = datetime.now(timezone.utc).isoformat()
        with request.app.state.registry.connect() as connection:
            ensure_graphs(connection)
            connection.execute("INSERT INTO workflow_graphs VALUES (?, ?, ?, ?, ?)", (
                workflow_id, graph.name, date, graph.model_dump_json(), json.dumps(checked["plan"]),
            ))
        return {"workflow_id": workflow_id, "name": graph.name, "saved_at": date, **checked}

    return await catalog_action(request, Graph, save, 201)


def list_graphs(request):
    with request.app.state.registry.connect() as connection:
        ensure_graphs(connection)
        rows = connection.execute(
            "SELECT workflow_id, name, saved_at FROM workflow_graphs ORDER BY saved_at DESC LIMIT 50"
        ).fetchall()
    return JSONResponse({"workflows": [dict(row) for row in rows]})


def load_graph(request):
    try:
        row = get_graph(request, request.path_params["workflow_id"])
        graph = Graph.model_validate_json(row["graph_json"])
        saved_plan = json.loads(row["plan_json"])
        checked = build_plan(request, graph, allow_unbound_rfq=not saved_plan["rfq_id"])
        return JSONResponse({"workflow_id": row["workflow_id"], "graph": graph.model_dump(), **checked})
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
