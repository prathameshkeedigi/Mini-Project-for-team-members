# Demo website: requirements and design

Written 2026-11-18 (Session 12) from the timing study results (`timing_study/results/experiments/`).

## 1. Goal

One web page that runs **our engine** (the best combination found in the RCA, steps 2–6) on real C projects,
shows the task graph live, and compares with Ninja on the same project.

## 2. Requirements

| ID | Requirement | Test |
|---|---|---|
| R1 | Pick a project (zlib, zstd). Each has its own source copy and build folders. | test_server: projects |
| R2 | Show the task graph (one node per build task, edges = dependencies), laid out in layers. | test_engine: graph; test_server: graph |
| R3 | **Build**: run our engine; every task's state is streamed live: waiting → running → ran / skipped / failed. | test_engine: events; test_server: build |
| R4 | Stats: tasks, ran, skipped, failed, total time, phase times (parse + whether the parse cache was used, check, run). | test_engine: summary |
| R5 | **Clean**: delete the outputs of all tasks. | test_engine: clean |
| R6 | Click a task: output, command, inputs, state, duration. | test_server: graph |
| R7 | Demo actions on one source file: **touch** (time only), **add a comment**, **change code**, **restore**. Only files inside the project's source folder. | test_server: actions |
| R8 | **Run Ninja** on the same project (its own build folder) and show its time next to ours. | test_server: ninja |
| R9 | One build at a time; a second request is refused (HTTP 409). | test_server: busy |

Engine correctness (must hold, from the timing study rule "correctness first"):

| ID | Rule | Test |
|---|---|---|
| C1 | Tasks run only after all their inputs are built. | test_engine |
| C2 | Second build with no change runs nothing. | test_engine |
| C3 | Time-only change (touch, branch switch) runs nothing (content trace). | test_engine |
| C4 | A content change reruns that task; dependents rerun only if their inputs' content changed. | test_engine |
| C5 | A header change (from gcc's `.d` file) reruns the compiles that include it. | test_engine (gcc) |
| C6 | A changed command reruns the task. A missing output reruns the task. | test_engine |
| C7 | Order-only inputs do not cause a rerun. | test_engine |
| C8 | On a failure: no new task starts, running ones finish, the failed task is reported, the next build retries it. | test_engine |
| C9 | Cycle, duplicate output, or a missing input nobody builds → error before anything runs. | test_engine |

## 3. Design

Best combination (evidence in `Claude_sessions.md`, Session 12, point 7):

| Part | Choice | Evidence |
|---|---|---|
| Parser | `Build_ninja_proof/tools/ninja_parse.py` (proven 20/20), not modified | Session 7 |
| Parse cache | parsed graph kept in memory; reused while build.ninja and every included file have the same SHA-256 | step 6: 107 ms load vs 3,883 ms parse |
| Rebuilder | **hybrid**: stat; read + SHA-256 only when mtime/size changed; fingerprint = SHA-256(command + inputs + headers) | step 3 |
| Store | SQLite, **WAL** + synchronous=NORMAL, commit per task | step 2 |
| Scheduler | graphlib + ThreadPoolExecutor, **critical-path** priority (Ninja's weights), **8 jobs** | step 5 |
| Start-up | engine runs **inside the web server** (no Python start per build) | step 4 |

Files:

```
demo_web/
  backend/engine.py     load_graph(), build(), clean()   (no web code)
  backend/server.py     FastAPI: REST + WebSocket, serves the built page
  backend/projects.py   project list and folder set-up (copy sources, cmake -G Ninja)
  tests/                pytest tests (written before the code)
  web/                  React + Vite + React Flow page; src/state.js is pure logic, tested with vitest
```

API:

| Method | Path | What |
|---|---|---|
| GET | /api/projects | names, whether set up |
| GET | /api/graph/{p} | nodes (id, label, kind, layer, command, inputs), edges |
| POST | /api/build/{p} | start our build (202); 409 if busy |
| POST | /api/clean/{p} | delete outputs |
| POST | /api/ninja/{p} | run Ninja in its own folder, return time + tasks |
| POST | /api/action/{p} | {action: touch / comment / code / restore, file} |
| GET | /api/files/{p} | source files allowed for actions |
| WS | /api/events | live events: build_start, task (id, state, ms), build_end (summary) |

Proposals (not yet confirmed by the team): plain CSS instead of Tailwind (fewer moving parts); zlib and zstd as
the two demo projects.
