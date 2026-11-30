// Thin wrappers around backend/app.py. The login cookie is HttpOnly and sent by the browser (same origin).
// Errors carry the server's "detail" message and the HTTP status.
async function req(method, url, body) {
  const r = await fetch(url, {
    method,
    credentials: "same-origin",
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    const e = new Error(data.detail || `${r.status} ${r.statusText}`);
    e.status = r.status;
    throw e;
  }
  return data;
}

const P = (id) => `/api/projects/${id}`;

export const api = {
  register: (username, password) => req("POST", "/api/register", { username, password }),
  login: (username, password) => req("POST", "/api/login", { username, password }),
  logout: () => req("POST", "/api/logout"),
  me: () => req("GET", "/api/me"),
  available: () => req("GET", "/api/available"),
  projects: () => req("GET", "/api/projects"),
  addProject: (path) => req("POST", "/api/projects", { path }),
  graph: (id) => req("GET", `${P(id)}/graph`),
  status: (id) => req("GET", `${P(id)}/status`),
  history: (id) => req("GET", `${P(id)}/history`),
  build: (id) => req("POST", `${P(id)}/build`),
  turbo: (id) => req("POST", `${P(id)}/turbo`),
  clean: (id) => req("POST", `${P(id)}/clean`),
  files: (id) => req("GET", `${P(id)}/files`),
  action: (id, action, file) => req("POST", `${P(id)}/action`, { action, file }),
};

// Live events; reconnects after a drop (e.g. server restart). Only the logged-in user's events arrive.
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
