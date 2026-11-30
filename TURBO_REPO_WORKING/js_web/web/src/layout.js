// Graph -> React Flow nodes/edges (tested in layout.test.js). Column = the task's layer from backend/engine.py
// (longest chain of dependencies below it); each column is centred against the tallest one.

export const COL_W = 260;
export const ROW_H = 44;

export function toFlow(graph, states) {
  if (!graph) return { nodes: [], edges: [] };
  const cols = {};
  for (const t of graph.tasks) (cols[t.layer] ??= []).push(t);
  const tallest = Math.max(...Object.values(cols).map((c) => c.length));
  const nodes = [];
  for (const [layer, col] of Object.entries(cols)) {
    const offset = ((tallest - col.length) * ROW_H) / 2;
    col.forEach((t, row) => nodes.push({
      id: t.id,
      position: { x: Number(layer) * COL_W, y: offset + row * ROW_H },
      data: { label: t.label },
      className: `task ${states[t.id] ?? "idle"}`,
      sourcePosition: "right",
      targetPosition: "left",
    }));
  }
  const edges = graph.edges.map((e) => ({
    id: `${e.from}->${e.to}`,
    source: e.from,
    target: e.to,
    animated: states[e.to] === "running",
  }));
  return { nodes, edges };
}
