import { useEffect, useMemo, useReducer, useState } from "react";
import { ReactFlow, Background, Controls } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { api, connectEvents } from "./api.js";
import { initialState, reduce, counts } from "./state.js";
import { toFlow } from "./layout.js";

const sec = (ms) => (ms === undefined || ms === null ? "–" : `${(ms / 1000).toFixed(2)} s`);
const ACTIONS = [
  ["touch", "Touch (time only)"],
  ["comment", "Add a comment"],
  ["code", "Change code"],
  ["restore", "Restore"],
];

export default function App() {
  const [projects, setProjects] = useState([]);
  const [project, setProject] = useState(null);
  const [s, dispatch] = useReducer(reduce, initialState(null));
  const [files, setFiles] = useState([]);
  const [file, setFile] = useState("");
  const [selected, setSelected] = useState(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState("");              // "clean" | "ninja" | "action" while a request runs

  useEffect(() => { api.projects().then((ps) => { setProjects(ps); setProject(ps[0]?.name ?? null); }).catch(fail); }, []);

  // live events (one socket for the page; state.js ignores other projects' events)
  useEffect(() => connectEvents((ev) => dispatch({ type: "event", ev })), []);

  // on project change: graph, then the current/last build state, then the demo files
  useEffect(() => {
    if (!project) return;
    setSelected(null);
    setMessage("");
    dispatch({ type: "reset", project });
    (async () => {
      try {
        dispatch({ type: "graph_loaded", graph: await api.graph(project) });
        dispatch({ type: "status_loaded", status: await api.status(project) });
        const fs = await api.files(project);
        setFiles(fs);
        setFile(fs[0] ?? "");
      } catch (e) { fail(e); }
    })();
  }, [project]);

  function fail(e) { setMessage(`Error: ${e.message}`); }

  async function run(kind, fn) {
    setBusy(kind);
    setMessage("");
    try { await fn(); } catch (e) { fail(e); } finally { setBusy(""); }
  }

  const build = () => run("build", () => api.build(project));
  const clean = () => run("clean", async () => {
    const r = await api.clean(project);
    dispatch({ type: "cleaned" });
    setMessage(`Clean: removed ${r.removed} files (ours)` + (r.removed_ninja != null ? `, ${r.removed_ninja} (Ninja)` : ""));
  });
  const ninja = () => run("ninja", async () => dispatch({ type: "ninja_result", result: await api.ninja(project) }));
  const act = (a) => run("action", async () => {
    await api.action(project, a, file);
    setMessage(`${ACTIONS.find((x) => x[0] === a)[1]}: ${file}`);
  });

  const flow = useMemo(() => toFlow(s.graph, s.states), [s.graph, s.states]);
  const c = counts(s);
  const locked = s.running || busy !== "";
  const task = s.graph?.tasks.find((t) => t.id === selected);
  const sum = s.summary;

  return (
    <div className="app">
      <header>
        <div className="title">
          <h1>Dependency-aware parallel build engine</h1>
          <span className="sub">Team 10 · our engine vs Ninja on the same project</span>
        </div>
        <select value={project ?? ""} onChange={(e) => setProject(e.target.value)} disabled={locked}>
          {projects.map((p) => <option key={p.name} value={p.name} disabled={!p.ready}>{p.name}</option>)}
        </select>
        <button className="primary" onClick={build} disabled={locked || !s.graph}>
          {s.running ? "Building…" : "Build (ours)"}
        </button>
        <button onClick={ninja} disabled={locked}>{busy === "ninja" ? "Ninja running…" : "Run Ninja"}</button>
        <button onClick={clean} disabled={locked}>Clean</button>
      </header>

      <section className="stats">
        {["waiting", "running", "ran", "skipped", "failed"].map((k) => (
          <span key={k} className={`chip ${k}`}>{k} <b>{c[k]}</b></span>
        ))}
        <span className="sep" />
        <span>Ours: <b>{sec(sum?.ms.total)}</b>{sum && ` (${sum.ran} ran, ${sum.skipped} skipped)`}</span>
        <span>Ninja: <b>{sec(s.ninja?.wall_ms)}</b>{s.ninja && ` (${s.ninja.ran} ran)`}</span>
        {sum && (
          <span className="phases">
            parse {sec(sum.ms.parse)}{sum.parse_cache_hit ? " (cache)" : ""} · check {sec(sum.ms.check)} · run {sec(sum.ms.run)}
          </span>
        )}
      </section>

      <section className="actions">
        <span>Change a source file:</span>
        <select value={file} onChange={(e) => setFile(e.target.value)} disabled={locked}>
          {files.map((f) => <option key={f}>{f}</option>)}
        </select>
        {ACTIONS.map(([a, label]) => (
          <button key={a} onClick={() => act(a)} disabled={locked || !file}>{label}</button>
        ))}
        {(message || s.error) && <span className={`msg ${(s.error || message.startsWith("Error")) ? "bad" : ""}`}>{s.error ? `Error: ${s.error}` : message}</span>}
        {sum && !sum.ok && <span className="msg bad">Build failed at {sum.failed.id}</span>}
      </section>

      <main>
        <div className="graph">
          <ReactFlow key={project} nodes={flow.nodes} edges={flow.edges} fitView minZoom={0.05}
                     nodesDraggable={false} nodesConnectable={false}
                     onNodeClick={(_, n) => setSelected(n.id)} onPaneClick={() => setSelected(null)}>
            <Background gap={24} />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>
        <aside>
          {task ? (
            <>
              <h2>{task.label}</h2>
              <dl>
                <dt>Output</dt><dd>{task.id}</dd>
                <dt>State</dt><dd><span className={`chip ${s.states[task.id]}`}>{s.states[task.id]}</span></dd>
                <dt>Time</dt><dd>{sec(s.times[task.id])}</dd>
                <dt>Kind</dt><dd>{task.kind}</dd>
                <dt>Inputs</dt><dd>{task.inputs.map((i) => <div key={i}>{i}</div>)}</dd>
                <dt>Command</dt><dd><code>{task.command}</code></dd>
                {s.outputs[task.id] && (<><dt>Compiler output</dt><dd><pre>{s.outputs[task.id]}</pre></dd></>)}
              </dl>
            </>
          ) : (
            <div className="hint">
              <h2>How to read this</h2>
              <p>Each box is one build task; arrows go from a task to the tasks that need its output.</p>
              <ul className="legend">
                {["idle", "waiting", "running", "ran", "skipped", "failed"].map((k) => <li key={k}><span className={`chip ${k}`}>{k}</span></li>)}
              </ul>
              <p><b>skipped</b> = our verifying trace (SHA-256 of command, inputs and headers) found nothing changed.</p>
              <p>{s.graph ? `${s.graph.tasks.length} tasks · ${s.graph.parse_cache_hit ? "graph reused from the parse cache"
                : `build.ninja parsed in ${sec(s.graph.parse_ms)}`}` : "Loading…"}</p>
              <p>Click a task for its command and inputs.</p>
            </div>
          )}
        </aside>
      </main>
    </div>
  );
}
