// Tests for src/state.js, written before it (TDD). Event shapes are the ones backend/server.py sends.
import { describe, it, expect } from "vitest";
import { initialState, reduce, counts } from "./state.js";

const graph = {
  tasks: [
    { id: "a.o", layer: 0 }, { id: "b.o", layer: 0 }, { id: "lib.a", layer: 1 },
  ],
  edges: [{ from: "a.o", to: "lib.a" }, { from: "b.o", to: "lib.a" }],
  parse_cache_hit: false, parse_ms: 3.2,
};
const loaded = () => reduce(initialState("zlib"), { type: "graph_loaded", graph });

describe("state", () => {
  it("starts with every task idle after the graph loads", () => {
    const s = loaded();
    expect(s.states).toEqual({ "a.o": "idle", "b.o": "idle", "lib.a": "idle" });
    expect(s.running).toBe(false);
  });

  it("build_start marks all tasks waiting and running=true", () => {
    const s = reduce(loaded(), { type: "event", ev: { type: "build_start", project: "zlib", tasks: 3, jobs: 8 } });
    expect(s.running).toBe(true);
    expect(Object.values(s.states)).toEqual(["waiting", "waiting", "waiting"]);
    expect(s.summary).toBe(null);
  });

  it("task events update one task, with its time", () => {
    let s = reduce(loaded(), { type: "event", ev: { type: "build_start", project: "zlib", tasks: 3 } });
    s = reduce(s, { type: "event", ev: { type: "task", project: "zlib", id: "a.o", state: "running" } });
    s = reduce(s, { type: "event", ev: { type: "task", project: "zlib", id: "b.o", state: "skipped" } });
    expect(s.states["a.o"]).toBe("running");
    s = reduce(s, { type: "event", ev: { type: "task", project: "zlib", id: "a.o", state: "ran", ms: 120.5 } });
    expect(s.states["a.o"]).toBe("ran");
    expect(s.times["a.o"]).toBe(120.5);
    expect(counts(s)).toEqual({ idle: 0, waiting: 1, running: 0, ran: 1, skipped: 1, failed: 0 });
  });

  it("keeps the output of a failed task", () => {
    let s = reduce(loaded(), { type: "event", ev: { type: "task", project: "zlib", id: "a.o", state: "failed", ms: 5, output: "error: x" } });
    expect(s.states["a.o"]).toBe("failed");
    expect(s.outputs["a.o"]).toBe("error: x");
  });

  it("build_end stores the summary and stops running", () => {
    let s = reduce(loaded(), { type: "event", ev: { type: "build_start", project: "zlib", tasks: 3 } });
    const summary = { ok: true, ran: 3, skipped: 0, tasks: 3, ms: { total: 900 } };
    s = reduce(s, { type: "event", ev: { type: "build_end", project: "zlib", summary } });
    expect(s.running).toBe(false);
    expect(s.summary).toEqual(summary);
  });

  it("build_error stops running and keeps the message", () => {
    let s = reduce(loaded(), { type: "event", ev: { type: "build_start", project: "zlib", tasks: 3 } });
    s = reduce(s, { type: "event", ev: { type: "build_error", project: "zlib", error: "cycle" } });
    expect(s.running).toBe(false);
    expect(s.error).toBe("cycle");
  });

  it("ignores events of another project", () => {
    const before = loaded();
    const after = reduce(before, { type: "event", ev: { type: "build_start", project: "zstd", tasks: 9 } });
    expect(after).toBe(before);
  });

  it("restores a build from /api/status (page reload during or after a build)", () => {
    const status = { running: true, summary: null, error: null, states: { "a.o": { state: "ran", ms: 7 } } };
    const s = reduce(loaded(), { type: "status_loaded", status });
    expect(s.running).toBe(true);
    expect(s.states).toEqual({ "a.o": "ran", "b.o": "waiting", "lib.a": "waiting" });
    expect(s.times["a.o"]).toBe(7);
  });

  it("status of a finished build: tasks not in it stay idle", () => {
    const status = { running: false, summary: { ok: true }, error: null, states: {} };
    const s = reduce(loaded(), { type: "status_loaded", status });
    expect(s.states["a.o"]).toBe("idle");
    expect(s.summary).toEqual({ ok: true });
  });

  it("cleaned resets states, times and summary", () => {
    let s = reduce(loaded(), { type: "event", ev: { type: "task", project: "zlib", id: "a.o", state: "ran", ms: 1 } });
    s = reduce(s, { type: "cleaned" });
    expect(s.states["a.o"]).toBe("idle");
    expect(s.times).toEqual({});
    expect(s.summary).toBe(null);
  });

  it("reset (project switch) starts fresh for the new project", () => {
    let s = reduce(loaded(), { type: "turbo_result", result: { ok: true } });
    s = reduce(s, { type: "reset", project: "zstd" });
    expect(s).toEqual(initialState("zstd"));
    const ev = { type: "build_start", project: "zstd", tasks: 0 };
    expect(reduce(s, { type: "event", ev }).running).toBe(true);
  });

  it("keeps the last Turborepo result", () => {
    const s = reduce(loaded(), { type: "turbo_result", result: { ok: true, wall_ms: 1800, ran: 2, cached: 1, total: 3 } });
    expect(s.turbo).toEqual({ ok: true, wall_ms: 1800, ran: 2, cached: 1, total: 3 });
  });

  it("stores the build history", () => {
    const rows = [{ tool: "turbo", ok: true, ms: 900, ran: 0, skipped: 3 }, { tool: "ours", ok: true, ms: 1200, ran: 3, skipped: 0 }];
    const s = reduce(loaded(), { type: "history_loaded", history: rows });
    expect(s.history).toEqual(rows);
  });
});
