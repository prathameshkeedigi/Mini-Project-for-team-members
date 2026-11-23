# Root cause analysis: why our build engine was slower than Ninja, and what fixed it

Team 10 · Dependency Aware Parallel Build System · 18 November 2026

## 1. Summary

At the last review we were asked to perform a root cause analysis. We measured our engine against Ninja, found
where the extra time went, tested the alternatives one level at a time, and confirmed the chosen combination on all
20 test projects.

| 20 projects, 8 jobs, median of 5 | Ninja | First prototype | Final engine |
|---|---|---|---|
| Clean build (total) | 14,059 ms | 19,004 ms (1.35×) | **13,868 ms (0.99×)** |
| No-op build (total) | 1,111 ms | 3,801 ms (3.42×) | **261 ms (0.23×)** |
| Correct (same program output, nothing rebuilt twice) | 20/20 | 20/20 | **20/20** |

Our engine is in the same cell of the build-systems classification as Ninja (topological scheduler + verifying
traces), with one difference: our trace stores **content hashes (SHA-256)**, Ninja's stores timestamps. Because of
that, our engine also skips work that Ninja repeats:

| zstd 1.5.7 (88 tasks), single runs | Ninja | Final engine |
|---|---|---|
| Clean build | 28.49 s | 28.46 s |
| File saved again, same content (touch) | 4.17 s, 5 tasks rerun | **0.08 s, 0 rerun** |
| Comment added to a .c file | 4.16 s, 5 tasks rerun | **3.65 s, 2 rerun** |

## 2. Method

- **Levels**, from the outside in:

  | Level | What |
  |---|---|
  | 0 | fixed costs: process start, imports |
  | 1 | parser |
  | 2 | DAG and scheduler |
  | 3 | rebuilder and its store (cache) |
  | 4 | correctness |

- **Rule: correctness first.** A variant that skips a task it should rerun is rejected, however fast. Every timed
  run was checked: same program output as Ninja's build, and outputs compared file by file where possible.
- **One part changed at a time**, the others fixed; then the winners were combined and confirmed (section 6).
- **Machine:** this laptop, 16 logical CPUs, Windows 11, GCC 13.2 (MSYS2), CMake 4.4.4, Ninja 1.13.2,
  Python 3.13. Both tools 8 jobs unless stated. Medians of 3–5 runs.
- **Inputs** (step 1, all validated):

  | Input | Size |
  |---|---|
  | the 20 proof projects | |
  | zlib | 41 tasks |
  | zstd 1.5.7 | 88 tasks; SHA-256 of the download matches the official one |
  | 3 generated C projects | 125 / 1,025 / 10,025 tasks |

  Validation: our commands equal `ninja -t commands`; same program output; a second build does nothing.

## 3. Starting point (first measurement)

20 projects, clean build: Ninja 14.9 s vs ours 20.0 s (1.34×); no-op: 1.15 s vs 4.14 s (3.6×).
Breakdown on zlib (ms):

| Phase | Ninja | First prototype |
|---|---|---|
| Python start-up + imports | – | 87 + 102 |
| Parse build.ninja | 1.6 | 29.5 |
| Save results to SQLite | – | 424 |
| Running the compiler (sum) | ~2,008 | ~2,112 |
| **Clean build total** | **2,059** | **2,746** |
| **No-op total** | **62** | **264** |

The compile time itself was almost the same, so the gap was in our own overhead.

## 4. Findings per level

### Step 2 (level 3, store): how results are saved to SQLite

| Mode | zlib: save / total (ms) | zstd: save / total (ms) | Crash test: zstd killed after 9 s |
|---|---|---|---|
| commit after every task (prototype) | 424 / 2,548 | 1,662 / 26,540 | 25 kept, 63 redone |
| commit every 10 tasks | 109 / 2,428 | 393 / 26,583 | 30 kept, 58 redone |
| commit once at the end | 75 / 2,393 | 290 / 26,329 | 0 kept, 88 redone |
| **WAL + synchronous=NORMAL** | **72 / 2,426** | **289 / 26,595** | **34 kept, 54 redone** |

- WAL saves about 6× faster and keeps the most finished work after a crash.
- After every crash, the rebuilt outputs were byte-identical to a reference build (all modes).
- **Chosen: WAL.**

### Step 3 (level 3, rebuilder): how a change is detected

Three verifying traces were compared:
- **sha**: hash every input each build;
- **mtime**: modification time + size, like Ninja;
- **hybrid**: check the time first, hash only if the time or size changed.

No-op build (nothing changed), median of 5:

| Project | sha | mtime | hybrid | Ninja |
|---|---|---|---|---|
| zlib | 257 ms | 234 | 234 | 30 |
| zstd | 398 | 322 | 332 | 37 |
| 10,025 tasks | 10,192 | 7,404 | 7,539 | 222 |

Seven everyday changes, all four builds checked for correct output (zstd, ms and tasks rerun):

| Change | Ninja | sha | mtime | hybrid |
|---|---|---|---|---|
| touch (same content) | 1,075 (5) | 411 (0) | 1,371 (5) | **328 (0)** |
| comment in a .c file | 3,818 (5) | 3,635 (2) | 4,107 (5) | 3,685 (2) |
| comment in a header | 21,634 (61) | 22,593 (58) | 22,695 (61) | 21,665 (58) |
| branch switch (same bytes) | 13,793 (13) | 394 (0) | 14,087 (13) | **317 (0)** |

- Replacing hashing by timestamps saved only 10–30% of the no-op time. **The hash was not the main cause.**
- hybrid keeps the content trace (skips touched or switched-back files) at about mtime's cost.
- After a restart (files not in memory), the first sha no-op on 10,025 tasks took 197 s; hybrid took 7.3 s.
- **Chosen: hybrid.**
- Correctness check on zstd: a first "not identical" result came from CMake naming object files after the build
  folder's path. Compared by content, all 89 outputs were byte-identical in all four folders.

### Step 4 (level 0, fixed costs): starting the engine

| | zlib no-op |
|---|---|
| Python start-up alone | 85 ms (155 ms with our imports) |
| Engine as a new process each build (hybrid) | 234 ms |
| **Engine inside an already-running process** (hybrid) | **51 ms** |
| Ninja | 30 ms |

- On small projects, starting Python cost more than all our real work.
- The engine now runs inside the web server process.

### Step 5 (level 2, scheduler): task order and number of jobs

Clean build, median of 3–5:

| Project | ours FIFO | ours critical path | Ninja |
|---|---|---|---|
| zlib | 2.59 s | 2.38 s | 1.86 s |
| zstd | 28.2 s | 27.8 s | 27.7 s |
| 1,025 tasks | 33.6 s | 33.1 s | 29.6 s |

- Critical-path order (Ninja's rule: longest chain first) was faster than FIFO on all three projects.
- Jobs sweep on zlib (ours / Ninja):

  | Jobs | 1 | 2 | 4 | 8 | 16 | 18 |
  |---|---|---|---|---|---|---|
  | ours / Ninja (s) | 10.1 / 9.6 | 5.7 / 5.0 | 3.3 / 2.9 | 2.5 / 2.0 | 2.4 / 2.0 | 2.9 / 2.1 |

- Starting processes is not our problem: 200 do-nothing tasks at 8 jobs cost 5.6 ms each for ours vs 8.8 ms for
  Ninja.
- **Chosen: critical path, 8 jobs.**

### Step 6 (level 1, parser)

| build.ninja | ours | Ninja |
|---|---|---|
| zlib (77 KB) | 34 ms | 1.5 ms |
| 1,025 tasks (0.9 MB) | 395 ms | 10 ms |
| 10,025 tasks (8.6 MB) | 3,883 ms | 86 ms |

- Our parser costs about 0.4 ms per build statement, 23–45× slower than Ninja's.
- A profile shows most of the time in two functions: `eval_string`, and `peek`, which reads one character at a
  time and was called 8.1 million times.
- Keeping the parsed result (cache) and reusing it while build.ninja is unchanged: 107 ms instead of 3,883 ms,
  with identical commands.
- **Chosen: parse cache** (key: SHA-256 of build.ninja and every included file).

## 5. Root causes, ranked

| # | Cause | Where it hurt | Fix |
|---|---|---|---|
| 1 | Python start-up and imports (~155 ms per build) | every build; most of a small no-op | run inside the server |
| 2 | Saving after every task with the default journal | clean builds (424 ms on zlib) | WAL |
| 3 | Parser speed (~0.4 ms per statement) | large projects (3.9 s of 7.4 s at 10,025 tasks) | parse cache |
| 4 | FIFO order | clean builds (2.59 → 2.38 s on zlib) | critical path |
| 5 | Hashing every file every build | no-op on large projects, first build after a restart | hybrid trace |

## 6. Final confirmation (all winners together)

The final engine (`demo_web/backend/engine.py`) was run inside one running process, as the web server runs it, on
the 20 projects. Table per project: `FINAL_CONFIRMATION.md`.

- **Clean build: 0.99× Ninja** (was 1.35×).
- **No-op build: 0.23× Ninja** (was 3.42×).
- **20/20 correct.** Project 11 has `add_custom_target(... ALL ...)`, which CMake reruns on every build; Ninja and our
  engine both rerun exactly that one task.
- Unit and acceptance tests of the final engine:
  - 37 engine and server tests, plus 17 web page tests;
  - zlib and zstd built by our engine give the same program results as Ninja's build.

## 7. Limits (stated honestly)

- **No start-up cost counted.** The final engine runs inside an already-running process, so it pays no Python
  start-up; Ninja starts a new process each build. This is our design, but it is part of the no-op advantage.
- **Three projects are still slower than Ninja on a clean build:** zlib +10% (2,230 vs 2,027 ms),
  project 10 +18% (605 vs 512 ms), project 11 +9% (663 vs 606 ms).
- **The parser itself is still 23–45× slower than Ninja's.** The cache hides this only while build.ninja is
  unchanged.
- **hybrid trusts time + size.** A content change that keeps the same modification time and size would be missed.
  Ninja's timestamp trace has the same limit.
- **One machine, one compiler, Windows only.**
- **Standby during step 5.** On 18 Nov the laptop went into standby twice during step 5. The affected runs were
  identified from the Windows event log and re-run.
- **Mixed run counts.** Some numbers are single runs; those tables say so.

## 8. Files (to reproduce)

| What | Where |
|---|---|
| Experiment scripts (steps 2–6) | `timing_study/experiments/exp2_commit.py` … `exp6_parser.py`, `exp5_rerun.py` |
| Raw results (JSON) and logs | `timing_study/results/experiments/`, `timing_study/results/experiments_exp*_log.txt` |
| First measurement | `timing_study/bench.py` → `results/SUMMARY.md` |
| Final confirmation | `timing_study/final_confirm.py` → `results/FINAL_CONFIRMATION.md` |
| Final engine, tests, demo website | `demo_web/` (see `demo_web/README.md`) |
| Ninja source studied | `ninja_study/source_v1.13.2/` |
