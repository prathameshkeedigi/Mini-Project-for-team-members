# Team 10: Dependency Aware Parallel Build System (study repository)

This repository gives the team the complete context of the mini project: the code, the evidence, the documents
and the full timeline. Use it to learn the project before the final evaluation.

KLE Technological University, Mini Project. Guide: Dheeraj Kumar.

| Member | Engine |
|---|---|
| Sunayana Kamath | E1 Dependency Graph |
| Bachu Venkata Siva Jaideep | E2 Parallel Scheduling and Execution |
| Prathamesh Eedigi | E3 Incremental Cache |
| Nilaksha Nath | E4 Monitoring and Performance |

---

## 1. The project in 6 lines

1. CMake reads a C project and writes `build.ninja`: the list of build steps (compile, link) and their files.
2. **E1:** our parser reads `build.ninja` and builds a dependency graph (DAG). It refuses cycles and bad files before anything runs.
3. **E2:** ready tasks run in parallel: 8 workers, and each task is a separate `gcc` child process. The longest chain goes first (critical path).
4. **E3:** each task gets a SHA-256 fingerprint stored in SQLite, and a task whose fingerprint is unchanged is skipped.
5. **E4:** a web page (FastAPI + React) shows the live graph and the build times, and compares them with Ninja.
6. **Result:** the clean build takes 0.99× Ninja's time, and the no-op build 0.23×. All 20 test projects give the same output as Ninja.

---

## 2. Which version to study

**Study S2 (the latest). It is the only version that is current.**

| Version | What it is | Where it is | Study it? |
|---|---|---|---|
| **S0** | YAML task file → engine. No CMake, no Ninja. | Documents only, with no code: `Team portfolio/S0/`, `HOD_presentation/Team10_Gate_0_Project_Synopsis_v2.docx` | Only to know the history |
| **S1** | CMake → build.ninja → engine with DAG + SHA-256 (the simple version). It measured 1.35× slower than Ninja, which is why S2 exists. | Text: `Team portfolio/S1/`. Code: the original `simple_build` was deleted. The same design survives as `timing_study/proto_engine.py` (the "prototype" in `ROOT-CAUSE-ANALYSIS.md` section 3.1). | Yes, read `proto_engine.py` once, to see what changed |
| **S2 (latest)** | Same pipeline as S1, with the internals rebuilt after the root cause analysis (RCA). It matches Ninja's speed. | Code: `demo_web/`. Explanation: `ROOT-CAUSE-ANALYSIS.md`. Text: `Team portfolio/S2/` | **Yes, this is the main study material** |

What changed from S1 to S2 (`ROOT-CAUSE-ANALYSIS.md` section 7.1):

| Part | S1 (prototype) | S2 (latest) |
|---|---|---|
| Rebuilder | SHA-256 of every input on every build | **Hybrid:** reuse the saved SHA-256 if a file's modification time and size are unchanged |
| Database save | a commit after every task, default settings | **WAL** mode + `synchronous=NORMAL` |
| Task order | FIFO | **Critical path** (max-heap) |
| Start-up | a new Python process for every build | the engine runs **inside the web server** |
| Parser | parses every time | same parser plus a **parse cache** |
| Jobs | 8 | 8 (measured as the best setting) |

**Outdated: don't study these from old files or chats**
- YAML (S0 only).
- `simple_build`: deleted.
- asyncio: replaced by threads + subprocess.
- Tailwind and React 19: Session 10 planned them, but the real page uses React 18.3.1 + plain CSS (see `demo_web/web/package.json`).
- The old Sprint 1 handbook used a different engine numbering. The correct one is the table at the top of this README.

---

## 3. Study order (for humans and for AI assistants: Antigravity, ChatGPT, Claude, Gemini…)

Follow this order. Each step says what you should be able to explain afterwards.

| # | Read | Goal: you can explain… |
|---|---|---|
| 1 | This README | the project, the versions, and where everything is |
| 2 | `Team portfolio/S0/S0_portfolio.md` → `S1/S1_portfolio.md` → `S2/S2_portfolio.md` (and their images) | the problem, the requirements, the architecture, the data, the algorithm and the security design |
| 3 | `ROOT-CAUSE-ANALYSIS.md` sections 1, 2, 3, 7, 10 | how we went from 1.35× to 0.99× Ninja, and the likely review questions |
| 4 | `ROOT-CAUSE-ANALYSIS.md` sections 4, 5, 6, 8, 9 | what we studied, how we measured, the 6 experiments, and the honest limits |
| 5 | `Build_ninja_proof/README.md` | why we trust our parser: identical to Ninja on 20 projects, plus a negative control |
| 6 | `demo_web/docs/REQUIREMENTS_AND_DESIGN.md`, then `demo_web/README.md` | what the website does, and how to run it |
| 7 | Code, in this order (section 5 below) | every line you might be asked about |
| 8 | `Claude_sessions.md` (the timeline, section 4 below) | why each decision was made, and the mistakes we must not repeat |
| 9 | Optional: `gate1_prep/gate_1_research_paper_build-systems.pdf` ("Build Systems à la Carte", sections on schedulers and rebuilders), `ninja_study/source_v1.13.2/` | the theory: scheduler + rebuilder, and Ninja's own design |

**Your own engine first:** after step 3, read your engine's part of the code in depth (section 5).

### Prompt to give your AI assistant (copy and paste)

```
You are helping me learn my team's mini project before the final evaluation. This repository is the full context.
Rules:
1. Read README.md first, then follow its "Study order" table exactly. Do not skip steps.
2. The latest version is S2: the code is in demo_web/ and the explanation in ROOT-CAUSE-ANALYSIS.md.
   S0 and S1 are history only. The README lists what is outdated; never teach me outdated items as current.
3. Every claim you make must point to a file and a line (or an RCA section). If you cannot find it, say "not found".
   Do not guess.
4. Teach one small idea at a time, with a real example from this repository (e.g. zlib or zstd). Then ask me
   to explain it back.
5. Link every idea to a core subject: OS (processes, threads, blocking wait), DBMS (tables, commit, WAL,
   crash safety), CN (HTTP, WebSocket), DAA (DAG, Kahn's algorithm, heap, critical path).
6. My engine is: <E1 / E2 / E3 / E4>. After the overview, go deep into my engine's code.
Start with step 1 and tell me when each step is done.
```

---

## 4. Timeline (full details in `Claude_sessions.md`, one section per session)

| Date (2026) | What happened | Session |
|---|---|---|
| before 23 Oct | Gate 0: the S0 idea (YAML → engine). Gate 1 requirements written. | – |
| 23 Oct | Project files read; baseline decisions (Windows, speedup KPI, failure policy). | 1 |
| 24 Oct | Gate 1 review and Sprint 1 review. Sprint 1 handbook, diagrams and deck made. | 2 |
| 26 Oct | Guide: diagrams too congested → one diagram per slide. | 3 |
| 27–29 Oct | Database design explained; Gate 1 presented to the HOD. | 4 |
| 29 Oct | Decision: restart the study from scratch, the SDLC way. | 5 |
| 3 Nov | We looked at a real build.ninja for the first time. Decided to read build.ninja directly instead of YAML. Header files (`.d`) studied. | 6 |
| 3 Nov | `Build_ninja_proof`: our parser matches Ninja on 20 of 20 projects. | 7 |
| 5–6 Nov | Gate docs rewritten; the S1 engine `simple_build` written with TDD (later deleted). | 8 |
| 7 Nov | **Review went badly:** "you only feed the compiler", stuck at the problem statement. | 9 |
| 8 Nov | Stack re-decided: graphlib, ThreadPoolExecutor + subprocess, SHA-256, FastAPI + React. Parallelism and the GIL tested. | 10 |
| 9–10 Nov | 14 review printouts (`printouts/Team10_Review_Printouts.pdf`); Ninja checked against its source. Our cell = Ninja's cell, but we store hashes and Ninja stores timestamps. | 11 |
| 17–18 Nov | Feedback was "do a root cause analysis". We ran a 6-step timing study (`timing_study/`) and built the S2 engine + website (`demo_web/`): 0.99× / 0.23× Ninja. Made the RCA guide and the deck. | 12 |
| 19–21 Nov | Sprint 1 solution design doc. **Review feedback:** shift to the JS ecosystem; add login + projects; strengthen OS fundamentals ("how do you find free workers?"). | 13 |
| 21–22 Nov | College portfolio content for S0, S1, S2 (`Team portfolio/`). | 14 |

Sessions 6, 7, 10, 11 and 12 contain most of the technical reasoning. Earlier sessions are mostly history.

---

## 5. Code reading order (S2)

| Order | File | Lines | Engine |
|---|---|---|---|
| 1 | `Build_ninja_proof/tools/ninja_parse.py`: skim only (proven parser; reads build.ninja into tasks) | 410 | E1 |
| 2 | `demo_web/backend/engine.py`: the core. DAG + cycle check (graphlib = Kahn), critical-path weights, the 8-worker loop, the hybrid SHA-256 check, the SQLite tables `fp` and `files` (WAL) | 334 | E1, E2, E3 |
| 3 | `demo_web/backend/server.py`: FastAPI routes, the job lock (409), validation (404/400), WebSocket live events, the Ninja comparison | 182 | E4 |
| 4 | `demo_web/backend/projects.py`: sets up zlib + zstd (copies the sources, runs CMake into an `ours` folder and a `ninja` folder) | 74 | – |
| 5 | `demo_web/web/src/`: `state.js` (event → task state), `layout.js` (graph layout by level), `App.jsx` (page), `api.js` | ~290 | E4 |
| 6 | `demo_web/tests/`: `test_engine.py`, `test_server.py`, `test_real_projects.py` (37 engine + server tests; 17 web tests in `web/src/*.test.js`) | – | all |
| 7 | `timing_study/proto_engine.py`: the S1-style prototype, for comparison only | 292 | – |

**Key questions you must answer from the code** (answers in `ROOT-CAUSE-ANALYSIS.md` section 10 and `Claude_sessions.md` Session 13, point 8):
- How do we find the number of free workers? The engine keeps a count; it doesn't ask the OS: `while ready and len(running) < jobs` in `engine.py`. Free workers = 8 − running tasks.
- Where is Kahn's algorithm? In `graphlib.TopologicalSorter` (`prepare`, `get_ready`, `done`) in `engine.py`.
- Why 8 jobs? It was the best setting on zlib. 16 was about the same, and 18 (Ninja's default on our laptop) was slower (RCA step 5).
- Why does "touch a file" run 0 tasks for us but rerun tasks in Ninja? The content didn't change, so the SHA-256 is the same. Ninja compares only modification times.

---

## 6. Folder map

| Folder / file | What it is |
|---|---|
| `README.md` | this file |
| `Claude_sessions.md` | the complete timeline: every session, decision, mistake and open item |
| `ROOT-CAUSE-ANALYSIS.md` | **main guide to S2**: from 1.35× to 0.99× Ninja, in simple words |
| `demo_web/` | **S2 code**: engine, FastAPI server, React page, tests |
| `Build_ninja_proof/` | parser proof: 20 C projects (including zlib), 4 checks each, plus the evidence |
| `timing_study/` | RCA experiments: prototype engine, benchmark scripts, results (`results/RCA_REPORT.md`, `results/FINAL_CONFIRMATION.md`), zstd source |
| `Team portfolio/` | S0, S1, S2 content for the college website, with diagrams. Each `.md` ends with a source map |
| `all_docs/` | submitted documents and review decks (Gate 0, Gate 1, Sprint 1, RCA deck) |
| `HOD_presentation/` | Gate 0 synopsis v2 and the Gate 1 requirements document |
| `Sprint_1/diagrams/` | Sprint 1 solution design diagrams (PNG + HTML source) |
| `printouts/Team10_Review_Printouts.pdf` | the 14 review sheets (10 Nov) |
| `gate1_prep/` | the research paper "Build Systems à la Carte" (Mokhov, Mitchell, Peyton Jones, JFP 2020) |
| `ninja_study/source_v1.13.2/` | the 30 Ninja source files we studied (Apache 2.0, licence header in each file) |

Not in this repo, on purpose:
- `node_modules`, `dist`, `workspace`, `Build_ninja_proof/builds`, `__pycache__`: generated files, recreated by the setup commands below.
- The zstd `.tar.gz` download: the extracted source is in `timing_study/inputs/real/src/`.
- College templates, and the other teams' reference documents.

---

## 7. How to run (Windows, cmd)

**Install once:** Python 3.13, Git, GCC from MSYS2 (`gcc --version` must work), Node.js 22, then:
```
pip install cmake ninja fastapi uvicorn httpx pytest
```
If `cmake` or `ninja` is "not recognized", add `%APPDATA%\Python\Python313\Scripts` to your user PATH and open a new cmd window.

**Website (S2 demo):**
```
cd demo_web
python -m backend.projects setup
cd web
npm install
npm run build
cd ..
python -m uvicorn backend.server:app --port 8000
```
Then open http://127.0.0.1:8000. Demo story on zstd: Clean → Build (all run) → Build again (all skipped) → Touch a file
(ours: 0 run; Run Ninja: reruns) → Add a comment (only its chain reruns) → Restore. Keep the laptop on the charger.

**Tests:**
```
cd demo_web
python -m pytest tests -q
cd web
npm test
```
**Parser proof** (about 3 minutes): `cd Build_ninja_proof` → `python tools\run_proof.py`.
**RCA experiments:** see `ROOT-CAUSE-ANALYSIS.md` section 11.2. They take hours; read the saved results instead.

---

## 8. Open items for the team (as of 22 Nov 2026)

- **Review feedback** (Session 13, point 8):
  - build JS projects (npm packages with build, test and lint tasks) instead of C;
  - add login + projects + graph per project, working like GitHub (owner + collaborators);
  - cover all the test cases.
  - Not decided yet: the stack. FastAPI + React was recommended (Session 13, point 10), and Turborepo still needs to be compared.
- **Everyone:** OS fundamentals for the viva: processes vs threads, cores vs logical processors, blocking wait, why 8 jobs.
- Each member: be able to explain your own engine's code line by line (section 5).
