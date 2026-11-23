"""Writes 03_E1.html .. 03_E4.html: inputs -> 3 internal steps -> outputs, plus the state the engine owns.
Content comes from demo_web/backend/engine.py and server.py."""
import os
from html import escape

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINES = {
    "E1": ("e1", "E1 Dependency Graph Engine",
           ["build.ninja", "+ its include files", "(written by CMake)"],
           [["Parse cache", "SHA-256 of manifest", "files unchanged?", "→ reuse the graph"],
            ["Parser", "ninja_parse.py", "(proven on 20/20", "projects)"],
            ["Graph builder", "producer table:", "output → task;", "cycle check;", "critical-path weights"]],
           ["Task graph:", "tasks, deps,", "weights, commands", "or an error", "(nothing runs)"],
           "Owns: the in-memory parse cache (build folder → manifest hashes + parsed graph)."),
    "E2": ("e2", "E2 Parallel Scheduling and Execution Engine",
           ["Task graph (E1)", "jobs = 8"],
           [["Ready set", "TopologicalSorter:", "tasks whose", "dependencies", "are all done"],
            ["Priority heap", "longest chain first", "(critical path);", "ask E3: skip or run?"],
            ["Worker pool", "8 threads, each", "starts one GCC", "process; on failure", "start no new tasks"]],
           ["Task results", "(ran / skipped /", "failed, time)", "events → E4", "success → E3 saves"],
           "Owns: the ready heap, the set of running tasks and the 8 worker threads."),
    "E3": ("e3", "E3 Incremental Cache Engine",
           ["Task command,", "inputs, outputs", "(from E1);", "headers from", "gcc's .d file"],
           [["Hybrid file check", "stat: time + size;", "same as saved →", "reuse saved SHA;", "else SHA-256"],
            ["Fingerprint", "SHA-256 of the", "command + every", "input + header"],
            ["Decision", "same fingerprint", "and outputs exist", "→ skip;", "else → run"]],
           ["skip / run → E2", "after success:", "save fingerprint", "(SQLite WAL,", "commit per task)"],
           "Owns: SQLite file .demo_engine.sqlite — table fp (task → fingerprint, headers) and table files (path → time, size, SHA-256)."),
    "E4": ("e4", "E4 Monitoring and Performance Engine",
           ["User clicks", "(build, clean,", "edit, Ninja);", "engine events", "(from E2)"],
           [["REST API", "FastAPI routes;", "one job at a time", "(busy → 409);", "bad input → 400"],
            ["Event stream", "event → queue →", "WebSocket push", "to every open page"],
            ["Web page", "React: task graph", "coloured per state,", "build summary,", "Ninja comparison"]],
           ["Live view", "summary: ran,", "skipped, times;", "Ninja time for", "the same project"],
           "Owns: build status per project, the busy lock, and saved originals of files edited from the page."),
}

COLS = [(20, 195), (235, 415), (455, 635), (675, 855), (895, 1080)]


def box(x0, x1, lines, cls, head):
    cx = (x0 + x1) / 2
    out = [f'<rect x="{x0}" y="55" width="{x1 - x0}" height="160" rx="8" class="{cls}"/>',
           f'<text x="{cx}" y="82" class="tb">{escape(head)}</text>']
    for k, ln in enumerate(lines):
        out.append(f'<text x="{cx}" y="{108 + 22 * k}" class="ts">{escape(ln)}</text>')
    return "\n  ".join(out)


for eid, (cls, title, ins, steps, outs, owns) in ENGINES.items():
    parts = [box(*COLS[0], ins, "ext", "Inputs")]
    for k, st in enumerate(steps):
        parts.append(box(*COLS[k + 1], st[1:], cls, f"{k + 1}. {st[0]}"))
    parts.append(box(*COLS[4], outs[1:], "ext", outs[0] if eid != "E3" else "Outputs") if eid != "E3"
                 else box(*COLS[4], outs, "ext", "Outputs"))
    for (a0, a1), (b0, b1) in zip(COLS, COLS[1:]):
        parts.append(f'<line x1="{a1}" y1="135" x2="{b0 - 2}" y2="135" class="ln" marker-end="url(#a)"/>')
    parts.append('<rect x="235" y="235" width="620" height="50" rx="6" class="dbox"/>')
    parts.append(f'<text x="545" y="266" class="ts">{escape(owns) if len(owns) < 84 else ""}</text>')
    if len(owns) >= 84:                                     # two lines for the long E3 / E4 text
        cut = owns.rfind(" ", 0, 80)
        parts[-1] = (f'<text x="545" y="256" class="ts">{escape(owns[:cut])}</text>'
                     f'<text x="545" y="277" class="ts">{escape(owns[cut + 1:])}</text>')
    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><title>{eid} architecture</title><link rel="stylesheet" href="style.css"></head>
<body>
<svg width="1100" height="300" viewBox="0 0 1100 300" xmlns="http://www.w3.org/2000/svg">
  <defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto">
    <path d="M0,0 L10,5 L0,10 z" fill="#4B5563"/></marker></defs>
  <text x="550" y="30" class="tb">{escape(title)}</text>
  {chr(10).join("  " + p for p in parts)}
</svg>
</body></html>
"""
    open(os.path.join(HERE, f"03_{eid}.html"), "w", encoding="utf-8").write(html)
    print("wrote", eid)
