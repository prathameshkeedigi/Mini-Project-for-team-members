# Team 10 portfolio – S2 (latest version: same idea as S1, internals rebuilt after the root cause analysis; matches Ninja's speed)

Source of truth: `ROOT-CAUSE-ANALYSIS.md` (RCA). Mechanisms checked in `demo_web\backend\engine.py` and `server.py`.
Images (upload each to its field): `S2_architecture.png`, `S2_data_design.png`, `S2_algorithm.png`, `S2_security_design.png`.

---

## 1) Architecture  (image: `S2_architecture.png`)

### Architecture Key Decisions & Subsystems  (one per line)

- Style: layered (n-tier) architecture in one process, with client–server between the browser and the API. It is not MVC (no server-rendered views) and not microservices (one deployable process, in-process calls).
- Presentation tier: React single-page app (graph view, build controls, live status, Ninja comparison).
- Application tier: FastAPI server (REST API, job lock, WebSocket event hub, Ninja runner).
- Core engine tier: E1 Dependency Graph, E2 Parallel Scheduling and Execution, E3 Incremental Cache, as one Python library (engine.py).
- Data tier: project workspace on disk (sources, build.ninja, outputs) and the SQLite file .demo_engine.sqlite.
- Communication: browser → server over HTTP/JSON; server → browser over WebSocket (live task events); server → engine by direct function calls; engine → compiler as child processes; engine → database by SQL.
- Key decision: the engine runs inside the server process, so no new Python start-up per build (RCA step 4).
- Key decision: CMake writes build.ninja once at setup; the engine reads it with the same proven parser (20/20 projects identical to Ninja) plus an in-memory parse cache (RCA step 6).
- Result: full build 13,868 ms vs Ninja 14,059 ms (0.99×); no-op build 261 ms vs 1,111 ms (0.23×); 20/20 projects correct (RCA 7.2).

## 2) Data Design  (image: `S2_data_design.png`)

### Data Design Decisions & Entities  (one per line)

- Entity fp (task PK TEXT, fingerprint TEXT, headers TEXT): one row per task that last finished successfully.
- Entity files (path PK TEXT, mtime_ns INTEGER, size INTEGER, sha TEXT): one row per file the engine has hashed.
- Entity task (in memory only, not stored): rebuilt from build.ninja by E1; its key is its first output path.
- fingerprint = SHA-256(command + each input and header path with its sha, in sorted order; order-only inputs excluded), so fp depends on files through the file paths.
- headers in fp are the header paths read from gcc's .d file after a successful compile, so the next build can check them.
- Relations are by key value (task id, file path), with no foreign keys: tasks are not stored, so there is nothing to reference.
- Primary keys keep exactly one row per task and per file: saving uses INSERT OR REPLACE on the key (an upsert), so a row is updated, never duplicated.
- Buffer: at build start both tables are loaded into in-memory maps; during the build each file's sha is cached (memo), and a task's outputs are checked again after that task runs.
- Hybrid file check: if a file's mtime_ns and size equal the files row, its saved sha is reused without reading the file; otherwise the file is read and hashed again (RCA step 3).
- Write rule: a task's fp row (and any new files rows) is written only after its command exits with code 0, in one commit per finished task.
- Storage mode: WAL + synchronous = NORMAL. Saving on zlib fell from 424 ms to 72 ms, and after a crash 34 of 88 tasks were kept, the most of all modes (RCA step 2).
- Recovery: missing or unreadable saved data means "never built", so the task runs; a failed task has no new fp row, so it runs again next time.

## 3) Algorithm Design  (image: `S2_algorithm.png` – flowchart: Kahn's ready set → max-heap → free-worker check → skip or run → save or record failure → repeat)

### Algorithm Design Decisions & Invariants  (one per line)

- Topological order with Kahn's algorithm (Python graphlib.TopologicalSorter); a cycle is refused before anything runs; O(V + E).
- Critical-path priority: weight(task) = 1 (0 for phony) + the largest weight among the tasks that use its output, i.e. the longest chain to the end, as Ninja's ComputeCriticalPath.
- Ready tasks wait in a max-heap keyed on that weight; push and pop are O(log V); the longest chain starts first.
- Why: critical path beat first-in-first-out on all 3 test projects (zlib 2.59 → 2.38 s, zstd 28.2 → 27.8 s, synthetic 1,000 tasks 33.6 → 33.1 s) (RCA step 5).
- Worker pool of 8 threads; free workers = 8 − tasks running; the loop sleeps until any task finishes (wait FIRST_COMPLETED).
- Why 8: 8 jobs was the best setting; 16 gave about the same, and 18 (Ninja's default here) was slower for both tools (RCA step 5).
- Skip rule: a task is skipped only if its fingerprint equals the saved one and all its outputs exist; otherwise it runs.
- Invariant: a task starts only after every task it depends on has finished or been skipped.
- Invariant: never more than 8 tasks run at the same time.
- Invariant: a fingerprint is saved only after exit code 0.
- Invariant: after a failure no new task starts; tasks already running finish, and those that succeed are saved.
- Task states: waiting → ready → running → ran / skipped / failed; after a failure, tasks that never started are not run.

## 4) Security Design  (image: `S2_security_design.png`)

### Security & Concurrency Controls  (one per line)

- Trust boundary: the server accepts connections only from this PC (127.0.0.1:8000, uvicorn's default host).
- Input validation: an unknown project gives 404; an unknown action or a file not on the project's allow-list gives 400.
- Path check: the real path of an edited file must stay inside the project's source folder (blocks ../ path tricks) → otherwise 400.
- Bad build.ninja (syntax error, cycle, duplicate output, missing input with no rule) is refused before any command runs.
- Concurrency lock: only one build, clean or Ninja run at a time; a second request gets 409; the lock is released in a finally block, even after an error.
- Engine-level lock: the engine itself also refuses a second build while one is running.
- Bounded parallelism: at most 8 child processes at once.
- Crash safety: SQLite WAL with one commit per finished task; a fingerprint is saved only after success, so a crash never causes a wrong skip.
- Least data stored: the database keeps only paths, times, sizes and SHA-256 hashes, never file contents; task output sent to the page is cut to the last 4,000 characters.
- Audit trail: every task's state change (running, ran, skipped, failed, with time) is sent as an event and kept in the build status; the end-of-build summary records counts and times.

---

## Source map (for checking – not for pasting)

| Item | Where verified |
|---|---|
| Layered tiers, protocols | `S2_architecture.png`; `server.py` routes + WebSocket; `engine.py` subprocess + sqlite3 |
| Engine inside the server | RCA 7.1 "Start-up: inside the web server" (step 4) |
| Parser + parse cache, 20/20 | RCA 7.1 (step 6); RCA 7.2 |
| 0.99×, 0.23×, 20/20 | RCA 7.2 table |
| fp, files columns, upsert | `engine.py:209-210` (CREATE TABLE); `INSERT OR REPLACE` in `save()` |
| Task key = first output | `engine.py:88` (`tid = canon(outs[0])`) |
| Tables loaded into memory, memo | `engine.py` `stored = …`, `known = …`, `memo` in `_build` |
| Hybrid check | `engine.py` `token()`; RCA step 3 / 7.1 |
| Save only after exit 0, commit per task | `engine.py` `save()` called only when `rc == 0` |
| WAL + NORMAL, 424 → 72 ms, 34 of 88 | `engine.py:207-208`; RCA step 2 results table |
| Kahn / graphlib, cycle refused | `engine.py` TopologicalSorter, `dependency cycle` error |
| Weight formula | `engine.py:85-87`; RCA line 174 (Ninja `ComputeCriticalPath`) |
| FIFO vs critical path numbers | RCA step 5, part A |
| 8 vs 16 vs 18 jobs | RCA step 5, part B |
| 404 / 400 / path check / 409 / finally | `server.py` `project()`, `action()`, `take_lock()`, `busy.release()` in `finally` |
| Engine lock | `engine.py` `build()`: "a build is already running" |
| 4,000 characters | `engine.py` `out[-4000:]` |
| 127.0.0.1 | `demo_web\README.md` starts uvicorn without `--host` → uvicorn's default 127.0.0.1 |
