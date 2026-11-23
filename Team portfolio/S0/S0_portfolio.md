# Team 10 portfolio – S0 (initial version: YAML build file → engine, no CMake, no Ninja)

Sources (every item below is taken from one of these; the item-by-item map is at the end):
- **[G0]** the submitted Gate 0 synopsis (26 Sep) – `all_docs\word_files\Gate_0_Dependency_Aware_Parallel_Build_System_Filled1 (AutoRecovered).docx`
- **[V2]** the team's Gate 0 synopsis v2 (5 Nov) – `HOD_presentation\Team10_Gate_0_Project_Synopsis_v2.docx`

---

## 1) Problem Statement  (text block)

- Building software, or running any computational workload, means running many tasks, such as compiling files, linking them into a program and running tests.
- Many tasks depend on others: a task can start only after the tasks it needs have finished. For example, linking must wait until every file is compiled.
- If tasks run in the wrong order, or depend on each other in a loop, the build fails.
- Running tasks one after another leaves CPU cores idle, so the build is slow.
- Rebuilding everything after a small change repeats work that is still valid.
- The proposed dependency-aware parallel build system reads the tasks and their dependencies from a YAML build file and represents them as a directed acyclic graph (DAG). It runs independent ready tasks in parallel and skips tasks whose inputs have not changed by keeping persistent task state.

## 2) Project Objectives  (text block, one per line)

- Develop a system that represents task dependencies and manages their execution in the correct order.
- Enable independent tasks to execute in parallel while respecting their dependencies.
- Reduce unnecessary repeated work by identifying unchanged tasks between executions.
- Maintain task execution state so that build activity can be observed and evaluated.
- Evaluate the system using controlled workloads to study correctness and parallel execution performance.

## 3) Foundation Course Integration  (table, 4 rows)

| # | Foundation Course | Broad Concepts / Areas Applied | Role |
|---|---|---|---|
| 1 | Operating Systems | Each task runs as a separate child process. The engine starts the processes, waits for them to finish, reads their exit codes and limits how many run at the same time. | Dominant |
| 2 | DAA / DMS | Tasks and their dependencies are modelled as a directed acyclic graph (DAG). The graph is checked for cycles and traversed in dependency order, so a task runs only after every task it depends on has finished. | Dominant |
| 3 | DBMS | The fingerprint of every successful task is stored as a record in an SQLite table, keyed by the task. This state persists between builds, so unchanged tasks can be skipped. | Supporting |
| 4 | Computer Networks | Build progress is reported in a client–server way: the engine acts as the server and sends each task's status to a client that displays it. A live web dashboard is kept as a stretch goal. | Supporting |

## 4) Conceptual Workflow  (image)

- Image file: `Team portfolio\S0\S0_conceptual_workflow.png` (upload to Drive and paste the link, or upload directly).
- Flow shown: YAML build file → (1) read and check → (2) build task graph, stop on a loop → (3) find ready tasks → (4) skip or run (SHA-256 fingerprint vs SQLite) → (5) run in parallel within the worker limit (external tools such as a compiler) → (6) report. A finished task releases the tasks waiting for it (back to 3).

## 5) Project Scope

### i) In Scope  (table, 5 rows)

| # | In-Scope Item |
|---|---|
| 1 | Task and dependency specification in a YAML build file (tasks, commands, inputs, outputs, dependencies) |
| 2 | Dependency-aware execution with safe ordering of tasks, including circular-dependency detection |
| 3 | Parallel execution of independent ready tasks within a configurable worker limit |
| 4 | Persistent change detection and task-state tracking using SHA-256 fingerprints stored in SQLite |
| 5 | Progress display, failed-task reporting, task times, speedup and efficiency |

### ii) Out of Scope  (table, 3 rows, with justification)

| # | Out-of-Scope Item | Justification |
|---|---|---|
| 1 | OS kernel modification or compiler implementation | The project is limited to a user-space build/task engine |
| 2 | Distributed multi-machine or cloud execution | The initial project focuses on controlled local multi-core execution |
| 3 | Full enterprise build-system replacement or hardware changes | These are beyond the academic mini-project scope and timeline |

## 6) Feasibility and Constraints  (text)

- **Technical feasibility:** The project is technically feasible because graph algorithms, process handling, hashing and SQLite are well-known techniques, and Python's standard libraries with a YAML library support them, while the core scheduling logic is designed by the team.
- **Operational feasibility:** The tool is simple to operate: the user writes the tasks in one YAML build file, runs a single command, and sees progress and any failed task's error message in the terminal.
- **Time feasibility:** The work fits the 15-week academic timeline because the core engine (graph and parallel execution) is completed first, followed by the cache and monitoring.
- **Resource feasibility:** Only one multi-core laptop with Python 3, the tools the tasks call (for example, a compiler) and local storage for build outputs and the SQLite file are required.
- **Constraints:** The project is limited by the 15-week timeline, by the YAML build file having to list every dependency by hand, and by performance results that depend on the laptop's hardware and workload.
- **Overall feasibility:** The project is feasible within the mini-project scope, provided the scope is kept under control.

---

## Source map and decisions (for checking – not for pasting)

| Item | Source |
|---|---|
| Problem statement bullets 1, 2 | [G0] "software build or computational tasks"; examples from [V2] background |
| Problem statement bullets 3–5 | [V2] background, with "C/C++" removed |
| Problem statement bullet 6 | [G0] background (DAG, ready tasks, parallel, persistent state) + "YAML build file" from [V2] |
| Objectives 1–5 | [G0] section 2, word for word |
| Courses 1–3 | Courses, concept areas and roles from [G0] section 3; written as full sentences with the details from [V2] section 3 (processes and exit codes, limit on running tasks; cycle detection and topological order; SQLite tables, keys, records). |
| Course 4 | Computer Networks from [V2] section 3 ("client-server reporting of build progress (live web dashboard as a stretch goal)", Supporting), on the team's instruction (replaces [G0]'s Parallel Computing). |
| In scope 1–4 | [G0] section 5.1 rows 1–4, with the details [V2] gives (YAML file, cycle detection, worker limit, SHA-256 + SQLite) |
| In scope 5 | [V2] section 5.1 rows 2 and 9 |
| Out of scope 1–3 | [G0] section 5.2, word for word |
| Technical feasibility | [G0] "Feasibility within 3-credit scope" + "Use of existing libraries" (word for word); [V2] "well-known techniques" and "a YAML library" |
| Operational feasibility | [V2] in-scope rows 1, 2, 9 (command-line tool, YAML file, progress, failed-task report) |
| Time feasibility | [G0] "15-week academic timeline"; [V2] "core engine first, then the cache and monitoring" |
| Resource feasibility | [G0] "multi-core PC/laptop, Python environment, local persistent storage"; [V2] "Python 3", "SQLite file" |
| Constraints | [G0] "major constraints"; [V2] "the build file must list every dependency" |
| Overall feasibility | [G0] "Feasible with scope modification"; [V2] "Feasible with scope control" |

Decisions made (confirm):
1. Out of scope uses [G0]'s 3 rows, not [V2]'s. [V2] rows were C/C++-specific ("languages other than C and C++", "compiling code ourselves").
2. Course 4 is Computer Networks (team's decision, 22 Nov), as in [V2]; the submitted [G0] had Parallel Computing there.
3. The libraries line is [G0]'s sentence, word for word, plus "(including a YAML library)" from [V2]. Specific module names (subprocess, asyncio, hashlib, sqlite3) are not listed, as in [G0].
4. The YAML in the diagram is an example; no team document fixed the field names. It uses the fields [V2] lists (tasks, command, inputs, outputs, dependencies).
