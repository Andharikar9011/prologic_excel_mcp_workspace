import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Background, Controls, Handle, MarkerType, MiniMap, Position, ReactFlow, ReactFlowProvider,
  addEdge, useEdgesState, useNodesState, useReactFlow,
} from "@xyflow/react";
import {
  BarChart3, BookOpen, Calculator, Check, ChevronDown, ChevronRight, CirclePlay, ClipboardList, Database, FileSpreadsheet, FolderOpen,
  LayoutGrid, Maximize, Network, Redo2, Settings2, ShieldCheck, Undo2, UploadCloud, X,
} from "lucide-react";

import "@xyflow/react/dist/style.css";
import "./builder.css";

const types = {
  template: { label: "Costing template", color: "blue", Icon: FileSpreadsheet, file: true },
  instructions: { label: "Process instructions", color: "teal", Icon: BookOpen, file: true },
  rfq: { label: "RFQ", color: "purple", Icon: ClipboardList, file: true },
  catalog: { label: "Cost center or catalog", color: "green", Icon: Database, file: true },
  supplement: { label: "Supplementary workbook", color: "slate", Icon: FolderOpen, file: true },
  manual: { label: "Single Value", color: "gold", Icon: Calculator, runtime: true },
  analyzer: { label: "Template Analyzer", color: "blue", Icon: Settings2 },
  lookup: { label: "Catalog Lookup", color: "green", Icon: Database },
  approval: { label: "Human Approval", color: "teal", Icon: ShieldCheck },
  engine: { label: "Costing Engine", color: "gold", Icon: Calculator },
  output: { label: "Cost Sheet Output", color: "pink", Icon: BarChart3 },
};
const allowed = {
  rfq: ["analyzer"], template: ["analyzer"], instructions: ["analyzer"], analyzer: ["lookup", "approval"],
  catalog: ["lookup"], lookup: ["approval"], approval: ["engine"],
  supplement: ["engine"], engine: ["output"],
};

const fileTypes = Object.entries(types).filter(([, type]) => type.file);
const processingTypes = Object.entries(types).filter(([, type]) => !type.file && !type.runtime);

const node = (id, kind, x, y, ref = "", note = "") => ({
  id, type: "costing", position: { x, y }, data: { kind, ref, note },
});
const edge = (source, target) => ({
  id: `${source}>${target}`, source, target, type: "default",
  markerEnd: { type: MarkerType.ArrowClosed, color: "#2d76f6" },
});
const startingNodes = [
  node("rfq", "rfq", 0, 90), node("template", "template", 0, 245, "sample"),
  node("analyzer", "analyzer", 170, 155), node("approval", "approval", 340, 155),
  node("engine", "engine", 520, 155), node("output", "output", 700, 155),
];
const startingEdges = [
  edge("rfq", "analyzer"), edge("template", "analyzer"), edge("analyzer", "approval"),
  edge("approval", "engine"), edge("engine", "output"),
];

function Bubble({ data, selected }) {
  const { label, color, Icon } = types[data.kind];
  return <div className={`graph-node ${data.stage || ""} ${selected ? "is-selected" : ""}`}>
    {!types[data.kind].file && !types[data.kind].runtime && <Handle type="target" position={Position.Left} />}
    <div className={`graph-ball ball-${color}`}><Icon size={31} strokeWidth={2} /></div>
    <strong>{label}</strong>
    {data.subtitle && <small title={data.subtitle}>{data.subtitle}</small>}
    {data.kind !== "output" && <Handle type="source" position={Position.Right} />}
  </div>;
}
const nodeTypes = { costing: Bubble };
const initialWorkspace = { uploads: [], catalogs: [], workflow_upload_formats: {} };

async function request(path, payload) {
  const response = await fetch(path, payload === undefined ? undefined : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "The workflow request failed.");
  return result;
}

function Fold({ title, open, toggle, control }) {
  return <button type="button" className="secondary icon-button builder-fold"
    aria-expanded={open} aria-controls={control}
    aria-label={`${open ? "Collapse" : "Expand"} ${title}`}
    onClick={toggle}><ChevronDown size={17}/></button>;
}

function Builder() {
  const [nodes, setNodes, changeNodes] = useNodesState(startingNodes);
  const [edges, setEdges, changeEdges] = useEdgesState(startingEdges);
  const [workspace, setWorkspace] = useState(window.costingWorkspace || initialWorkspace);
  const [tab, setTab] = useState("canvas");
  const [folds, setFolds] = useState({});
  const opened = (panel) => !folds[panel];
  const toggle = (panel) => setFolds((current) => ({ ...current, [panel]: !current[panel] }));
  const open = (panel) => setFolds((current) => ({ ...current, [panel]: false }));
  const fold = (panel, title) => <Fold title={title} open={opened(panel)} toggle={() => toggle(panel)}
    control={`builder-content-${panel}`}/>;
  const [name, setName] = useState("Conveyor costing");
  const [selected, setSelected] = useState(null);
  const [kind, setKind] = useState("rfq");
  const [saved, setSaved] = useState(null);
  useEffect(() => {
    window.dispatchEvent(new CustomEvent("costing:design-saved", { detail: saved }));
  }, [saved]);
  const [library, setLibrary] = useState([]);
  const [notice, setNotice] = useState("");
  const [errors, setErrors] = useState([]);
  const [progress, setProgress] = useState(null);
  const [sources, setSources] = useState([]);
  const [busy, setBusy] = useState(false);
  const [grid, setGrid] = useState(false);
  const [context, setContext] = useState(null);
  const past = useRef([]);
  const future = useRef([]);
  const fileInput = useRef(null);
  const canvas = useReactFlow();

  useEffect(() => {
    const load = (event) => setWorkspace(event.detail);
    const update = (event) => setProgress(event.detail);
    const resolve = (event) => setSources(event.detail);
    window.addEventListener("costing:resolution-sources", resolve);
    window.addEventListener("costing:workspace", load);
    window.addEventListener("costing:progress", update);
    return () => {
      window.removeEventListener("costing:resolution-sources", resolve);
      window.removeEventListener("costing:workspace", load);
      window.removeEventListener("costing:progress", update);
    };
  }, []);

  function records(kind) {
    if (kind === "catalog") return workspace.catalogs.filter((item) => item.indexed_at).map((item) => ({
      key: item.source_id, label: `${item.name} · ${item.file_name} · ${item.sha256.slice(0, 8)}`,
    }));
    const entries = workspace.uploads.filter((item) => item.kind === kind && item.is_latest
      && (kind !== "rfq" || /\.(xlsx|xlsm|xls|xlsb|ods|xltx|xltm|pdf|docx|txt|md|csv)$/i.test(item.filename))).map((item) => ({
      key: item.upload_id, label: `${item.filename} · v${item.version}`, sheets: item.sheets,
    }));
    return kind === "template" ? [{ key: "sample", label: "Bundled conveyor template" }, ...entries] : entries;
  }

  function invalidate() {
    setSaved(null);
    setProgress(null);
    window.dispatchEvent(new Event("costing:invalidate"));
  }

  function checkpoint() {
    past.current = [...past.current.slice(-39), { nodes, edges }];
    future.current = [];
    invalidate();
  }

  function restore(from, to) {
    const previous = from.current.pop();
    if (!previous) return;
    to.current.push({ nodes, edges });
    setNodes(previous.nodes);
    setEdges(previous.edges);
    invalidate();
  }

  function add(kind, position) {
    checkpoint();
    const item = node(crypto.randomUUID(), kind, position.x, position.y);
    setNodes((current) => [...current, item]);
    setSelected(item.id);
    setErrors([]);
  }

  async function uploadFiles(files, position) {
    if (!files.length) return;
    setBusy(true);
    setErrors([]);
    const added = [];
    try {
      for (const file of files) {
        const formats = workspace.workflow_upload_formats?.[kind];
        if (formats?.length && !formats.some((format) => file.name.toLowerCase().endsWith(format))) {
          throw Error(`Use ${formats.join(", ")} for ${types[kind].label}.`);
        }
        const response = await fetch(`/api/uploads?${new URLSearchParams({ kind, filename: file.name })}`, {
          method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file,
        });
        const data = await response.json();
        if (!response.ok) throw Error(data.error || "Upload failed.");
        const item = node(crypto.randomUUID(), kind, position.x, position.y + 145 * added.length,
          kind === "catalog" ? "" : data.upload_id);
        if (kind === "catalog") {
          item.data.pendingUpload = data.upload_id;
          item.data.pendingName = data.filename;
        }
        added.push(item);
      }
      setNotice(kind === "catalog" ? "Register the uploaded catalog in Catalogs, then select its index on the node." : "Files uploaded. Connect their handles to the workflow.");
    } catch (failure) {
      setErrors([failure.message]);
    } finally {
      if (added.length) {
        checkpoint();
        const placeholder = nodes.find((item) => item.data.kind === kind && !item.data.ref
          && !item.data.pendingUpload && ["rfq", "template"].includes(kind));
        if (placeholder) {
          setNodes((current) => [
            ...current.map((item) => item.id === placeholder.id ? { ...item, data: added[0].data } : item),
            ...added.slice(1),
          ]);
        } else {
          setNodes((current) => [...current, ...added]);
        }
        setSelected(placeholder?.id || added[0].id);
        await window.refreshCostingWorkspace?.();
      }
      setBusy(false);
    }
  }

  function configure(patch) {
    checkpoint();
    setNodes((current) => current.map((item) => item.id === selected
      ? { ...item, data: { ...item.data, ...patch } } : item));
  }

  function remove(id) {
    checkpoint();
    setNodes((current) => current.filter((item) => item.id !== id));
    setEdges((current) => current.filter((item) => item.source !== id && item.target !== id));
    setSelected(null);
    setContext(null);
  }

  function validConnection(connection) {
    const left = nodes.find((item) => item.id === connection.source);
    const right = nodes.find((item) => item.id === connection.target);
    return Boolean(left && right && allowed[left.data.kind]?.includes(right.data.kind)
      && !edges.some((item) => item.source === left.id && item.target === right.id));
  }

  function graph() {
    return { name, nodes: nodes.map((item) => ({
      id: item.id, kind: item.data.kind, x: item.position.x, y: item.position.y,
      ref: item.data.ref, note: item.data.note,
    })), edges: edges.map(({ source, target }) => ({ source, target })) };
  }

  async function validate(finalize, reusable = false) {
    open("workflow-actions");
    setBusy(true);
    setErrors([]);
    setNotice("");
    try {
      const candidate = graph();
      if (reusable) candidate.nodes = candidate.nodes.map((item) =>
        item.kind === "rfq" ? { ...item, ref: "" } : item);
      const endpoint = reusable ? "/api/workflows?reusable=1" : finalize ? "/api/workflows" : "/api/workflows/validate";
      const result = await request(endpoint, candidate);
      setErrors(result.errors);
      if (result.errors.length) return;
      if (finalize) {
        if (reusable) setNodes((current) => current.map((item) =>
          item.data.kind === "rfq" ? { ...item, data: { ...item.data, ref: "", pendingName: "" } } : item));
        setSaved(result);
        setNotice(reusable ? "Reusable workflow saved to the library." : "Workflow finalized and saved to the library.");
      } else setNotice("Connections and file selections passed validation.");
    } catch (failure) {
      setErrors([failure.message]);
    } finally {
      setBusy(false);
    }
  }

  async function showLibrary() {
    setTab("library");
    try {
      const result = await request("/api/workflows");
      setLibrary(result.workflows);
    } catch (failure) {
      setErrors([failure.message]);
    }
  }

  async function load(id) {
    try {
      const data = await request(`/api/workflows/${encodeURIComponent(id)}`);
      checkpoint();
      setName(data.graph.name);
      setNodes(data.graph.nodes.map((item) => node(item.id, item.kind, item.x, item.y, item.ref, item.note)));
      setEdges(data.graph.edges.map((item) => edge(item.source, item.target)));
      setErrors(data.errors);
      setSaved(data.plan ? data : null);
      setTab("canvas");
      setSelected(null);
      setNotice(data.plan ? "Saved workflow loaded." : "");
      setTimeout(() => canvas.fitView({ padding: 0.14 }), 120);
    } catch (failure) {
      setErrors([failure.message]);
    }
  }

  function run(analyzeWithCodex = false) {
    if (!saved?.plan.rfq_id) return;
    open("monitor");
    setTab("monitor");
    setProgress({ stage: "analyzer", message: "Preparing RFQ review." });
    window.dispatchEvent(new CustomEvent("costing:execute", { detail: { ...saved, analyzeWithCodex } }));
  }

  function arrange() {
    checkpoint();
    const columns = { rfq: 0, template: 0, catalog: 0, supplement: 0, instructions: 0, analyzer: 1, lookup: 2, approval: 3, engine: 4, output: 5 };
    const counts = {};
    setNodes(nodes.map((item) => {
      const column = columns[item.data.kind];
      const row = counts[column] || 0;
      counts[column] = row + 1;
      return { ...item, position: { x: column * 152, y: (column === 0 ? 65 : 145) + row * 140 } };
    }));
    setTimeout(() => canvas.fitView({ padding: 0.14 }), 80);
  }

  const target = nodes.find((item) => item.id === selected);
  const decorated = nodes.map((item) => {
    const subtitle = records(item.data.kind).find((file) => file.key === item.data.ref)?.label;
    const stage = progress?.stage;
    const state = stage === "error" && ["engine", "output"].includes(item.data.kind) ? "failed"
      : stage === "output" ? "succeeded" : stage === item.data.kind ? "working" : "";
    return { ...item, data: { ...item.data, subtitle: subtitle || item.data.pendingName || (types[item.data.kind].file ? "Choose a file" : ""), stage: state } };
  });

  const approval = nodes.find((item) => item.data.kind === "approval");
  const bottom = Math.max(0, ...nodes.map((item) => item.position.y)) + 175;
  const sourceNodes = sources.map((source, index) => ({
    ...node(`review:${source.id}`, source.kind, (approval?.position.x ?? 0) - 190 + (index % 4) * 160,
      bottom + Math.floor(index / 4) * 145),
    draggable: false, selectable: false, deletable: false, connectable: false,
    data: { kind: source.kind, subtitle: source.label },
  }));
  const sourceEdges = approval ? sourceNodes.map((item) => ({
    ...edge(item.id, approval.id), deletable: false, selectable: false, style: { strokeDasharray: "5 4" },
  })) : [];

  return <div className="builder">
    <div className="builder-tabs" aria-label="Workflow views">
      <button type="button" aria-pressed={tab === "canvas"} onClick={() => setTab("canvas")}><Network size={20}/> Visual costing workflow</button>
      <button type="button" aria-pressed={tab === "library"} onClick={showLibrary}><FolderOpen size={20}/> Workflow library</button>
      <button type="button" aria-pressed={tab === "monitor"} onClick={() => setTab("monitor")}><CirclePlay size={20}/> Run &amp; monitor</button>
    </div>
    {tab === "canvas" && <div className={`builder-grid ${opened("palette") ? "" : "palette-collapsed"}`}>
      <div className="builder-main">
        <header className="builder-toolbar">
          <div><h3><Network size={20}/> Workflow Builder</h3>
            {opened("canvas") && <p>{progress?.message || "Drop files onto the canvas and connect their nodes."}</p>}</div>
          <div className="builder-actions" hidden={!opened("canvas")}>
            <button type="button" className="secondary icon-button" title="Undo" aria-label="Undo" onClick={() => restore(past, future)}><Undo2 size={18}/></button>
            <button type="button" className="secondary icon-button" title="Redo" aria-label="Redo" onClick={() => restore(future, past)}><Redo2 size={18}/></button>
            <button type="button" className="secondary icon-button" title="Fit to canvas" aria-label="Fit to canvas" onClick={() => canvas.fitView({ padding: .12 })}><Maximize size={17}/></button>
            <button type="button" className="secondary icon-button" title="Arrange nodes" aria-label="Arrange nodes" onClick={arrange}><LayoutGrid size={17}/></button>
            <button type="button" disabled={busy} onClick={() => validate(true)}><Check size={18}/> Finalize Workflow</button>
          </div>
          {fold("canvas", "Workflow Builder")}
        </header>
        <div id="builder-content-canvas" hidden={!opened("canvas")}
          className={`builder-surface ${opened("upload") ? "" : "upload-collapsed"}`}>
          <aside className="builder-upload">
            <div className="builder-section-header"><h3>Upload files</h3>{fold("upload", "Upload files")}</div>
            <div id="builder-content-upload" className="builder-upload-fields" hidden={!opened("upload")}>
            <div className="upload-drop" onDragOver={(event) => event.preventDefault()} onDrop={(event) => {
              event.preventDefault(); uploadFiles([...event.dataTransfer.files], { x: -170, y: 105 });
            }}>
              <UploadCloud size={39}/><strong>Drop a file to add its node</strong>
            </div>
            <label>File category<select value={kind} onChange={(event) => setKind(event.target.value)}>
              {fileTypes.map(([key, value]) =>
                <option key={key} value={key}>{value.label}</option>)}
            </select></label>
            <small className="builder-formats">{workspace.workflow_upload_formats?.[kind]?.join(", ")}</small>
            <input ref={fileInput} type="file" multiple hidden accept={workspace.workflow_upload_formats?.[kind]?.join(",")}
              onChange={(event) => { uploadFiles([...event.target.files], { x: -170, y: 105 }); event.target.value = ""; }}/>
            <button type="button" className="secondary" disabled={busy} onClick={() => fileInput.current.click()}><FolderOpen size={17}/> Browse Files</button>
            </div>
          </aside>
          <div className="builder-flow" onDragOver={(event) => event.preventDefault()} onDrop={(event) => {
            event.preventDefault();
            const position = canvas.screenToFlowPosition({ x: event.clientX, y: event.clientY });
            const type = event.dataTransfer.getData("application/x-costing-node");
            if (type && types[type]) add(type, position);
            else if (event.dataTransfer.files.length) uploadFiles([...event.dataTransfer.files], position);
          }}>
            <ReactFlow nodes={[...decorated, ...sourceNodes]} edges={[...edges.map((item) => ({ ...item, animated: progress?.stage === "engine" })), ...sourceEdges]}
              nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 0.12 }} minZoom={0.2} maxZoom={2.5}
              onNodesChange={(changes) => { if (changes.some((item) => item.type === "remove")) checkpoint(); changeNodes(changes); }}
              onEdgesChange={(changes) => { if (changes.some((item) => item.type === "remove")) checkpoint(); changeEdges(changes); }}
              onNodeDragStart={checkpoint} isValidConnection={validConnection}
              onConnect={(connection) => { checkpoint(); setEdges((current) => addEdge(edge(connection.source, connection.target), current)); }}
              onNodeDoubleClick={(_, item) => { if (item.selectable === false) return; open("settings"); setSelected(item.id); setContext(null); }}
              onPaneClick={() => setContext(null)}
              onNodeContextMenu={(event, item) => {
                event.preventDefault();
                if (item.selectable === false) return;
                setContext({ id: item.id, x: event.clientX, y: event.clientY });
              }}
              proOptions={{ hideAttribution: true }}>
              <Background gap={17} size={1} color="#c9d9ee" />
              <Controls position="bottom-right" />
              {grid && <MiniMap position="bottom-left" pannable zoomable />}
            </ReactFlow>
          </div>
        </div>
      </div>
      <aside className="builder-palette">
        <div className="builder-section-header"><h3>Workflow nodes</h3>{fold("palette", "Workflow nodes")}</div>
        <div id="builder-content-palette" hidden={!opened("palette")}>
        {[[ "Upload types", fileTypes ], [ "Processing steps", processingTypes ]].map(([heading, items]) =>
          <div className="palette-group" key={heading}>
            <h4>{heading}</h4>
            {items.map(([key, value]) => <button type="button" className="palette-node" draggable key={key}
              onDragStart={(event) => event.dataTransfer.setData("application/x-costing-node", key)}
              onClick={() => {
                if (value.file) setKind(key);
                add(key, { x: 150 + nodes.length * 18, y: 340 });
              }}>
              <span className={`graph-ball ball-${value.color}`}><value.Icon size={16}/></span>
              <span className="palette-label">{value.label}</span><ChevronRight size={15} aria-hidden="true"/>
            </button>)}
          </div>)}
        <button type="button" className="secondary minimap-button" aria-pressed={grid} onClick={() => setGrid(!grid)}>Minimap</button>
        </div>
      </aside>
    </div>}
    {tab === "library" && <section className="builder-panel">
      <div className="builder-section-header"><h3>Saved workflows</h3>{fold("library", "Saved workflows")}</div>
      <div id="builder-content-library" hidden={!opened("library")}>
      {library.length ? library.map((item) => <div key={item.workflow_id} className="entry">
        <strong>{item.name}</strong><button type="button" className="secondary" onClick={() => load(item.workflow_id)}>Load</button>
      </div>) : <p>Finalize a workflow to save it here.</p>}
      </div>
    </section>}
    {tab === "monitor" && <section className="builder-panel">
      <div className="builder-section-header"><h3>Run &amp; monitor</h3>{fold("monitor", "Run and monitor")}</div>
      <div id="builder-content-monitor" hidden={!opened("monitor")}>
      <p>{progress?.message || (saved ? "Run the finalized workflow to begin review." : "Finalize a workflow before running it.")}</p>
      {progress && <div className="form-grid">
        <a href="#rfq-review">Open RFQ and approval review</a>
        <a href="#ai-analysis">Open AI analysis and mapping drafts</a>
      </div>}
      {!!sources.length && <ul aria-label="Sources added during review">{sources.map((source) =>
        <li key={source.id}><strong>{types[source.kind].label}</strong> · {source.label}</li>)}</ul>}
      {progress?.stage === "output" && <div className="form-grid">
        <a className="download-link" href={`/api/runs/${progress.runId}/download/workbook`}>Download Excel</a>
        <a className="download-link" href={`/api/runs/${progress.runId}/download/bundle`}>Download audit ZIP</a>
      </div>}
      </div>
    </section>}
    <div className="builder-panel">
      <div className="builder-section-header"><h3>Workflow actions</h3>{fold("workflow-actions", "Workflow actions")}</div>
      <div className="builder-footer" id="builder-content-workflow-actions" hidden={!opened("workflow-actions")}>
      <label>Workflow name<input maxLength={100} value={name} onChange={(event) => { setName(event.target.value); invalidate(); }}/></label>
      <button className="secondary" type="button" disabled={busy} onClick={() => validate(false)}>Validate workflow</button>
      <button type="button" className="secondary" disabled={busy} onClick={() => validate(true, true)}>Save reusable workflow</button>
      <button type="button" disabled={!saved?.plan.rfq_id || busy} onClick={() => run()}><CirclePlay size={17}/> Run workflow</button>
      <button type="button" className="secondary" disabled={!saved?.plan.rfq_id || busy} onClick={() => run(true)}>Run with Codex</button>
      <p role="status">{notice}</p>
      {!!errors.length && <ul className="error" role="alert">{errors.map((error) => <li key={error}>{error}</li>)}</ul>}
      </div>
    </div>
    {target && tab === "canvas" && <div className="builder-inspector" role="dialog" aria-label={`Configure ${types[target.data.kind].label}`}>
      <header className="builder-section-header"><h3>{types[target.data.kind].label}</h3>
        <div className="builder-actions"><button type="button" className="secondary icon-button"
          aria-label="Close node settings" onClick={() => setSelected(null)}><X size={17}/></button>
          {fold("settings", "Node settings")}</div></header>
      <div className="builder-inspector-fields" id="builder-content-settings" hidden={!opened("settings")}>
      {types[target.data.kind].file && <label>{target.data.kind === "catalog" ? "Indexed source" : "Uploaded version"}
        <select value={target.data.ref} onChange={(event) => configure({ ref: event.target.value })}>
          <option value="">Choose a source</option>
          {records(target.data.kind).map((file) => <option key={file.key} value={file.key}>{file.label}</option>)}
        </select>
      </label>}
      {!!records(target.data.kind).find((file) => file.key === target.data.ref)?.sheets?.length &&
        <p>Worksheets: {records(target.data.kind).find((file) => file.key === target.data.ref).sheets.join(", ")}</p>}
      {(target.data.kind === "catalog" || target.data.kind === "lookup") && <a href="#catalogs" onClick={() => {
        if (target.data.pendingUpload) document.getElementById("catalog-file").value = `upload:${target.data.pendingUpload}`;
      }}>Open catalog worksheet and column mapping</a>}
      {["template", "analyzer", "supplement", "instructions"].includes(target.data.kind) && <a href="#mapping" onClick={() => {
        document.querySelector(".workflow-setup").open = true;
        const chosen = target.data.kind === "template" ? target : nodes.find((item) => item.data.kind === "template");
        if (chosen?.data.ref) {
          const select = document.getElementById("mapping-template");
          select.value = chosen.data.ref === "sample" ? "" : chosen.data.ref;
          select.dispatchEvent(new Event("change"));
        }
        if (target.data.kind === "instructions" && target.data.ref) {
          document.getElementById("mapping-instructions").value = target.data.ref;
        }
      }}>Open template mapping and dependencies</a>}
      <label>Processing notes (stored with the workflow)<textarea rows={3} maxLength={2000} value={target.data.note}
        onChange={(event) => configure({ note: event.target.value })}/></label>
      <button type="button" className="secondary" onClick={() => remove(target.id)}>Remove node</button>
      </div>
    </div>}
    {context && <div className="builder-context" style={{ left: context.x, top: context.y }}>
      <button className="secondary" type="button" onClick={() => { setSelected(context.id); setContext(null); }}>Configure node</button>
      <button className="secondary" type="button" onClick={() => remove(context.id)}>Remove node</button>
    </div>}
  </div>;
}

createRoot(document.getElementById("graph-builder")).render(<ReactFlowProvider><Builder/></ReactFlowProvider>);
