# Root Cause Analysis: the complete guide

Team 10 · Dependency Aware Parallel Build System · 18 November 2026

This file explains **everything** we did for the root cause analysis (RCA):
- where we started;
- what was wrong with it;
- what we read;
- how we tested and how we measured time;
- what we found;
- what we finally chose, and why.

You only need to know two things before reading: our engine builds a **DAG** of tasks, and it uses **SHA-256**
to see if a file changed. Everything else is explained here.

Short on time? Read parts 1, 2, 7 and 10.

---

## Contents

1. [The whole story in one page](#1-the-whole-story-in-one-page)
2. [Words you need (simple meanings)](#2-words-you-need)
3. [Where we started, and what was wrong](#3-where-we-started-and-what-was-wrong)
4. [What we studied (literature)](#4-what-we-studied)
5. [How we tested (the method)](#5-how-we-tested-the-method)
6. [The 6 experiments, one by one](#6-the-6-experiments-one-by-one)
7. [The final combination and the final test](#7-the-final-combination-and-the-final-test)
8. [Problems we hit (and how we handled them)](#8-problems-we-hit)
9. [Limits (what we must say honestly)](#9-limits)
10. [Questions the reviewers may ask, with answers](#10-questions-the-reviewers-may-ask)
11. [Where everything is, and how to run it again](#11-where-everything-is-and-how-to-run-it-again)

---

## 1. The whole story in one page

**The feedback we got:** "Perform a root cause analysis." In other words: your engine is slower than Ninja,
so find out **why**, fix it, and prove it.

**What we did, in 5 lines:**
1. We timed Ninja and our engine on 20 test projects. Ours was **35% slower on a full build** and
   **3.6× slower when nothing had changed**.
2. We broke our engine into parts (parser, DAG/scheduler, change-detection, database, start-up) and asked:
   *which part costs the extra time?*
3. For each part we tried 2–4 options, **one part at a time**, on the same projects, and timed each one.
4. Rule number one: **an option that builds wrongly is thrown out, however fast it is.**
5. We combined the winners and tested again on all 20 projects.

**Result:**

| 20 projects, total time | Ninja | Our old engine | **Our final engine** |
|---|---|---|---|
| Full build (from nothing) | 14.1 s | 19.0 s (35% slower) | **13.9 s (same as Ninja)** |
| Build when nothing changed | 1.11 s | 3.80 s (3.4× slower) | **0.26 s (about 4× faster)** |
| Builds correctly | 20/20 | 20/20 | **20/20** |

**Our real advantage over Ninja.** Ninja decides "did this file change?" by looking at its **time stamp**.
We look at its **content** (SHA-256). So if you save a file without changing it, or switch git branches and
back, Ninja rebuilds and we don't:

| zstd (a real compression library, 88 tasks) | Ninja | Ours |
|---|---|---|
| File saved again, same content | 4.17 s, 5 tasks rebuilt | **0.08 s, 0 rebuilt** |
| Comment added to one .c file | 4.16 s, 5 rebuilt | **3.65 s, 2 rebuilt** |

**The 5 root causes we found** (biggest first):

| # | Cause | Fix |
|---|---|---|
| 1 | Starting Python costs ~155 ms on **every** build | Run the engine inside the web server (start Python once) |
| 2 | Saving to the database after every task was slow | SQLite **WAL** mode |
| 3 | Our parser is slow (reads one character at a time) | **Parse cache**: don't re-read build.ninja if it didn't change |
| 4 | Tasks started in arrival order (FIFO) | **Critical path** order: longest chain first |
| 5 | Hashing every file on every build | **Hybrid**: check the time stamp first, hash only if it changed |

---

## 2. Words you need

| Word | Simple meaning |
|---|---|
| **build.ninja** | The "to-do list" file CMake writes. Each `build` line = one task: inputs, outputs, command. Ninja reads it; our engine reads the same file. |
| **Task** | One command, e.g. "compile `adler32.c` into `adler32.c.obj`". |
| **DAG** | The task graph: arrows from a task to the tasks that need its output. No loops allowed. |
| **Scheduler** | The part that decides **which task runs next** and keeps the CPU cores busy. |
| **Rebuilder** | The part that decides **"does this task need to run again, or can we skip it?"** |
| **Verifying trace** | The rebuilder idea that Ninja and we both use: after a task runs, write down a "fingerprint" of what went in. Next time, compute the fingerprint again; same fingerprint means skip. (Term from the research paper in 4.3.) |
| **Fingerprint** | Ours: one SHA-256 of the task's command + every input file + every header it included. |
| **Clean build** | Build from nothing (all outputs deleted). Measures mostly the scheduler + compiler. |
| **No-op build** | Build again when nothing changed. Every task should be skipped. Measures pure overhead (parser, checks, start-up). |
| **Jobs (-j 8)** | How many tasks may run at the same time. We used 8 for both tools. |
| **FIFO** | "First in, first out": run ready tasks in the order they became ready, like a queue at a shop. |
| **Critical path** | The **longest chain** of tasks that depend on each other. The build can't finish faster than this chain. "Critical path first" = start the tasks on the longest chain first. Example in part 6, step 5. |
| **mtime** | A file's "last modified" time stamp. |
| **Hybrid rebuilder** | Check mtime + size first (cheap). Only if they changed, read the file and SHA-256 it (expensive). |
| **SQLite** | The small database file where we keep fingerprints between builds. |
| **Commit** | Telling SQLite "save this permanently now". Each commit costs disk time. |
| **WAL** | "Write-Ahead Log", an SQLite mode: changes are appended to a side file instead of rewriting the database each time. Faster and still safe. |
| **Parse cache** | Keep the already-read build.ninja in memory; re-read it only if the file changed. |
| **In-process** | The engine runs inside a program that is already running (our web server), so Python doesn't start again each build. |
| **Median** | The middle value of sorted runs. We ran each test 5 times and took the median, so one slow run doesn't spoil the result. |
| **Wall-clock time** | Real time, as a stopwatch measures it from start to end. |

---

## 3. Where we started, and what was wrong

### 3.1 Our engine before the RCA (the "prototype")

| Part | What it did |
|---|---|
| Parser | Our own Python parser for build.ninja (`Build_ninja_proof/tools/ninja_parse.py`). Proven correct earlier on 20 projects (Session 7). |
| DAG | Python's `graphlib.TopologicalSorter` (also checks for loops). |
| Scheduler | **FIFO** + a pool of 8 threads, each starting one compiler process. |
| Rebuilder | **SHA-256 of every input file on every build** (+ headers found in gcc's `.d` files). |
| Store | SQLite, **save (commit) after every single task**, default settings. |
| Start-up | A **new Python process for every build**. |

### 3.2 First measurement: how bad was it?

We timed both tools on our 20 test projects (`timing_study/bench.py`): 8 jobs, 5 runs each, median.

| | Ninja | Our prototype |
|---|---|---|
| Full build, 20 projects | 14.9 s | 20.0 s (**1.34×**) |
| Nothing changed, 20 projects | 1.15 s | 4.14 s (**3.6×**) |

Then we looked inside one project (zlib) to see **where** the time went (milliseconds):

| Phase | Ninja | Our prototype |
|---|---|---|
| Starting Python | – | 87 |
| Loading Python modules (imports) | – | 102 |
| Reading build.ninja (parse) | 1.6 | 29.5 |
| Saving to SQLite | – | 424 |
| Running the compiler (all tasks added up) | ~2,008 | ~2,112 |
| **Full build total** | **2,059** | **2,746** |
| **No-op total** | **62** | **264** |

**What this told us:** the compiler work was almost the same in both. So **the extra time was our own
overhead**: start-up, saving and parsing. That is what the RCA had to find and fix.

### 3.3 The flaws (what we suspected, before testing)

| Suspect | Why we suspected it |
|---|---|
| Python start-up | ~190 ms before our first useful line, on every build. |
| Saving after every task | 424 ms on zlib: a disk write + sync after each of 41 tasks. |
| Parser | 29.5 ms vs Ninja's 1.6 ms, about 18× slower, and it grows with project size. |
| SHA-256 of every file | Reads every file every time, even when nothing changed. |
| FIFO order | Ninja doesn't use FIFO. Maybe our order wastes CPU time. |

We did **not** assume any of these. Each one was tested (part 6).

---

## 4. What we studied

### 4.1 Ninja's source code (version 1.13.2)

We downloaded the official source from `github.com/ninja-build/ninja` (tag v1.13.2), the same version as our
installed Ninja. It is saved in `ninja_study/source_v1.13.2/` (30 files). The important ones:

| File | What we learned |
|---|---|
| `ninja.cc` | The main flow: read options → parse build.ninja → open the logs → rebuild build.ninja itself if outdated → build. Default jobs = CPU count + 2 (18 on our laptop). |
| `lexer.in.cc`, `lexer.h` | Ninja's tokenizer is generated by a tool called re2c, which makes it very fast. 15 token types. |
| `manifest_parser.cc` | How `rule`, `build`, `default`, `include`, `pool` lines are read. |
| `eval_env.cc` | How `$variables` are expanded. |
| `state.cc`, `graph.h`, `graph.cc` | The graph: **Node** (a file) and **Edge** (a task). `RecomputeOutputDirty` = Ninja's rebuilder: it compares **mtimes**, plus a hash of the command. |
| `build_log.cc` | `.ninja_log`: one line per output: start time, end time, mtime, path, **command hash (rapidhash)**. |
| `deps_log.cc` | `.ninja_deps`: the headers each file included (from gcc's `.d` files), in binary form. |
| `build.cc` | The scheduler: `Plan`, `ComputeCriticalPath`, and a **priority queue**. Ninja starts the task on the **longest remaining chain first**; each real task counts 1, phony targets count 0. |
| `subprocess-win32.cc` | On Windows, Ninja starts commands with `CreateProcessA` and collects output through pipes. |
| `util.cc`, `disk_interface.cc` | Path cleaning and file time stamps. |
| `clean.cc` | `ninja -t clean`: deletes outputs, but **keeps** outputs of "generator" rules (like build.ninja itself). We later needed exactly this rule. |

**Main facts we confirmed from the code:**
- **Ninja's rebuilder uses time stamps for files** and a hash only for the command.
- **Ninja's scheduler uses critical-path priority**, not FIFO.

### 4.2 The Ninja manual

`ninja-build.org/manual.html`. Main points:
- "Ninja is intended to be used with a separate program generating its input files" (CMake writes build.ninja).
- Ninja "aims to be an assembler" (fast and simple, no decisions).
- Order-only dependencies (`||`) are used for generated headers.

### 4.3 The research paper

**"Build Systems à la Carte: Theory and Practice"**, A. Mokhov, N. Mitchell, S. Peyton Jones, *Journal of
Functional Programming*, 2020. In our folder: `gate1_prep/gate_1_research_paper_build-systems.pdf`.
- It splits every build system into a **scheduler** and a **rebuilder**, and puts each one in a table cell.
- p. 26: "A verifying trace records only hashes or time stamps".
- p. 49: Ninja = Make's topological scheduler + verifying traces.
- **Our engine is in the same cell as Ninja.** The difference: our trace stores **content hashes**, Ninja's
  stores **time stamps**.

### 4.4 SQLite documentation (for the database step)

`sqlite.org/wal.html` and the `PRAGMA synchronous` page. In WAL mode:
- changes are appended to a separate `-wal` file;
- with `synchronous=NORMAL`, it is safe from corruption and survives the program crashing;
- after a sudden **power loss**, the last few saves may be lost. For us that only means a task runs again.

### 4.5 Our own earlier work we relied on

- `Build_ninja_proof/` (Session 7): our parser gives **exactly** the same commands as `ninja -t commands` on all
  20 projects (20/20). So the parser was correct; only its speed was in question.
- gcc's `-MD -MF file.d` option writes the list of headers a `.c` file included. Both Ninja and we read it.

---

## 5. How we tested (the method)

### 5.1 Five levels, checked from the outside in

| Level | Part | Question |
|---|---|---|
| 0 | Fixed costs | How much time before we do any real work (Python start, imports)? |
| 1 | Parser | How long does reading build.ninja take, and how does it grow? |
| 2 | DAG + scheduler | Are the CPU cores kept busy? Is the task order good? |
| 3 | Rebuilder + store | How fast is "skip or run?", and how fast is saving? |
| 4 | Correctness | Is the output still correct? (checked in **every** experiment) |

### 5.2 Rules we followed

1. **Correctness first.** Before timing anything, both tools build the project, and the programs they produce
   must print **exactly the same output**. A second build must run nothing. If an option fails this, it is out.
2. **Change one thing at a time.** E.g. when testing the database modes, everything else stayed the same.
3. **Same conditions for both tools:** same projects, same compiler, same 8 jobs, same laptop.
4. **Repeat and take the median:** 5 runs normally (3 for the slow ones).
5. **Take turns:** the tool that runs first changes every repetition, so neither one always gets a "warm"
   computer.
6. **Clean before every full build:** `ninja -t clean` deletes outputs, and our database file is deleted too.
7. **Laptop on the charger, sleep switched off.** We checked the Windows event log for sleep events.

### 5.3 How we recorded the time (exactly)

**A. Total time, from outside (a stopwatch around the whole program).** Used for Ninja and the old engine.
```python
s = time.perf_counter()                          # Python's most precise clock
r = subprocess.run(["ninja", "-j", "8"], cwd=build_folder, capture_output=True)
wall_ms = (time.perf_counter() - s) * 1000       # includes process start, everything
```
(`timing_study/bench.py`, function `run`.) Our old engine was timed the same way:
`subprocess.run([python, "proto_engine.py", build_folder, "-j", "8"])`.

**B. Time of each phase, from inside our engine.** The prototype notes the clock at the start and end of each
phase (parse, DAG, database, check, run, save) and prints them all as JSON at the end:
```python
a = time.perf_counter(); p.parse_file("build.ninja", ...); t["parse"] = ms(a, time.perf_counter())
```

**C. Ninja's own inside numbers.** `ninja -d stats` prints how long Ninja spent parsing, loading `.ninja_log`,
loading `.ninja_deps`, checking file times, and so on. We read those lines.

**D. The final engine.** It runs inside the web server, so we time the function call in the same process:
```python
s = time.perf_counter(); result = engine.build(build_folder, jobs=8); wall_ms = (time.perf_counter() - s) * 1000
```

**E. Every task's start and end time** (scheduler study). Our engine writes them to a JSON file
(`--durations`). Ninja writes them to `.ninja_log`. From these we compute:
- **work**: all task times added up;
- **critical path**: the longest chain of task times;
- **lower bound**: the fastest the build could possibly be, `max(critical path, work ÷ 8)`;
- **achieved parallelism**: `work ÷ real time`, i.e. how many cores were busy on average (8 = perfect).

### 5.4 What we tested on, and why

| Input | What it is | Why we used it |
|---|---|---|
| **20 proof projects** | Small CMake C projects, one feature each: static lib, shared lib, generated header, subdirectories, response files, spaces in paths, precompiled header, zlib… (`Build_ninja_proof/projects/`) | Cover the real build.ninja features. Already proven 20/20 for our parser. |
| **zlib** | Real compression library, 41 tasks | Real code, small and fast. |
| **zstd 1.5.7** | Facebook's compression library, 88 tasks (48 C files, 85 compiles), downloaded from GitHub; SHA-256 checked against the official one | A bigger real project, with a real program (`zstd.exe`) we can test by compressing and decompressing. |
| **3 synthetic projects** | Generated C projects with 100 / 1,000 / 10,000 source files (`timing_study/inputs/gen_synthetic.py`) | See below. |

**Why synthetic (generated) projects?**
- The 20 projects are **small** (4–41 tasks). Problems that grow with size (parser, hashing every file) barely
  show there.
- A generated project lets us choose the size exactly (100, 1,000, 10,000 files), with everything else the same.
  That shows **how each cost grows**.
- Each one copies real-project features:
  - 10 static libraries linked in a chain;
  - a shared header included by every file;
  - a **generated header** (a small program writes `gen_config.h` during the build, like SQLite does);
  - a final program printing a **checksum**, so we can prove both tools built the same thing.
- Command used: `python gen_synthetic.py 1000 <folder>`. CMake then writes a real build.ninja for it.
- Size: the 10,000-file project has a build.ninja of 8.6 MB and takes about 5 minutes to build.

**Step 1 check (all passed)**, `timing_study/inputs/validate_inputs.py`:

| Check | Meaning | Result |
|---|---|---|
| A | Our parser's commands = `ninja -t commands` | equal for all 4 inputs |
| B | Both tools build successfully | yes |
| C | Programs print the same output | yes (checksums 21300 / 886997 / 269442); zstd compress + decompress gives back the same file, and both builds make byte-identical compressed files |
| D | Second build does nothing | yes |

**Did anything fail in the 20 small projects?** No real failure. One special case, **project 11**:
- It has `add_custom_target(banner ALL ...)`, a task with **no output file**.
- CMake makes such a task run on **every** build, by design. **Ninja reruns it too.**
- Both tools rerun exactly that 1 task, so this is correct behaviour, not a bug.

---

## 6. The 6 experiments, one by one

Each experiment has its own script in `timing_study/experiments/`, a log in `timing_study/results/`, and a JSON
result file in `timing_study/results/experiments/`.

### Step 1: Prepare and validate the test inputs
See 5.4 above. All 4 inputs passed all 4 checks.

### Step 2: Saving to the database (level 3, store)

**Question:** saving after every task cost 424 ms on zlib. Which saving mode is fastest **and** still safe?

**Options tested:**

| Option | How it saves |
|---|---|
| task | Commit after every task (the old way) |
| batch | Commit every 10 tasks |
| end | Commit once, at the end of the build |
| **wal** | WAL mode + `synchronous=NORMAL`, commit after every task |

**How:**
- Part A: full build of zlib (5 runs) and zstd (3 runs) in each mode.
- Part B, the **crash test**: start a zstd build, **kill it after 9 seconds** (`taskkill /T /F`, like a power cut
  for the program). Then build again and count how much work was kept, and check the result equals a normal
  build.

**Results:**

| Mode | zlib: saving / total | zstd: saving / total | After the crash |
|---|---|---|---|
| task (old) | 424 / 2,548 ms | 1,662 / 26,540 ms | 25 tasks kept, 63 redone |
| batch | 109 / 2,428 | 393 / 26,583 | 30 kept, 58 redone |
| end | 75 / 2,393 | 290 / 26,329 | **0 kept, all 88 redone** |
| **wal** | **72 / 2,426** | **289 / 26,595** | **34 kept, 54 redone** |

In every mode, the build after the crash was **byte-identical** to a normal build.

**Decision: WAL.** It saves as fast as "end" (about 6× faster than the old way) **and** keeps the most finished
work after a crash. ("end" is fast but loses everything if the build is killed.)

**Simple picture:** the old way rewrote the notebook neatly after every line. WAL just writes each new line at
the end of a side page, and tidies up later.

### Step 3: How to detect a change (level 3, rebuilder)

**Question:** is hashing every file every time the problem? What about time stamps like Ninja?

**Options tested:**

| Option | How it decides "changed?" |
|---|---|
| **sha** (old) | Read every input file and SHA-256 it, every build |
| **mtime** | Only the file's time stamp + size (like Ninja); never reads the file |
| **hybrid** | Time stamp + size first; **only if they changed**, read and SHA-256 the file |

**How:**
- **Part A, no-op cost as projects grow:** build again with nothing changed, 5 runs each, on synthetic 100 /
  1,000 / 10,000, zstd, zlib. Ninja too.
- **Part B, 7 everyday changes** on zlib (3 runs) and zstd (1 run). Four build folders (Ninja, sha, mtime,
  hybrid) share **one** copy of the sources, so each change hits all four. The changes:
  1. nothing changed;
  2. **touch**: save the file again, same content (new time stamp only);
  3. comment added to a `.c` file;
  4. real code added to a `.c` file;
  5. comment added to a header file;
  6. compiler flag changed (`-DBENCH_FLAG=1`);
  7. **branch switch**: 5 files changed and changed back (same bytes, new time stamps), like `git checkout` there
     and back.
- After each change, all four folders' outputs and program outputs were compared (correctness), then the change
  was undone.

**Results, part A (nothing changed), median ms:**

| Project | sha | mtime | hybrid | Ninja |
|---|---|---|---|---|
| zlib | 257 | 234 | 234 | 30 |
| zstd | 398 | 322 | 332 | 37 |
| synthetic 1,000 | 1,296 | 960 | 950 | 48 |
| synthetic 10,000 | 10,192 | 7,404 | 7,539 | 222 |

**Results, part B (zstd), ms and number of tasks rerun:**

| Change | Ninja | sha | mtime | hybrid |
|---|---|---|---|---|
| touch (same content) | 1,075 (5) | 411 (0) | 1,371 (5) | **328 (0)** |
| comment in .c | 3,818 (5) | 3,635 (2) | 4,107 (5) | 3,685 (2) |
| code in .c | 3,756 (5) | 4,107 (5) | 4,012 (5) | 4,052 (5) |
| comment in header | 21,634 (61) | 22,593 (58) | 22,695 (61) | 21,665 (58) |
| compiler flag | 26,117 (88) | 26,701 (87) | 27,353 (88) | 26,381 (87) |
| branch switch | 13,793 (13) | 394 (0) | 14,087 (13) | **317 (0)** |

**What we learned:**
- Switching from hashing to time stamps saved only 10–30%. **Hashing was NOT the main cause.** We were still
  8–33× slower than Ninja on no-op builds even without hashing, so the cause had to be elsewhere (steps 4 and 6).
- **Time stamps make you rebuild for nothing.** mtime (like Ninja) reran tasks after a touch and a branch switch.
  sha and hybrid did not, because the content was the same.
- Why "comment in .c" reruns 2 instead of 5: the comment changes the `.c` file, so its 2 compiles rerun (one for
  the static library, one for the DLL). But the compiled `.obj` files come out **identical** (comments vanish
  during compiling). Our engine sees the same content and **skips the library and program links**. Ninja sees
  new time stamps and relinks.
- **hybrid** = sha's correctness at mtime's speed.
- After a laptop restart (files not in memory any more), the first sha no-op on the 10,000-file project took
  **197 s**, because it had to re-read every file. hybrid took **7.3 s**.

**Correctness:** zlib passed every check in every scenario. On zstd, the program output was identical in every
scenario. A file-name difference (see part 8) was checked by content: all 89 outputs were byte-identical.

**Decision: hybrid.**

**Simple picture:** a teacher checking homework. sha = read every page of every notebook every day. mtime =
only look at the date written on the cover (fooled if someone rewrites the date). hybrid = look at the date
first, and read the pages only if the date changed.

### Step 4: Start-up cost (level 0, fixed costs)

**Question:** how much time goes before our engine does any work, and can we avoid it?

**How:**
- Part A: start Python with nothing (`python -c pass`), and with our imports, 10 times each.
- Part B: `python -X importtime` shows the cost of each module.
- Part C: call the engine **11 times inside one already-running Python process** (as a web server would)
  and compare with starting a new process each time.

**Results:**

| | Time |
|---|---|
| Start Python, empty | 85 ms |
| Start Python + our imports | 155 ms |
| Heaviest imports | json 28 ms, site 28, concurrent.futures 20.5, subprocess 11, hashlib 10, sqlite3 10 |
| zlib no-op, **new process each build** (hybrid) | 234 ms |
| zlib no-op, **inside a running process** (hybrid) | **51 ms** |
| Ninja (zlib no-op) | 30 ms |

**What we learned:** on small projects, **starting Python cost more than all our real work.** Ninja is a
compiled C++ program, so it starts almost instantly. We can't make Python start faster, but we can **start it
only once**.

**Decision: the engine runs inside the web server** (FastAPI). Python starts once, and each build is just a
function call.

### Step 5: Task order and number of jobs (level 2, scheduler)

**Question:** does the order in which ready tasks start matter? How many jobs at once is best?

**FIFO vs critical path, explained with an example.** Imagine 1 worker and these tasks:
```
short  ─────────────────────┐
L1 ──> L2 ──> L3 ───────────┴──> top        (top needs both 'short' and L3)
```
- **FIFO** may start `short` first (it was listed first). Then L1, L2, L3 still have to run one after another,
  so `top` starts late.
- **Critical path first** starts L1 first, because it begins the **longest chain** (L1 → L2 → L3 → top). The
  long chain gets going early, and `short` fits in while the others wait.

With 8 workers, the same idea keeps the long chains (e.g. compile → library → program) moving, so the build's
end is not held up by a chain that started late. **Ninja does exactly this** (`ComputeCriticalPath` in
`build.cc`). Each task's priority = the number of real tasks on the longest chain from it to the end.

**How:**
- **Part A:** full builds with FIFO vs critical path vs Ninja: zlib (5 runs), zstd (3), synthetic 1,000 (3).
  Every task's start/end time was recorded to compute the lower bound and achieved parallelism (see 5.3 E).
- **Part B:** zlib with 1, 2, 4, 8, 16, 18 jobs, Ninja vs ours, 3 runs each.
- **Part C:** 200 tasks that do nothing (`cmd /c rem`), to measure the cost of just starting a process.

**Results, part A (full build, median):**

| Project | ours FIFO | ours critical path | Ninja |
|---|---|---|---|
| zlib | 2.59 s | 2.38 s | 1.86 s |
| zstd | 28.2 s | 27.8 s | 27.7 s |
| synthetic 1,000 | 33.6 s | 33.1 s | 29.6 s |

**Results, part B (zlib, seconds, ours / Ninja):**

| Jobs | 1 | 2 | 4 | 8 | 16 | 18 |
|---|---|---|---|---|---|---|
| ours / Ninja | 10.1 / 9.6 | 5.7 / 5.0 | 3.3 / 2.9 | 2.5 / 2.0 | 2.4 / 2.0 | 2.9 / 2.1 |

**Results, part C:**
- 1 job: 29 ms per process for both tools.
- 8 jobs: ours 5.6 ms vs Ninja 8.8 ms.
- Starting processes is **not** our problem.

**What we learned:**
- Critical path was faster than FIFO on all three projects.
- 8 jobs is the sweet spot. 16 is about the same; 18 (Ninja's default here) is worse for both tools.
- On zlib the best possible time (lower bound) is about 1.6 s. Ninja reaches 1.86 s, we reach 2.38 s, of which
  about 0.25 s is start-up + parse (fixed by steps 4 and 6).

**Decision: critical path order, 8 jobs.**

**Note:** during this step the laptop went to sleep twice (see part 8). The affected runs were thrown away and
run again; the table above uses only clean runs.

### Step 6: The parser (level 1)

**Question:** how slow is our parser, why, and can we avoid re-parsing?

**How:**
- **Part A:** parse each build.ninja 5 times and take the median. Compare with Ninja's own `.ninja parse`
  number from `ninja -d stats`.
- **Part B:** **cProfile** (Python's profiler: shows which function used the time) on the biggest file.
- **Part C:** save the parsed result (`pickle`), load it back, and compare load time with parse time. Also
  check the commands are identical after loading.

**Results:**

| build.ninja | Size | ours | Ninja | ours ÷ Ninja |
|---|---|---|---|---|
| zlib | 77 KB | 34 ms | 1.5 ms | 23× |
| synthetic 1,000 | 0.9 MB | 395 ms | 10 ms | 40× |
| synthetic 10,000 | 8.6 MB | 3,883 ms | 86 ms | 45× |

- Ours costs about **0.4 ms per build line**.
- The profiler shows most of the time in two functions:
  - `eval_string`, which expands `$variables`;
  - `peek`, which looks at **one character at a time** and was called **8.1 million times** for the big file.
  Ninja's tokenizer is generated machine code (re2c); ours is Python going letter by letter.
- **Cache test:** loading the saved result took **107 ms instead of 3,883 ms** (36× faster), with identical
  commands. On zlib: 0.4 ms instead of 34 ms.

**Decision: parse cache.** Keep the parsed build.ninja in memory. Before each build, compute the SHA-256 of
build.ninja and every file it includes; if all are unchanged, reuse it, otherwise parse again.

**Simple picture:** don't re-read the whole textbook before every exam if not a single page changed.

### Where the remaining time went (hybrid no-op, before the final fixes)

| Project | Total | Biggest parts |
|---|---|---|
| zlib | 156 ms | imports 105 ms, parse 30, checking 13 |
| synthetic 10,000 | 7.4 s | parse 3.5 s, checking 2.6 s (20,058 file checks in one thread), missing-file check 0.76 s (a second check of every file) |

---

## 7. The final combination and the final test

### 7.1 What we chose

| Part | Old (prototype) | **Final** | Evidence |
|---|---|---|---|
| Parser | Parse every build | **Same proven parser + parse cache** | Step 6 |
| DAG | graphlib | graphlib (same) | – |
| Scheduler | FIFO | **Critical path, 8 jobs** | Step 5 |
| Rebuilder | sha (hash everything) | **hybrid** (stat, hash only if changed) | Step 3 |
| Fingerprint | SHA-256(command + inputs + headers) | same | – |
| Store | SQLite, commit per task | **SQLite WAL + synchronous=NORMAL** | Step 2 |
| Start-up | New Python process per build | **Inside the web server** | Step 4 |

The final engine is `demo_web/backend/engine.py`.

**How we wrote it** (test-driven development, TDD): first a test, see it fail, then the code, see it pass.
- **37 engine + server tests and 17 web-page tests.** They cover:
  - tasks run in dependency order;
  - a second build runs nothing;
  - touch → nothing runs;
  - a content change reruns only its chain;
  - a header change reruns its compiles;
  - order-only inputs don't cause reruns;
  - a failure stops the build and is retried next time;
  - loops and missing files are rejected;
  - critical-path order;
  - WAL is on.
- **Proving the tests work:** we deliberately broke the engine 4 times, and each time the tests caught it:
  1. ignoring headers;
  2. counting order-only inputs;
  3. using FIFO;
  4. using time stamps instead of content.

### 7.2 The final test on all 20 projects

Script `timing_study/final_confirm.py`. Three engines, same projects, 8 jobs, 5 runs each, median:
- **Ninja**;
- **proto**: the old engine;
- **final**: the new engine, called inside a running process as the website does.

| | Ninja | proto (old) | **final** |
|---|---|---|---|
| Full build, total | 14,059 ms | 19,004 ms (1.35×) | **13,868 ms (0.99×)** |
| No-op, total | 1,111 ms | 3,801 ms (3.42×) | **261 ms (0.23×)** |
| Correct | 20/20 | 20/20 | **20/20** |

Per-project table: `timing_study/results/FINAL_CONFIRMATION.md`.

**zstd through the demo website (single runs, on the charger):**

| | Ours | Ninja |
|---|---|---|
| Full build (88 tasks) | 28.46 s | 28.49 s |
| Nothing changed | 0.08 s | 0.06 s |
| Touch a .c file | **0.08 s, 0 ran** | 4.17 s, 5 ran |
| Comment in a .c file | **3.65 s, 2 ran** | 4.16 s, 5 ran |

### 7.3 Results analysis (what it means)

1. **Full builds now match Ninja.** Most of a full build is the compiler working, and both tools run the same
   compiler commands. Once our overhead (saving, order) was fixed, the totals became equal.
2. **"Nothing changed" builds are now faster than Ninja.** Two reasons:
   - we don't start a new process (the server is already running);
   - the parse cache and the hybrid check do very little when nothing changed.
3. **Our content-based trace beats Ninja's time stamps** when a file's time changes but its content doesn't
   (save without edits, git branch switch), and when a rebuilt file comes out identical (comment edits). Ninja
   rebuilds in these cases; we skip.
4. **The hash was never the main problem.** Start-up, saving and parsing were.

---

## 8. Problems we hit

We record these because a careful RCA must show what went wrong in the measuring too.

| Problem | What happened | How we handled it |
|---|---|---|
| **Laptop went to sleep during step 5** | Standby at 07:53–07:56 and 08:04–08:11 (Windows event log). The "never sleep" setting had been reset; the laptop was on battery at first. One run showed 448 s instead of ~31 s. | Charger in, sleep set to "never". Runs that overlapped the sleep were thrown away and **re-run** (`exp5_rerun.py`). |
| **Cold files after a restart** | First sha no-op on 10,000 files took 197 s (files read from disk again). | Explained and kept as a finding: it is one more reason for hybrid. |
| **CMake file names** | CMake names some `.obj` files after the build folder's path, so two folders had different file names for identical files. A file-by-file check reported "different". | Compared by **content** instead: all 89 zstd outputs byte-identical. |
| **Project 11** | Its custom target reruns every build. | Ninja does the same (by CMake design); counted as correct. |
| **Database file locked** (step 2) | Test script forgot to close the SQLite connection. | Fixed and the whole step re-run. |
| **Bug in the start-up measurement** (step 4) | The import breakdown kept only the top-level number. Found by a smoke test before the real run. | Fixed and re-tested before running. |
| **Clean deleted build.ninja** (final engine) | CMake's build.ninja has a task that rebuilds build.ninja itself. Our clean deleted it. Ninja's clean keeps such "generator" outputs. | A test reproduced it; fixed to match Ninja. |
| **Working folder shared by the server** | The engine changed the process's folder during a build; another request could interfere. | A test reproduced it; the engine now uses full paths. |

---

## 9. Limits

Say these openly if asked; they make the work more believable, not less.

1. **Start-up is not counted for our final engine.** It runs inside the already-running web server, so it skips
   Python start-up (~155 ms). Ninja starts a new process each time. That is our design, but it is part of why
   our no-op is faster.
2. **3 projects are still slower than Ninja on a full build:** zlib +10% (2,230 vs 2,027 ms), project 10 +18%
   (605 vs 512 ms), project 11 +9% (663 vs 606 ms).
3. **The parser itself is still 23–45× slower than Ninja's.** The cache hides it only while build.ninja doesn't
   change. When CMake rewrites build.ninja, we pay the full parse once.
4. **hybrid trusts time + size.** If a file's content changed but its time stamp and size stayed exactly the
   same, we would miss it. **Ninja has the same weakness** (it trusts time stamps completely).
5. **One laptop, Windows only, one compiler** (GCC 13.2), C projects only.
6. Some numbers (the zstd website demo) are **single runs**. The 20-project totals are medians of 5.

---

## 10. Questions the reviewers may ask

**"Why not just use Ninja?"**
We use the same input (CMake's build.ninja) and we are in the same class of build system. We add three things:
1. a **content-based** trace, which skips rebuilds Ninja does for nothing (touch, branch switch, comment edits);
2. a **live view** of the build (the website);
3. a **measured explanation** of where the time goes.

**"What exactly was the root cause?"**
Not the SHA-256. The extra time was:
1. Python start-up (~155 ms per build);
2. saving after every task (424 ms on zlib);
3. the parser (0.4 ms per line);
4. FIFO order.

We proved this by changing one part at a time (part 6).

**"How did you measure time?"**
- Python's `time.perf_counter()` around the whole run, for both tools.
- Phase timers inside our engine; `ninja -d stats` inside Ninja.
- 5 runs, median.
- Same 8 jobs; tools take turns going first; clean before every full build; laptop on the charger.

(Part 5.3 shows the exact code.)

**"How do you know your engine builds correctly?"**
- Every timed test first checked that the programs from both builds print the same output.
- For zstd: compress + decompress gives back the same file, and both builds' compressed files are byte-identical.
- A second build must run nothing.
- Plus 37 automated tests, 4 deliberately broken versions that the tests caught, and the crash test in step 2.

**"Isn't the no-op comparison unfair?"**
Partly, and we say so (part 9, limit 1). Our design is a long-running server, so we don't pay start-up.

As a new process, each no-op would cost about 155 ms more. For the 20 projects that is about
0.26 s + 20 × 0.155 s ≈ 3.4 s: still better than the old 3.8 s, but about 3× Ninja's 1.1 s.

The full-build comparison (0.99×) is fair: both tools do all the work, and there the start-up is small next to
the compiling.

**"What is critical path scheduling?"**
Start the tasks that begin the **longest chain** first, so the end of the build isn't held up by a chain that
started late. Ninja does this too. On all three projects it was faster than FIFO (part 6, step 5).

**"Why WAL? Is it safe?"**
Yes:
- SQLite's documentation says WAL with synchronous=NORMAL can't corrupt the database and survives a program
  crash.
- We tested it: we killed a build after 9 s; it kept 34 finished tasks, and the next build was byte-identical
  to a normal build.
- Only a sudden power loss can lose the last few saves, and then those tasks just run again.

**"Why 8 jobs and not 18 like Ninja?"**
We measured 1, 2, 4, 8, 16 and 18. 8 and 16 were best; 18 was slower for both tools on this laptop.

**"Why synthetic projects?"**
To control the size (100 / 1,000 / 10,000 files) with everything else the same, so we could see how each cost
grows. Real small projects hide those costs.

---

## 11. Where everything is, and how to run it again

### 11.1 File map

| What | Where |
|---|---|
| **This guide** | `ROOT-CAUSE-ANALYSIS.md` |
| Short formal report (for the guide) | `timing_study/results/RCA_REPORT.md` |
| Final 20-project table | `timing_study/results/FINAL_CONFIRMATION.md` |
| First measurement | `timing_study/bench.py` → `timing_study/results/SUMMARY.md` |
| Old engine (prototype, with options) | `timing_study/proto_engine.py` |
| Test input generator / checker | `timing_study/inputs/gen_synthetic.py`, `timing_study/inputs/validate_inputs.py` |
| zstd download (+ checksum) | `timing_study/inputs/real/` |
| Experiment scripts | `timing_study/experiments/exp2_commit.py`, `exp3_rebuilder.py`, `exp4_startup.py`, `exp5_scheduler.py`, `exp5_rerun.py`, `exp6_parser.py` (shared helpers: `exp_common.py`) |
| Experiment results (JSON) | `timing_study/results/experiments/` |
| Experiment logs | `timing_study/results/experiments_exp2_log.txt` … `exp6` |
| Final engine + website + tests | `demo_web/` (start here: `demo_web/README.md`) |
| Ninja source we studied | `ninja_study/source_v1.13.2/` |
| Our parser + 20 projects | `Build_ninja_proof/` |
| Research paper | `gate1_prep/gate_1_research_paper_build-systems.pdf` |

### 11.2 Commands (Windows cmd)

**Needed:** Python 3.13, GCC (MSYS2), CMake and Ninja (`pip install cmake ninja`), and for the website Node.js.
Use a folder with a few GB free for the temporary builds, e.g. `C:\rca`.

**First measurement, 20 projects:**
```
cd C:\Users\Asus\Desktop\Mini_project\timing_study
python bench.py
python summarize.py
```

**Step 1: make and check the test inputs** (the 10,000-file project alone takes over 10 min: both tools build it):
```
cd C:\Users\Asus\Desktop\Mini_project\timing_study\inputs
python gen_synthetic.py 100   C:\rca\inputs\s100
python gen_synthetic.py 1000  C:\rca\inputs\s1000
python gen_synthetic.py 10000 C:\rca\inputs\s10000
set INPUTS_SCRATCH=C:\rca\inputs
python validate_inputs.py
```

**Steps 2–6** (run in order; step 3 reuses step 1's build folders, steps 4 and 6 reuse step 3's):
```
cd C:\Users\Asus\Desktop\Mini_project\timing_study\experiments
set EXP_SCRATCH=C:\rca\exp
python exp2_commit.py    > ..\results\experiments_exp2_log.txt 2>&1
python exp3_rebuilder.py > ..\results\experiments_exp3_log.txt 2>&1
python exp4_startup.py   > ..\results\experiments_exp4_log.txt 2>&1
python exp5_scheduler.py > ..\results\experiments_exp5_log.txt 2>&1
python exp6_parser.py    > ..\results\experiments_exp6_log.txt 2>&1
```
Measured times on 18 Nov:

| Step | Time |
|---|---|
| 3 | ~25 min |
| 4 | ~6 min |
| 5 | ~15 min without the sleep |
| 6 | ~1 min |

Step 2 was not timed separately.
**Plug in the charger and set sleep to "never" first:**
```
powercfg /change standby-timeout-ac 0
powercfg /change monitor-timeout-ac 0
```

**Final 20-project confirmation (about 7 min):**
```
cd C:\Users\Asus\Desktop\Mini_project\timing_study
set FINAL_BUILDS=C:\rca\final
python final_confirm.py
```

**Engine tests:**
```
cd C:\Users\Asus\Desktop\Mini_project\demo_web
python -m pytest tests -q
set RUN_REAL=1
python -m pytest tests\test_real_projects.py -q
cd web
npm test
```
Expected results:
- the first command: 37 passed, 2 skipped;
- the real-project tests: 2 passed;
- `npm test`: 17 passed.

**The demo website:**
```
cd C:\Users\Asus\Desktop\Mini_project\demo_web
python -m uvicorn backend.server:app --port 8000
```
Open http://127.0.0.1:8000 and stop with Ctrl + C.

Demo story on zstd:
1. Clean.
2. Build (all tasks run).
3. Build again (all skipped).
4. Choose `lib/compress/zstd_fast.c` → Touch → Build (0 ran) → Run Ninja (Ninja reruns 5).
5. Add a comment → Build (2 ran).
6. Restore.
