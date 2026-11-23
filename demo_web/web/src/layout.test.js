// Tests for src/layout.js, written before it (TDD).
import { describe, it, expect } from "vitest";
import { toFlow, COL_W, ROW_H } from "./layout.js";

const graph = {
  tasks: [
    { id: "a.o", label: "a.o", layer: 0, kind: "compile" },
    { id: "b.o", label: "b.o", layer: 0, kind: "compile" },
    { id: "lib.a", label: "lib.a", layer: 1, kind: "library" },
  ],
  edges: [{ from: "a.o", to: "lib.a" }, { from: "b.o", to: "lib.a" }],
};

describe("layout", () => {
  it("one node per task, column = layer, rows inside a column", () => {
    const { nodes } = toFlow(graph, {});
    expect(nodes.map((n) => n.id)).toEqual(["a.o", "b.o", "lib.a"]);
    const pos = Object.fromEntries(nodes.map((n) => [n.id, n.position]));
    expect(pos["a.o"]).toEqual({ x: 0, y: 0 });
    expect(pos["b.o"]).toEqual({ x: 0, y: ROW_H });
    expect(pos["lib.a"].x).toBe(COL_W);
  });

  it("a column is centred against the tallest column", () => {
    const { nodes } = toFlow(graph, {});
    const lib = nodes.find((n) => n.id === "lib.a");
    expect(lib.position.y).toBe(ROW_H / 2);           // tallest column has 2 rows, this one 1
  });

  it("node class shows the state (idle when unknown)", () => {
    const { nodes } = toFlow(graph, { "a.o": "running" });
    expect(nodes[0].className).toBe("task running");
    expect(nodes[1].className).toBe("task idle");
  });

  it("one edge per dependency; edges into a running task are animated", () => {
    const { edges } = toFlow(graph, { "lib.a": "running" });
    expect(edges.map((e) => [e.source, e.target])).toEqual([["a.o", "lib.a"], ["b.o", "lib.a"]]);
    expect(edges.every((e) => e.animated)).toBe(true);
    expect(new Set(edges.map((e) => e.id)).size).toBe(2);
  });

  it("returns empty lists without a graph", () => {
    expect(toFlow(null, {})).toEqual({ nodes: [], edges: [] });
  });
});
