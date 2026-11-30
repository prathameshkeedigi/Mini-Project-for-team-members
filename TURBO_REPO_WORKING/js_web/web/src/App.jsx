import { useEffect, useMemo, useReducer, useState } from "react";
import { ReactFlow, Background, Controls } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { api, connectEvents } from "./api.js";
import { initialState, reduce, counts } from "./state.js";
import { toFlow } from "./layout.js";

const sec = (ms) => (ms === undefined || ms === null ? "–" : `${(ms / 1000).toFixed(2)} s`);
const ACTIONS = [["touch", "Touch (time only)"], ["change", "Change code"], ["restore", "Restore"]];

export default function App() {
  const [user, setUser] = useState(undefined);         // undefined = checking, null = logged out
  useEffect(() => { api.me().then((u) => setUser(u.username)).catch(() => setUser(null)); }, []);
  if (user === undefined) return <div className="center">Loading…</div>;
  if (user === null) return <Login onDone={setUser} />;
  return <Projects user={user} onLogout={() => api.logout().finally(() => setUser(null))} />;
}

function Login({ onDone }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [msg, setMsg] = useState("");
  async function go(register) {
    setMsg("");
    try {
      if (register) await api.register(username, password);
      onDone((await api.login(username, password)).username);
    } catch (e) { setMsg(e.message); }
  }
  return (
    <div className="center">
      <form className="login" onSubmit={(e) => { e.preventDefault(); go(false); }}>
        <h1>Dependency-aware parallel build engine</h1>
        <span className="sub">Team 10 · JS monorepos · log in to see your projects</span>
        <input placeholder="username" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" />
        <input placeholder="password (8+ characters)" type="password" value={password}
               onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
        <div className="row">
          <button className="primary" type="submit">Log in</button>
          <button type="button" onClick={() => go(true)}>Register</button>
        </div>
        {msg && <span className="msg bad">{msg}</span>}
      </form>
    </div>
  );
}

function Projects({ user, onLogout }) {
  const [mine, setMine] = useState([]);
  const [avail, setAvail] = useState([]);
  const [pick, setPick] = useState("");
  const [current, setCurrent] = useState(null);
  const [msg, setMsg] = useState("");

  async function reload(selectId) {
    const [ps, av] = await Promise.all([api.projects(), api.available()]);
    setMine(ps);
    const free = av.filter((p) => !ps.some((m) => m.path === p));
    setAvail(free);
    setPick(free[0] ?? "");
    setCurrent((c) => selectId ?? c ?? ps[0]?.id ?? null);
  }
  useEffect(() => { reload().catch((e) => setMsg(e.message)); }, []);

  async function add() {
    setMsg("");
    try { const p = await api.addProject(pick); await reload(p.id); } catch (e) { setMsg(e.message); }
  }

  return (
    <div className="app">
      <header>
        <div className="title">
          <h1>Dependency-aware parallel build engine</h1>
          <span className="sub">Team 10 · our engine vs Turborepo on the same JS monorepo</span>
        </div>
        <span>My projects:</span>
        <select value={current ?? ""} onChange={(e) => setCurrent(Number(e.target.value))}>
          {mine.length === 0 && <option value="">(none yet)</option>}
          {mine.map((p) => <option key={p.id} value={p.id}>{p.name} ({p.path})</option>)}
        </select>
        <select value={pick} onChange={(e) => setPick(e.target.value)} disabled={avail.length === 0}>
          {avail.length === 0 && <option value="">no more projects</option>}
          {avail.map((p) => <option key={p}>{p}</option>)}
        </select>
        <button onClick={add} disabled={!pick}>Add project</button>
        <span className="user">{user}</span>
        <button onClick={onLogout}>Log out</button>
      </header>
      {msg && <section className="actions"><span className="msg bad">{msg}</span></section>}
      {current ? <ProjectView key={current} id={current} /> :
        <div className="center">Add a project to start (the list shows the JS monorepos on this server).</div>}
    </div>
  );
}

function ProjectView({ id }) {
  const [s, dispatch] = useReducer(reduce, initialState(id));
  const [files, setFiles] = useState([]);
  const [file, setFile] = useState("");
  const [selected, setSelected] = useState(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState("");

  const loadHistory = () => api.history(id).then((h) => dispatch({ type: "history_loaded", history: h }));

  useEffect(() => connectEvents((ev) => {
    dispatch({ type: "event", ev });
    if (ev.project === id && (ev.type === "build_end" || ev.type === "build_error")) loadHistory();
  }), [id]);

  useEffect(() => {
    (async () => {
      try {
        dispatch({ type: "graph_loaded", graph: await api.graph(id) });
        dispatch({ type: "status_loaded", status: await api.status(id) });
        await loadHistory();
        const fs = await api.files(id);
        setFiles(fs);
        setFile(fs[0] ?? "");
      } catch (e) { fail(e); }
    })();
  }, [id]);

  function fail(e) { setMessage(`Error: ${e.message}`); }
  async function run(kind, fn) {
    setBusy(kind);
    setMessage("");
    try { await fn(); } catch (e) { fail(e); } finally { setBusy(""); }
  }

  const build = () => run("build", () => api.build(id));
  const turbo = () => run("turbo", async () => { dispatch({ type: "turbo_result", result: await api.turbo(id) }); await loadHistory(); });
  const clean = () => run("clean", async () => {
    const r = await api.clean(id);
    dispatch({ type: "cleaned" });
    setMessage(`Clean: removed ${r.removed_folders} output/cache folders (ours + Turborepo)`);
  });
  const act = (a) => run("action", async () => {
    await api.action(id, a, file);
    setMessage(`${ACTIONS.find((x) => x[0] === a)[1]}: ${file}`);
  });

  const flow = useMemo(() => toFlow(s.graph, s.states), [s.graph, s.states]);
  const c = counts(s);
  const locked = s.running || busy !== "";
  const task = s.graph?.tasks.find((t) => t.id === selected);
  const sum = s.summary;

  return (
    <>
      <section className="stats">
        <button className="primary" onClick={build} disabled={locked || !s.graph}>{s.running ? "Building…" : "Build (ours)"}</button>
        <button onClick={turbo} disabled={locked}>{busy === "turbo" ? "Turborepo running…" : "Run Turborepo"}</button>
        <button onClick={clean} disabled={locked}>Clean</button>
        {["waiting", "running", "ran", "skipped", "failed"].map((k) => (
          <span key={k} className={`chip ${k}`}>{k} <b>{c[k]}</b></span>
        ))}
        <span className="sep" />
        <span>Ours: <b>{sec(sum?.ms.total)}</b>{sum && ` (${sum.ran} ran, ${sum.skipped} skipped)`}</span>
        <span>Turborepo: <b>{sec(s.turbo?.wall_ms)}</b>{s.turbo && ` (${s.turbo.ran} ran, ${s.turbo.cached} cached)`}</span>
      </section>

      <section className="actions">
        <span>Change a source file:</span>
        <select value={file} onChange={(e) => setFile(e.target.value)} disabled={locked}>
          {files.map((f) => <option key={f}>{f}</option>)}
        </select>
        {ACTIONS.map(([a, label]) => <button key={a} onClick={() => act(a)} disabled={locked || !file}>{label}</button>)}
        {(message || s.error) && <span className={`msg ${(s.error || message.startsWith("Error")) ? "bad" : ""}`}>{s.error ? `Error: ${s.error}` : message}</span>}
        {sum && !sum.ok && <span className="msg bad">Build failed at {sum.failed.id}</span>}
      </section>

      <main>
        <div className="graph">
          <ReactFlow nodes={flow.nodes} edges={flow.edges} fitView minZoom={0.05} nodesDraggable={false} nodesConnectable={false}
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
                <dt>Task</dt><dd>{task.id}</dd>
                <dt>State</dt><dd><span className={`chip ${s.states[task.id]}`}>{s.states[task.id]}</span></dd>
                <dt>Time</dt><dd>{sec(s.times[task.id])}</dd>
                <dt>Folder</dt><dd>{task.folder}</dd>
                <dt>Command</dt><dd><code>{task.command}</code> → <code>{task.script}</code></dd>
                <dt>Critical-path weight</dt><dd>{task.weight}</dd>
                {s.outputs[task.id] && (<><dt>Output</dt><dd><pre>{s.outputs[task.id]}</pre></dd></>)}
              </dl>
            </>
          ) : (
            <div className="hint">
              <h2>How to read this</h2>
              <p>Each box is one package's build task; arrows go from a package to the packages that use it.</p>
              <ul className="legend">
                {["idle", "waiting", "running", "ran", "skipped", "failed"].map((k) => <li key={k}><span className={`chip ${k}`}>{k}</span></li>)}
              </ul>
              <p><b>skipped</b> = same SHA-256 fingerprint as the last successful run (files, script, and the packages it uses).</p>
              <p>{s.graph ? `${s.graph.tasks.length} tasks` : "Loading…"} · click a task for details.</p>
            </div>
          )}
          <h2 className="hist">Build history</h2>
          <table className="history">
            <thead><tr><th>Tool</th><th>Time</th><th>Ran</th><th>Skipped / cached</th><th /></tr></thead>
            <tbody>
              {s.history.map((h, i) => (
                <tr key={i}><td>{h.tool === "ours" ? "Ours" : "Turborepo"}</td><td>{sec(h.ms)}</td><td>{h.ran}</td>
                  <td>{h.skipped}</td><td>{h.ok ? "✓" : "✗"}</td></tr>
              ))}
            </tbody>
          </table>
        </aside>
      </main>
    </>
  );
}
