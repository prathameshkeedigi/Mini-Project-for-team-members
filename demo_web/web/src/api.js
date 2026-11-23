// Thin wrappers around backend/server.py. Errors carry the server's "detail" message.
async function req(method, url, body) {
  const r = await fetch(url, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || `${r.status} ${r.statusText}`);
  return data;
}

export const api = {
  projects: () => req("GET", "/api/projects"),
  graph: (p) => req("GET", `/api/graph/${p}`),
  status: (p) => req("GET", `/api/status/${p}`),
  files: (p) => req("GET", `/api/files/${p}`),
  build: (p) => req("POST", `/api/build/${p}`),
  clean: (p) => req("POST", `/api/clean/${p}`),
  ninja: (p) => req("POST", `/api/ninja/${p}`),
  action: (p, action, file) => req("POST", `/api/action/${p}`, { action, file }),
};

// Live events; reconnects after a drop (e.g. server restart).
export function connectEvents(onEvent) {
  let ws, stopped = false;
  const open = () => {
    ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/events`);
    ws.onmessage = (m) => onEvent(JSON.parse(m.data));
    ws.onclose = () => { if (!stopped) setTimeout(open, 1000); };
  };
  open();
  return () => { stopped = true; ws.close(); };
}
