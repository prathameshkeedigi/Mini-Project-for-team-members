// Page state as pure functions (tested in state.test.js). Events come from backend/app.py over /api/events.
// Task states: idle (no build yet) | waiting | running | ran | skipped | failed

export const STATES = ["idle", "waiting", "running", "ran", "skipped", "failed"];

export function initialState(project) {
  return { project, graph: null, states: {}, times: {}, outputs: {}, running: false, summary: null,
           error: null, turbo: null, history: [] };
}

const all = (graph, value) => Object.fromEntries((graph?.tasks ?? []).map((t) => [t.id, value]));

export function reduce(s, a) {
  switch (a.type) {
    case "reset":
      return initialState(a.project);

    case "graph_loaded":
      return { ...s, graph: a.graph, states: all(a.graph, "idle"), times: {}, outputs: {} };

    case "status_loaded": {
      const st = a.status;
      const states = all(s.graph, st.running ? "waiting" : "idle");
      const times = {}, outputs = {};
      for (const [id, v] of Object.entries(st.states)) {
        states[id] = v.state;
        if (v.ms !== undefined) times[id] = v.ms;
        if (v.output !== undefined) outputs[id] = v.output;
      }
      return { ...s, states, times, outputs, running: st.running, summary: st.summary, error: st.error };
    }

    case "event": {
      const ev = a.ev;
      if (ev.project !== s.project) return s;
      if (ev.type === "build_start")
        return { ...s, states: all(s.graph, "waiting"), times: {}, outputs: {}, running: true, summary: null, error: null };
      if (ev.type === "task") {
        const next = { ...s, states: { ...s.states, [ev.id]: ev.state } };
        if (ev.ms !== undefined) next.times = { ...s.times, [ev.id]: ev.ms };
        if (ev.output !== undefined) next.outputs = { ...s.outputs, [ev.id]: ev.output };
        return next;
      }
      if (ev.type === "build_end") return { ...s, running: false, summary: ev.summary };
      if (ev.type === "build_error") return { ...s, running: false, error: ev.error };
      return s;
    }

    case "cleaned":
      return { ...s, states: all(s.graph, "idle"), times: {}, outputs: {}, summary: null, error: null };

    case "turbo_result":
      return { ...s, turbo: a.result };

    case "history_loaded":
      return { ...s, history: a.history };

    default:
      return s;
  }
}

export function counts(s) {
  const c = Object.fromEntries(STATES.map((k) => [k, 0]));
  for (const v of Object.values(s.states)) c[v] += 1;
  return c;
}
