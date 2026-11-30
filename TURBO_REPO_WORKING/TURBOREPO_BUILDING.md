# Building the Turborepo (JS) version: phases, plan and results

Started: 2026-11-28.
Way of working:
- **Development:** SDLC + TDD. The test is written before the code.
- **Research:** TDD too. Each experiment first records the **expected result + its source**, then runs, then records **actual + pass/fail**.
- Labels: **[my analysis]** = opinion, not from a source; **[not verified]** = not checked.

Folder: `Mini_project\TURBO_REPO_WORKING\`
- `JS_ECOSYSTEM_RESEARCH.md`: literature survey + verification (Phases 1–2), with all sources.
- `TURBOREPO_BUILDING.md`: this file; the plan and the result of each phase.
- `phase3_turbo_study\`: the test monorepo used in Phase 3.
- `phase4_test_projects\`: the monorepo generator (`gen_js_monorepo.py`), its tests, `build_corpus.py` and `corpus\` (5 projects).
- `js_engine\`: our JS engine (Phase 5, not started).

---

## Phase plan

| Phase | What | Status |
|---|---|---|
| 1 | Literature survey + recheck of every claim against its source page | ✅ Done: `JS_ECOSYSTEM_RESEARCH.md` Parts 1–4 |
| 2 | Inside `turbo run build`, end to end, from Turborepo's source code | ✅ Done: `JS_ECOSYSTEM_RESEARCH.md` Part 5 |
| 3 | Turborepo hands-on on this laptop (expected vs actual) | ✅ Done: 12/12 as expected (below) |
| 4 | Test projects: the Phase 3 repo + a synthetic monorepo generator | ✅ Done: generator + 17 tests, 5 projects, all checksums match (below) |
| 5 | Our engine's JS version, TDD, one engine at a time (E1 reader, E3 inputs/outputs + dependency fingerprints, E2 `npm.cmd` command, E4 "Run Turborepo"); the C engine stays untouched | ✅ E1/E2/E3 done: 22 unit + 2 real tests pass, output byte-identical to Turborepo. E4 pending (below) |
| 6 | Benchmark vs Turborepo (same laptop, median of 5, 8 jobs): clean, no-op, one file changed, touch, outputs deleted; correctness = same `dist` | ✅ Baseline (6.5–6.7): full build 1.05–1.21× slower, root cause `npm.cmd`. Fix applied (6.8); rerun (6.9): **full build now 0.83–0.92× (ours faster)**, correct 28/28. Turborepo still wins undo / outputs deleted (output cache). layered100 rep 3 partly on battery: re-run on AC pending |
| 7 | Login + projects (users, hashed passwords, session; projects per user; graph + Build) + E4 (Run Turborepo, history) | ✅ Backend 23 tests + web 18 tests + real end-to-end test pass; security mutations caught (7.3) |
| 8 | Documents + review preparation | Not started |

---

## Phases 1–2 in short (details and sources in `JS_ECOSYSTEM_RESEARCH.md`)
- Decision (user, 2026-11-28): compare against **Turborepo**, not Nx. Reason: Turborepo's model (package scripts + one `turbo.json`) matches our engine.
- JS building has 2 levels:
  - **A:** inside a package, a bundler (Vite).
  - **B:** across packages (Turborepo). Our project matches level B.
- 5 of Claude's own errors were found and fixed in Phase 1 (`JS_ECOSYSTEM_RESEARCH.md` Part 4).
- Key Phase 2 findings that change our design:
  - Turborepo's task hash includes the hashes of the tasks it depends on (`turborepo-task-hash/src/lib.rs`).
  - Tasks run as `<package manager> run <script>` in the package folder (`native_tasks.rs`).
  - Outputs are cached only after exit code 0 (`exec.rs`).
  - Default `--continue=never` cancels all tasks on a failure (run docs).
  - No critical-path priority (`walker.rs`).

---

## Phase 3: Turborepo hands-on (expected → actual)

### 3.0 Environment (checked 2026-11-28)
- Node v22.18.0, npm 10.9.3, git 2.50.1 (Session 16 check). No pnpm → npm workspaces.
- Latest on npm today (`npm view`): **turbo 2.11.13**, **vite 8.4.0**. Vite needs Node `^20.19.0 || >=22.12.0`; 22.18.0 satisfies this.

### 3.1 Test repo design
- `phase3_turbo_study\`: an npm workspace with 3 packages in a chain, **utils → ui → web**.
- Each package is built by `vite build` (library mode) into `dist/`.
- `ui` imports `utils`, and `web` imports `ui`, through each package's `dist`. So the order really matters: building `ui` before `utils` would fail. **[my analysis, checked by test T3]**
- `turbo.json`: `build` with `dependsOn: ["^build"]` and `outputs: ["dist/**"]`.
- `git init` only, no commit (Turborepo hashes untracked files too: `hash_discovered_objects`, Phase 2).

### 3.2 Tests: expected result written BEFORE running

| ID | Test | Expected | Source of the expectation |
|---|---|---|---|
| T1 | `npx turbo --version` on Windows | Prints 2.11.13 | No Windows statement in the docs → **open** |
| T2 | Root `package.json` **without** `"packageManager"` | Error (missing package manager) | Only a test name in `package_manager/mod.rs` → **weak** |
| T3 | First `turbo run build --concurrency=8 --summarize` | 3 tasks run, in order utils → ui → web; a JSON summary in `.turbo/runs` | `^build` (configuring-tasks docs); `--summarize` (run docs) |
| T4 | Same command again, nothing changed | 3 × cache hit, logs replayed, no `vite` process | Caching docs; `exec.rs` (`CacheHit` before spawn) |
| T5 | Touch `utils/src/index.js` (time only) | 3 × cache hit | **[my analysis]**: git blob hash ignores time |
| T6 | Change the content of `utils/src/index.js` | All 3 rerun (utils, ui, web) | Task hash includes the dependency hashes (`turborepo-task-hash/src/lib.rs`) |
| T7 | Delete `ui/dist`, nothing else changed | ui = cache hit, `dist` restored, no process | Caching docs ("restore the files from the cache"); `fs.rs` restore |
| T8 | Make a cycle (utils depends on web) | Error "Cyclic dependency detected", nothing runs | `turborepo-graph-utils/src/lib.rs` |
| T9 | One task fails while another runs in parallel | Turbo cancels all tasks; the dependents don't run; turbo exits non-zero | Run docs `--continue` default `never`; `execute.rs` |
| T10 | A package with no `build` script | No task for it (kept/dropped unknown) | **Not confirmed** in Phase 2 |
| T11 | `--graph` (dot) | Edges utils←ui←web | Run docs `--graph` |
| T12 | Time one `vite build`; build twice and compare `dist` SHA-256 | Time: unknown. Same bytes: unknown | **Open**, measured here |

### 3.3 Results (run 2026-11-28, turbo 2.11.13, vite 8.4.0, npm 10.9.3, this laptop)
Every turbo run from T3 on used `TURBO_TELEMETRY_DISABLED=1`. The very first run printed that "Turborepo now collects completely anonymous telemetry"; the variable is the documented opt-out ([telemetry docs](https://turborepo.dev/docs/telemetry)). The machine's global setting was not changed.

| ID | Actual result (copied from the output) | Pass? |
|---|---|---|
| T1 | `npx turbo --version` → `2.11.13` | ✅ Runs on Windows |
| T2 | `x Could not resolve workspace. -> Missing devEngines.packageManager or legacy packageManager field in package.json`; nothing built | ✅ (now confirmed: **`"packageManager"` is required**; we set `"npm@10.9.3"`) |
| T3 | `utils:build: cache miss, executing` → `ui` → `web`; `Tasks: 3 successful`; `Time: 4.612s`; summary written to `.turbo/runs/<id>.json`. Summary `dependencies`: ui → `utils#build`, web → `ui#build`. `web/dist/index.js` contains the code of ui and utils | ✅ |
| T4 | 3 × `cache hit, replaying logs`; `Cached: 3 cached, 3 total`; `Time: 280ms >>> FULL TURBO` | ✅ |
| T5 | `touch` changed the time (23:51:01) → 3 × `cache hit`, the same 3 hashes; `Time: 174ms` | ✅ Touch = no rebuild |
| T6 | Appended `// changed` to `utils/src/index.js` → **all 3** `cache miss, executing`, with 3 new hashes (utils `814f4a29…`, ui `a58a1b9e…`, web `a125e449…`); `Time: 4.27s` | ✅ ui and web reran though their own files didn't change |
| T7 | `rm -rf packages/ui/dist` → 3 × `cache hit`; `ui/dist/index.js` is back; `Time: 169ms` | ✅ Outputs restored, no build |
| T8 | utils given a dependency on web → `x Cyclic dependency detected: utils#build, ui#build, web#build` + "The cycle can be broken by removing any of these sets of dependencies: …"; **exit code 1**; nothing ran | ✅ Text matches `turborepo-graph-utils/src/lib.rs` |
| T9 | utils build = `process.exit(3)`; a 6-second `slow` task ran in parallel → `utils#build: ERROR … exited (3)`; `slow` **did not finish** (no `dist/x`; total `Time: 1.668s` < 6 s); ui and web never started; **turbo exit code 3** | ✅ Running tasks are cancelled; exit = the task's code |
| T10 | Package `nobuild` (no `build` script): "Packages in scope: nobuild, …"; it **appears in the graph** (`nobuild#build -> ___ROOT___`) but is **not run** ("Tasks: 3 total") | ✅ Answers an open Phase 2 question |
| T11 | `--graph` (dot): `ui#build -> utils#build`, `web#build -> ui#build`, `utils#build -> ___ROOT___` | ✅ |
| T12a | Two `--force` builds → SHA-256 of all 3 `dist/index.js` files **identical** | ✅ Vite 8 output is byte-identical → usable for the correctness check |
| T12b | In `packages/utils`, median of 5: `npm.cmd run build` **1,664 ms**; `node …/vite/bin/vite.js build` **569 ms**; `node -e 0` **70 ms** | Measured (no expectation) |

### 3.4 Extra facts found while running (not planned, verified by the output)
1. **Input hashes = git blob hashes.** The summary's inputs for utils (`src/index.js` → `f643dbe6…`, `package.json` → `4ec6e442…`, `vite.config.js` → `ddad0b78…`) are exactly what `git hash-object` prints. This confirms the Phase 2 source reading.
2. **How turbo starts a task on Windows** (from the T9 error text):
   - turbo ran `C:\Program Files\nodejs\node.exe C:\Program Files\nodejs\node_modules\npm\bin\npm-cli.js run build`, i.e. Node + npm's script, not `npm.cmd`;
   - npm then ran the script with `C:\WINDOWS\system32\cmd.exe /d /s /c node -e "process.exit(3)"`.
3. **Reverting a change gives a cache hit.**
   - After `utils/src/index.js` was put back (T10 run), the utils hash went back to `79d3bdb3…` (the T3 hash) → cache hit, old outputs restored.
   - Turborepo keeps many past results ("constructive traces", paper p. 26).
   - Our engine keeps only the latest fingerprint per task, so it would **rerun** after a revert. **[my analysis, from `engine.py` `fp` table: one row per task]**
4. **Where a task's time goes.** Each task took about 1.4–1.5 s in the T3 summary (ui 1,517 ms, utils 1,530 ms, web 1,403 ms), but Vite reported "built in 37–81 ms". T12b splits it:
   - starting **npm** costs about **1.1 s** (1,664 − 569 ms);
   - starting Vite itself costs about 0.5 s.
   - This is the same kind of root cause as "start-up" in our Ninja RCA. Both tools pay it, because both use `npm run`.

### 3.5 What Phase 3 changes in our plan **[my analysis]**
- **E1:** the root `package.json` must have `"workspaces"` (and `"packageManager"` if we want Turborepo to run on the same repo). A package with no script for the task is **not run** (same as Turborepo, T10).
- **E2:** run `npm.cmd run <script>` (or, like turbo, `node npm-cli.js run <script>`) in the package folder. Calling `vite` directly would save about 1.1 s per task, but then npm's environment and `cmd.exe` behaviour change, and the comparison is no longer like for like. **Decide in Phase 5; not silently.**
- **E3:** the fingerprint **must include the fingerprints of the tasks it depends on** (T6 shows Turborepo does this). Touch → no rebuild must hold (T5).
- **E4 / benchmark:**
  - Turborepo will win "outputs deleted" (T7: 169 ms, no build) and "revert a change" (extra fact 3).  - For a fair "clean build" comparison, use `--force` plus deleting `.turbo`.
  - The no-op baseline to beat: **174–280 ms** on 3 packages (T4/T5).
- **Failure policy:** Turborepo cancels running tasks (T9); ours lets them finish. Keep this as a stated design difference.

### 3.6 Phase 3 status: ✅ Done
- All 12 tests passed against their written expectation (T12b was a measurement).
- Still open:
  - whether `devDependencies` also create package edges (not tested: our test repo used only `dependencies`);
  - local-then-remote cache order (remote cache not used).
- The test repo stays in `phase3_turbo_study\` (with `nobuild`; `slow` removed; utils back to the original). `node_modules`, `dist` and `.turbo` are generated and ignored by `.gitignore`.

---

## Design discussion after Phase 3: the output-cache gap, architecture, language (2026-11-28/29)

### Q1. "How much slower would ours be than Turborepo?" (outputs deleted / change undone)
**Estimate, not yet measured.** Our JS engine doesn't exist yet. The estimate assumes it reruns the same `npm run build` tasks Turborepo ran in Phase 3. Turborepo's times are measured.

| Case (3-package test repo) | Turborepo (measured) | Ours (estimate) | Ours slower by |
|---|---|---|---|
| `ui/dist` deleted | 169 ms, restored from cache (T7) | Reruns `ui` only: ~1.5 s (ui task = 1,517 ms in T3) | ~1.3 s, about 9× |
| A change in `utils` undone | ~170–280 ms, cache hit (T4/T5/§3.4) | Reruns utils → ui → web: ~4.3 s (same chain took 4.27 s in T6) | ~4 s, about 15–25× |

- In these two cases we rerun the tasks; Turborepo copies the saved outputs back.
- So the gap = the build time of the tasks that must rerun: about 1.5 s per task on this laptop, of which about 1.1 s is starting npm (T12b). It grows with project size.
- In every other case (clean, no-op, touch, a real change) both tools run or skip the same tasks, so we expect to be close. **To be measured in Phase 6.**
- Reason: Turborepo stores the outputs (constructive traces, paper p. 26); we store only fingerprints (verifying traces, like Ninja).

### Q2. "Do we need to change our architecture to match Turborepo, like we did for Ninja?"
**No, not the whole architecture: only E3's rebuilder.**

| Part | Ours vs Turborepo | Change needed? |
|---|---|---|
| Graph (E1) | Same idea: DAG, cycles refused | Only the new `package.json` reader (already planned) |
| Scheduler + execution (E2) | Same idea: ready tasks as child processes with a limit; ours adds critical path | No |
| Rebuilder (E3) | **Different:** ours stores fingerprints only; Turborepo also stores the outputs | **Yes: this is the whole gap** |

- **Why this differs from the Ninja case:**
  - With Ninja both tools had the same design, and we were slower because of overheads (start-up, saving, parser, FIFO, hashing; RCA). Fixing the overheads closed the gap.
  - With Turborepo the gap is a design feature. No overhead fix can close it; only adding the feature can.
- **The feature (proposal, E3 only):**
  - after a task succeeds, save an archive of its outputs named by its fingerprint;
  - keep several fingerprints per task (change the `fp` table key);
  - when outputs are missing or a change is undone and the fingerprint matches a saved one → unpack instead of running.
- **Order agreed (RCA style: build → measure → fix):**
  1. Phase 5: build the JS engine, with the `fp` table designed to allow several fingerprints per task.
  2. Phase 6: measure the gap against Turborepo.
  3. Then add the output cache to E3 and measure again.

### Q3. "Will the JS engine be written in Python?"
**Yes** (as planned in Sessions 13 and 16).
- Python engine (graph, scheduler, fingerprints); SQLite (`sqlite3`); Python `subprocess` runs `npm.cmd run build` in each package folder.
- JavaScript = the projects being built (npm + Vite) and our React web page.
- Reasons:
  - the HOD asked to build **JS projects**, not to write the tool in JS (your clarification, Session 13);
  - Turborepo itself is Rust, not JS (Phase 2);
  - the tested engine is reused.
- **Action for the user:** confirm with the HOD/guide that this reading is right before Phase 5.

### Decisions taken (user, 2026-11-29)
- **Keep `npm run`** for tasks (like Turborepo, for a like-for-like comparison). Calling Vite directly (~1.1 s/task faster, T12b) is only a possible future improvement.
- **New folder** `TURBO_REPO_WORKING\js_engine\` for the JS engine; `demo_web` (the C version) stays untouched.
- **Follow Claude's recommendations:** the `fp` table allows several fingerprints per task from the start; the output cache comes after the Phase 6 measurement.

---

## Phase 4: Test projects (started 2026-11-29)

### 4.1 Why, and the model we copy
- We need JS monorepos of chosen sizes and shapes to test our engine and to benchmark it against Turborepo.
- Copied from the Ninja RCA's synthetic projects (`ROOT-CAUSE-ANALYSIS.md` lines 280–290, `timing_study/inputs/gen_synthetic.py`):
  - the size is chosen exactly;
  - real-project features;
  - a final program prints a **checksum**, so we can prove both tools built the same thing.

### 4.2 Generator spec: `phase4_test_projects\gen_js_monorepo.py` **[design, my proposal]**
- Usage: `python gen_js_monorepo.py <n_packages> <out_folder> [--shape chain|wide|uneven|layered] [--files F] [--seed S]`
- Output: an npm workspace, the same setup as the Phase 3 repo:
  - root `package.json` with `"workspaces": ["packages/*"]`, `"packageManager": "npm@10.9.3"` (T2), and turbo 2.11.13 + vite 8.4.0;
  - `turbo.json`: `build`, `dependsOn: ["^build"]`, `outputs: ["dist/**"]`.
- Packages `p000 … p(n-1)` + a final package **`app`**:
  - each has F source files + `index.js`;
  - each is built with `vite build` (library mode) into `dist/`.
- A package may depend only on **earlier** packages, so the graph is always a DAG.
- `app` depends on every package that nobody else uses. Running `node packages/app/dist/index.js` prints `checksum=<number>`.
- The generator computes the same checksum in Python and writes `expected_checksum.txt`. That's an answer computed without either build tool.
- Shapes:
  - `chain`: each package uses the previous one (longest chain);
  - `wide`: no package uses another (most parallel);
  - `uneven`: one chain of n/2 + n/2 independent packages (tests critical-path ordering);
  - `layered`: layers; each package uses 1–2 packages of the layer before (seeded random, like a real repo).

### 4.3 Tests written BEFORE the generator (`phase4_test_projects\tests\test_gen_js_monorepo.py`)

| ID | Test | Expected |
|---|---|---|
| G1 | Root files | `workspaces`, `packageManager`, `turbo.json` build config exactly as in 4.2 |
| G2 | Package count and names | n packages `p000…` + `app` |
| G3 | DAG | Every dependency points to an earlier package; `graphlib` finds an order |
| G4 | Shapes | chain: each uses the previous; wide: none; uneven: longest chain = n/2 (+ app); layered: 1–2 deps from the previous layer |
| G5 | Imports = dependencies | Each `index.js` imports exactly the packages in its `dependencies` |
| G6 | Same seed → same files; different seed → different (layered) | Byte-identical / different |
| G7 | Files per package | F source files + `index.js` |
| G8 (real, `RUN_REAL=1`) | Generate a small repo → `npm install` → `turbo run build` → `node app/dist/index.js` | Prints the checksum in `expected_checksum.txt` |

### 4.4 Results (2026-11-29)
- **Before the generator existed:** `pytest` → `ModuleNotFoundError: No module named 'gen_js_monorepo'` (red, as TDD expects).
- **After:** `16 passed, 1 skipped` (G1–G7; G8 skipped without `RUN_REAL`).
- **G8 real build:** `RUN_REAL=1 pytest -k real` → `1 passed` (17.9 s). The real Turborepo build of a generated 6-package repo printed **exactly** the checksum Python computed.

### 4.5 The test corpus (`phase4_test_projects\corpus\`, made by `build_corpus.py`)
- `build_corpus.py` does, for each project: generate → `git init` (no commit, same as Phase 3) → `npm install` → one `turbo run build --concurrency=8` → `node packages/app/dist/index.js` → compare with `expected_checksum.txt`. It writes `corpus.json`.
- Output of the run:

| Project | Packages (+ app) | Shape | Files / package | Checksum | First Turborepo build (1 run, incl. `npx` start) |
|---|---|---|---|---|---|
| chain10 | 11 | chain | 5 | ✅ match | 19,444 ms (11 tasks) |
| wide20 | 21 | wide | 5 | ✅ match | 10,851 ms (21 tasks) |
| uneven20 | 21 | uneven (chain of 10 + 10 independent) | 5 | ✅ match | 20,182 ms (21 tasks) |
| layered30 | 31 | layered | 5 | ✅ match | 14,368 ms (31 tasks) |
| layered100 | 101 | layered (10 layers) | 5 | ✅ match | 33,687 ms (101 tasks) |

- Plus the Phase 3 repo `phase3_turbo_study\` (3 packages, chain) as the smallest project.
- The first-build times are **one run each**, only to show that the projects build. They are **not** the benchmark (Phase 6 = median of 5).
- First observation **[my analysis, to be checked in Phase 6]:** chain10 (11 packages) takes longer than wide20 (21 packages). In a chain, tasks can't run in parallel, so the time follows the longest chain, not the number of packages. This is why `uneven20` exists: to test critical-path ordering.
- Disk use: 472 MB in total; each project's `node_modules` is 94 MB (turbo + vite). It is generated and can be recreated with `python build_corpus.py`.

### 4.6 Phase 4 status: ✅ Done
- Generator + 17 tests (16 unit + 1 real build) pass.
- 5 generated projects + the Phase 3 repo, all checked by checksum.
- **Open (user decision):** add 1–2 real open-source JS monorepos, like the RCA used real zlib/zstd? A real repo is more convincing, but it needs network and a check that it builds on Windows. Not yet searched for or verified.
  - User (2026-11-29): start Phase 5 first; look for real repos during Phase 6.

---

## Phase 5: our engine's JS version (started 2026-11-29)

### 5.1 What is reused from the C engine (`demo_web\backend\engine.py`, read in full before starting)
- **Kept as is:**
  - the scheduler loop: heap by critical-path weight, thread pool, `wait(FIRST_COMPLETED)`, stop on failure but let running tasks finish (`:276-326`);
  - the weight formula, with 0 for a task without a command (`:85-87`);
  - the hybrid file check (`token()`, `:215-229`);
  - SQLite in WAL mode with one commit per finished task (`:206-212`, `:250-255`);
  - the event format (`build_start`, `task`, `build_end`), so the web page can be reused.
- **Not used:** the Ninja parser, depfiles (`.d`), `rspfile`, Ninja's "missing input" check.
- `demo_web` is **not modified**. The new code is in `TURBO_REPO_WORKING\js_engine\js_engine.py`.

### 5.2 Design **[design decisions; where Turborepo was checked, the source is named]**

| Engine | Design | Turborepo reference |
|---|---|---|
| **E1 reader** | Root `package.json` `"workspaces"` (list, or `{packages: [...]}`) → glob → each folder with a `package.json` is a package. Task graph from `turbo.json` `tasks.<name>`: `dependsOn` supports only `"^<name>"` (anything else → clear error); `outputs` = globs. Edges = workspace packages named in `dependencies`, `devDependencies`, `optionalDependencies`. Node id = `pkg#task` | Phase 2 stages 1–3; edges: `dependencies` tested (T3), the other two from the source summary only |
| E1 | A package **without the script** stays in the graph as a node with no command: never run, but order passes through it | T10 |
| E1 | Refuse before running: no workspaces, duplicate package name, cycle (graphlib; message names the cycle), no `turbo.json` / task not defined | T2, T8 |
| **E3 inputs** | All files in the package folder except `node_modules`, `.turbo`, `.git` and the output folders (first part of each `outputs` glob, e.g. `dist`). Plus the root `package-lock.json` (if present) | Turborepo: git-tracked files, lockfile part (caching docs). Ours is simpler: no `.gitignore` reading |
| E3 fingerprint | SHA-256 of: task definition (`dependsOn`, `outputs`), script text, every input path + its file hash (hybrid check), **and the fingerprints of the tasks it depends on** | Dependency hashes: `turborepo-task-hash/src/lib.rs`, T6 |
| E3 skip rule | Skip only if fingerprint = **latest** saved one for that task **and** every output file recorded at save time still exists. *(First draft said "every output glob matches a file". Found wrong while writing C9: a glob that matches nothing, e.g. `out/**`, would rerun forever. Fixed before any code.)* | Turborepo also records which files a task produced (`fs.rs`, `<hash>-manifest.json`). Outputs on disk come from the latest run, so older fingerprints can't be used until we store outputs |
| E3 store | `fp(task, fingerprint, outputs, saved_at, PRIMARY KEY(task, fingerprint))`: **several fingerprints per task** (decision 2026-11-29); `outputs` = JSON list of the produced files; `files` table as before | Ready for the output cache later |
| **E2 run** | `npm.cmd run <task>` (Windows; `npm` elsewhere) in the package folder; 8 jobs; capture output; save only on exit code 0. The runner can be swapped in unit tests (a fast Python stand-in), so unit tests don't wait about 1.5 s per npm start (T12b). Real npm is used in the integration tests | T9 text, decision "keep npm run" |

### 5.3 Tests written BEFORE the code (`js_engine\tests\test_js_engine.py`)
Unit tests use a small workspace in a temp folder and a fake runner: it "builds" a package by writing `dist/index.js` from its `src` and the `dist` of its dependencies, and it records the order and how many run at once.

| ID | Test | Expected |
|---|---|---|
| R1 | Read a 3-package chain | Nodes `utils#build`, `ui#build`, `web#build`; edges ui→utils, web→ui |
| R2 | No `"workspaces"` | Error before running |
| R3 | Cycle | Error naming the cycle |
| R4 | Two packages with the same name | Error |
| R5 | Middle package has no `build` script | It is never run; order still goes through it |
| R6 | No `turbo.json` / task not in it | Error |
| R7 | `dependsOn: ["lint"]` (unsupported) | Clear error |
| R8 | Weights | chain utils/ui/web = 3/2/1 |
| C1 | Build twice | 1st: all run; 2nd: all skipped |
| C2 | Touch a file | All skipped |
| C3 | Content change in `utils` | utils, ui, web rerun (T6 behaviour) |
| C4 | Content change in `web` only | Only web reruns |
| C5 | Delete `ui/dist` | ui reruns; utils and web skipped |
| C6 | Change the script text in `ui/package.json` | ui and web rerun |
| C7 | Change then undo | Reruns (our documented difference from Turborepo); `fp` keeps 2 rows for that task |
| C8 | Change a file in `node_modules` / `dist` / `.turbo` of a package | No rerun |
| C9 | Change `outputs` in `turbo.json` (add `out/**`, which nothing produces) | All rerun once; the next build skips all |
| X2 | Order | A task starts only after its dependencies finished |
| X3 | Limit | Never more than `jobs` running at once |
| X4 | Failure | No new task starts; running tasks finish and are saved; dependents don't run; the failed task runs again next build |
| X5 | Critical path | With 1 job on the `uneven` shape, the first task started is the start of the long chain |
| I1 (real, `RUN_REAL=1`) | Generated repo, real `npm run build` | `node app/dist/index.js` prints the expected checksum; 2nd build runs 0 tasks |
| I2 (real) | Same repo built by Turborepo | Every `dist/index.js` is byte-identical to ours |

### 5.4 Results (2026-11-29)
- **Red first:** before `js_engine.py` existed, `pytest` → collection error (module not found).
- **Green:** `python -m pytest -q` → **22 passed, 2 skipped** (R1–R8, C1–C9, X2–X5; I1/I2 need `RUN_REAL=1`).
- **Real:** `RUN_REAL=1 pytest -k "I1 or I2"` → **2 passed** (47.7 s):
  - I1: our engine ran real `npm run build` on a generated 7-package repo; `app` printed the expected checksum; the 2nd build ran 0 tasks.
  - I2: every `dist/index.js` from our engine is **byte-identical** to Turborepo's build of the same repo.
- **Do the tests really catch bugs? (mutation check, copies in the scratchpad; the real engine was not changed)**

| Deliberate bug | Tests that failed |
|---|---|
| Dependency fingerprints removed from the fingerprint | C3, C6 (a dependency changed, but its users were skipped: a **wrong build**) |
| Critical path removed (all weights 0) | X5 |

  - The first attempt at mutant 1 (with `sed`) did not change the file, and its "all passed" was ignored. It was redone with an exact text replace and checked with `diff`.
- **Added after a user question ("is our rebuilder still hybrid?"):**
  - The hybrid check is in the code (`js_engine.py:179-195`, copied from the C engine's `token()`), but no test proved that unchanged files are **not** re-read.
  - New tests:
    - **H1:** 2nd build, nothing changed → `_sha_file` called **0** times;
    - **H2:** touch one file → only **that** file is re-hashed, and 0 tasks run.
  - Mutation check: a copy that always re-hashes (`if False:` instead of the time/size check) **passed all 22 earlier tests** and failed only H1 and H2. That confirms the gap was real.
  - Suite now: **24 passed, 2 skipped** (+ I1/I2 real).

### 5.5 Engine status
- **E1 reader, E2 execution, E3 rebuilder: ✅ done and tested** (`js_engine\js_engine.py`, 287 lines; tests `js_engine\tests\test_js_engine.py`).
- **Known simplifications (stated, not hidden):**
  - `dependsOn` supports only `"^<task>"`;
  - inputs = package folder minus `node_modules`, `.turbo`, `.git` and the outputs (Turborepo reads `.gitignore`; we don't);
  - the whole root lockfile is part of every fingerprint (Turborepo uses only the part that affects the package);
  - `devDependencies` / `optionalDependencies` create edges (from the Turborepo source summary; not tested on Turborepo itself);
  - no output cache yet (decision: after Phase 6).
- **E4 (server + "Run Turborepo" button + web page): not started.**
  - Decision (user, 2026-11-29, Claude's recommendation): do Phase 6 first; build E4 together with Phase 7 (login + projects) as one new web app, so the server isn't built twice.

---

## Phase 6: Benchmark, our engine vs Turborepo (started 2026-11-29)

### 6.1 Method: the RCA's 7 rules (`ROOT-CAUSE-ANALYSIS.md` §5.2), applied to JS
1. **Correctness first:**
   - after each tool's full build, `app` prints `expected_checksum.txt`;
   - both tools' `dist/index.js` files are byte-identical;
   - a no-op runs 0 tasks.
2. **Change one thing at a time:** the same scenario script for both tools.
3. **Same conditions:** same projects, same Node/npm/Vite, **8 jobs** for both (`--concurrency=8`), same laptop.
4. **Median of 5 runs** (3 for `layered100`, the slow one, as the RCA did for slow projects).
5. **Take turns:** the tool that goes first alternates every repetition.
6. **Clean before every full build:** delete every `dist`, Turborepo's `.turbo` folders (root + packages) and our `.js_engine.sqlite*`.
7. **Laptop on the charger:** checked before the run (`Win32_Battery BatteryStatus = 2`, AC); the Windows event log is checked for sleep after the run.

**How time is measured** (RCA §5.3):
- **Turborepo:** a stopwatch around `node_modules\@turbo\windows-64\bin\turbo.exe run build --concurrency=8`. This is the real binary, not the `npx`/Node wrapper, the same way the RCA timed `ninja.exe`.
- **Ours:** method D, `engine.build(...)` timed in the same Python process, because our engine runs inside the web server.
- **Stated asymmetry (same as the RCA):** Turborepo's time includes starting its own process (about 1 process); ours doesn't.
- Telemetry off (`TURBO_TELEMETRY_DISABLED=1`). `turbo run` uses no daemon in 2.11.13 (`--help`: "The daemon is no longer used for `turbo run`").

### 6.2 Scenarios, run in this order for each tool in each repetition
- "Base file" = `p000/src/f0.js` (in phase3: `utils/src/index.js`), the start of the longest chain.

| ID | Scenario | Expected (written before running) | Source of the expectation |
|---|---|---|---|
| B1 | Clean full build | **About equal** (ratio 0.9–1.1). Both run the same `npm run build` tasks, and npm start-up dominates. Ours may gain a little on `uneven20` (critical path) | T12b (npm ≈ 1.1 s of each ~1.5 s task); RCA critical-path gain 1.4–8.1% |
| B2 | No-op | Both run 0 tasks. Time: **open**. Turborepo was 174–280 ms on 3 packages (T4/T5); ours: unknown | T4/T5, C1/H1 |
| B3 | Touch the base file | Both run 0 tasks | T5, C2/H2 |
| B4 | Change the base file | Both rerun the same tasks (the base and everything that depends on it); time about equal | T6, C3 |
| B5 | Undo that change | **Turborepo much faster:** cache hit on every task; ours reruns the same tasks as B4 | §3.4 fact 3, C7; Q1 estimate 15–25× on the 3-package repo |
| B6 | Delete the base package's `dist` | **Turborepo faster:** restored; ours reruns 1 task (~1.5 s) | T7, C5; Q1 estimate ~9× |

- Projects: `phase3` (3 packages; correctness by `dist` comparison only, no checksum), `chain10`, `wide20`, `uneven20`, `layered30`, `layered100`.
- Script: `phase6_benchmark\bench_js.py`; raw numbers in `phase6_benchmark\results.json`.

### 6.3 Smoke run on `phase3` (5 repetitions, 2026-11-29). Medians, ms (ours / Turborepo)

| Scenario | Ours | Turborepo | Ratio | Tasks run (ours / turbo) | Matches expectation? |
|---|---|---|---|---|---|
| B1 full | 5,520 | 4,569 | **1.21** | 3 / 3 | ❌ Expected 0.9–1.1. **Ours is slower** |
| B2 no-op | 11 | 262 | 0.04 | 0 / 0 | ✅ (0 tasks); ours faster |
| B3 touch | 12 | 250 | 0.05 | 0 / 0 | ✅ |
| B4 change | 5,480 | 4,558 | 1.20 | 3 / 3 | ✅ Same tasks; ❌ time, same gap as B1 |
| B5 undo | 5,355 | 262 | 20.4 | 3 / 0 | ✅ Turborepo much faster (estimate was 15–25×) |
| B6 dist deleted | 1,805 | 252 | 7.2 | 1 / 0 | ✅ Turborepo faster (estimate was ~9×) |

- Correctness: `dist` byte-identical between the tools in all 5 repetitions.
- **B2/B3 note:** ours is timed in-process (no process start); Turborepo's time includes starting `turbo.exe`. This is the same asymmetry as in the RCA (§6.1).

### 6.4 Why is our full build slower? Hypothesis (**not yet confirmed**; measured after the main run, so as not to disturb it)
- Evidence 1: `C:\Program Files\nodejs\npm.cmd` (read 2026-11-29) does 3 things for every call:
  1. starts `cmd.exe` (it is a batch file);
  2. runs **an extra Node process**, `node npm-prefix.js`, only to find npm's folder;
  3. then runs `node npm-cli.js <args>`.
- Evidence 2: Turborepo runs `node.exe …\npm\bin\npm-cli.js run build` **directly** (T9 error text, §3.4 fact 2). It skips steps 1 and 2.
- So per task we pay one `cmd.exe` + one extra Node start that Turborepo doesn't.
- Test planned: median of 5 of `npm.cmd run build` vs `node npm-cli.js run build` in one package. If the difference is about (5,520 − 4,569) / 3 ≈ 300 ms per task, the hypothesis explains the B1 gap.

### 6.5 Main run: 5 corpus projects (2026-11-29, 00:41:00 → about 01:15, `bench_log.txt`, `results.json`)
- **Rule 7 check after the run:**
  - Windows System log, 00:40–01:16: **0** Kernel-Power / Power-Troubleshooter events;
  - still on AC (`BatteryStatus 2`).
- **Correctness (rule 1):** in **all 23 repetitions**, `same_dist=True` (every `dist/index.js` byte-identical between the tools) and the checksum was correct for both tools. No-op and touch ran 0 tasks for both, every time.
- Medians, ms (ours / Turborepo = ratio). Task counts were the same in every repetition:

| Project (packages) | B1 full | B2 no-op | B3 touch | B4 change (tasks) | B5 undo (ours / turbo tasks) | B6 dist deleted |
|---|---|---|---|---|---|---|
| chain10 (11) | 17,499 / 14,687 = **1.19** | 28 / 373 = **0.08** | 30 / 354 = 0.08 | 18,359 / 14,545 = 1.26 (11) | 17,885 / 436 = **41.0** (11 / 0) | 1,712 / 340 = 5.04 |
| wide20 (21) | 8,568 / 7,315 = **1.17** | 51 / 523 = **0.10** | 50 / 520 = 0.10 | 3,589 / 3,292 = 1.09 (2) | 3,611 / 541 = **6.7** (2 / 0) | 1,807 / 556 = 3.25 |
| uneven20 (21) | 18,753 / 16,235 = **1.16** | 51 / 565 = **0.09** | 52 / 545 = 0.10 | 18,267 / 14,967 = 1.22 (11) | 18,030 / 633 = **28.5** (11 / 0) | 1,737 / 549 = 3.17 |
| layered30 (31) | 14,673 / 13,937 = **1.05** | 95 / 903 = **0.11** | 91 / 921 = 0.10 | 12,000 / 10,246 = 1.17 (12) | 12,683 / 882 = **14.4** (12 / 0) | 2,143 / 889 = 2.41 |
| layered100 (101) | 33,657 / 29,238 = **1.15** | 252 / 1,874 = **0.13** | 231 / 1,952 = 0.12 | 26,550 / 24,597 = 1.08 (65) | 26,874 / 2,027 = **13.3** (65 / 0) | 2,187 / 1,972 = 1.11 |
| phase3 (3, smoke run 6.3) | 5,520 / 4,569 = 1.21 | 11 / 262 = 0.04 | 12 / 250 = 0.05 | 5,480 / 4,558 = 1.20 (3) | 5,355 / 262 = 20.4 (3 / 0) | 1,805 / 252 = 7.2 |

- **Outlier:** layered100 repetition 1, ours B1 = **78,938 ms**. The other 2 repetitions were 33,567 and 33,657 ms; the median (33,657) is not affected.
  - Cause **not found**: no sleep event, checksum OK, ours ran first in that repetition.
  - Reported, not hidden. The RCA's rule of taking the median exists for this.

### 6.6 What the numbers say, against the written expectations (6.2)
| Expectation | Result |
|---|---|
| B1 about equal (0.9–1.1) | ❌ **Ours 1.05–1.21× slower** on every project. Cause found (6.7) |
| B2 no-op: open | **Ours 8–25× faster** (28–252 ms vs 373–1,874 ms). Turborepo's no-op time grows with the number of packages (373 → 1,874 ms). Asymmetry: ours is timed in-process, Turborepo includes starting `turbo.exe` (6.1) |
| B3 touch: 0 tasks for both | ✅ |
| B4 same tasks, time about equal | ✅ Same tasks; ❌ ours 1.08–1.26× slower (same cause as B1) |
| B5 Turborepo much faster | ✅ **6.7× to 41×**. Grows with the number of tasks to rerun (2 tasks → 6.7×, 11 in a chain → 41×) |
| B6 Turborepo faster | ✅ but **smaller than estimated** for big repos: 1.11× on layered100, because Turborepo's fixed cost per run (about 2 s at 101 packages, see B2) is close to our cost of rerunning 1 task |

### 6.7 Root cause of the B1/B4 gap: **confirmed**
- Test: in `phase3_turbo_study\packages\utils`, 7 runs each, order alternating:
  - `npm.cmd run build`: median **1,612 ms**;
  - `node "C:\Program Files\nodejs\node_modules\npm\bin\npm-cli.js" run build` (what Turborepo runs): median **1,227 ms**.
  - **We pay 385 ms more per task.**
- Check against the gap:
  - phase3 chain of 3: 3 × 385 = 1,155 ms predicted vs 951 ms observed;
  - chain10, 11 tasks in a row: 4,235 ms predicted vs 2,812 ms observed.
- The predicted extra cost is **larger** than the gap we see. Turborepo has its own costs that ours doesn't: starting `turbo.exe`, hashing, writing its cache archive. **[my analysis: these partly offset the gap]**
- So `npm.cmd` alone is enough to explain why our full build is slower.
- **Same kind of root cause as RCA step 4 ("start-up"):** a cost paid on every task that could be paid once.
- **Proposed fix (not applied; needs the user's OK):**
  - do what `npm.cmd` does **once per build** instead of once per task: find `node.exe` and `npm-cli.js` (including `npm.cmd`'s `npm-prefix.js` check);
  - then run `node npm-cli.js run <task>` for each task, exactly as Turborepo does (T9).
  - It is still `npm run`, so the decision "keep npm run" holds.
  - Test-first: a test that the runner command is `node … npm-cli.js run build`; then re-run the benchmark.

### 6.8 The fix (user: "go", 2026-11-29)
- **Tests first** (`test_js_engine.py`, Windows only):
  - **N1:** `resolve_npm()` returns an existing `node.exe` and `…/node_modules/npm/bin/npm-cli.js`;
  - **N2:** `npm_runner` runs exactly `[node, npm-cli.js, "run", "build"]` in the package folder (no `cmd.exe`, no `npm-prefix.js`);
  - **N3:** `npm-prefix.js` runs at most once across several tasks.
- **Red:** all 3 failed before the change (`resolve_npm` didn't exist).
- **Change** (`js_engine.py`, `resolve_npm` + `npm_runner`): the same lookup as `npm.cmd`, done **once per process** (`functools.lru_cache`):
  - `node.exe` next to `npm.cmd`, else `node` on PATH;
  - `npm-cli.js` next to it, or the one under `npm-prefix.js`'s folder if that exists.
  - Non-Windows still runs `npm` (not tested here).
- **Green:** `27 passed, 2 skipped`; real I1/I2 `2 passed` (checksum correct; output byte-identical to Turborepo).
- Resolved on this laptop: `C:\Program Files\nodejs\node.exe` + `C:\Program Files\nodejs\node_modules\npm\bin\npm-cli.js`. This is the **same command Turborepo runs** (T9).
- Baseline kept: `results_baseline.json`, `bench_log_baseline.txt`. New run: `results_fix.json`, `bench_log_fix.txt`.

### 6.9 Benchmark after the fix (2026-11-29, 01:17:02 → 01:44:11, all 6 projects, same script and rules)
- **Correctness:** all **28/28** repetitions `same_dist=True` with correct checksums. Task counts are identical to the baseline in every scenario.
- **Rule 7: one violation, found and recorded.** System log:
  - `01:43:45 Kernel-Power 105 "Power source change"` (charger unplugged);
  - `01:43:46–01:43:49` Modern Standby (ids 506/507);
  - `Win32_Battery` was `1` (discharging) after the run.
  - Affected: only **layered100 repetition 3, Turborepo B4–B6** (ran after 01:43:45). Turborepo's B4 there = **30,668 ms** vs 24,800 / 25,384 in repetitions 1–2.
  - Medians: that value is the largest of 3, so the B4 median (25,384) is not affected. B5/B6 there (2,179 / 1,885) are in the normal range.
  - **To be fully clean, layered100 should be re-run on AC.**
- Medians, ms (ours / Turborepo = ratio):

| Project | B1 full | B2 no-op | B3 touch | B4 change (tasks) | B5 undo | B6 dist deleted |
|---|---|---|---|---|---|---|
| phase3 (3) | 3,892 / 4,236 = **0.92** | 9 / 239 = 0.04 | 10 / 239 = 0.04 | 3,812 / 4,110 = 0.93 (3) | 3,894 / 243 = 16.0 | 1,241 / 233 = 5.33 |
| chain10 (11) | 13,345 / 14,669 = **0.91** | 28 / 350 = 0.08 | 27 / 339 = 0.08 | 13,096 / 14,470 = 0.91 (11) | 13,257 / 426 = 31.1 | 1,240 / 356 = 3.48 |
| wide20 (21) | 6,282 / 7,291 = **0.86** | 52 / 550 = 0.09 | 51 / 539 = 0.09 | 2,614 / 3,260 = 0.80 (2) | 2,721 / 537 = 5.07 | 1,405 / 521 = 2.70 |
| uneven20 (21) | 14,090 / 15,793 = **0.89** | 52 / 547 = 0.10 | 51 / 543 = 0.09 | 13,584 / 14,654 = 0.93 (11) | 13,254 / 613 = 21.6 | 1,215 / 536 = 2.27 |
| layered30 (31) | 9,058 / 10,868 = **0.83** | 75 / 721 = 0.10 | 74 / 750 = 0.10 | 7,802 / 9,220 = 0.85 (12) | 7,799 / 730 = 10.7 | 1,303 / 738 = 1.77 |
| layered100 (101) | 24,968 / 28,932 = **0.86** | 231 / 1,892 = 0.12 | 234 / 1,945 = 0.12 | 19,783 / 25,384 = 0.78 (65) | 19,872 / 2,116 = 9.39 | 1,520 / 1,933 = **0.79** |

- **Before → after the fix, our full build (B1 median):**
  - phase3 5,520 → 3,892 (−29%);
  - chain10 17,499 → 13,345 (−24%);
  - wide20 8,568 → 6,282 (−27%);
  - uneven20 18,753 → 14,090 (−25%);
  - layered30 14,673 → 9,058 (−38%);
  - layered100 33,657 → 24,968 (−26%).
- **Turborepo's B1 between the two runs:** within ±3% on 4 projects, but phase3 −7% and **layered30 −22%** (13,937 → 10,868). The layered30 baseline was noisy (its repetitions 3–4 were slow for both tools, 6.5). So the −38% for ours on layered30 is partly that noise; comparing ratios (1.05 → 0.83) is safer.

### 6.10 What we can now say (after the fix)
| Case | Result | Who is faster |
|---|---|---|
| Full build | ours **0.83–0.92×** Turborepo's time | **Ours, by 8–17%** |
| One base file changed | **0.78–0.93×**, same tasks | **Ours, by 7–22%** |
| No-op / touch | **0.04–0.12×** | **Ours** (ours timed in-process; Turborepo includes starting `turbo.exe`) |
| Change undone | Turborepo **5–31×** faster | **Turborepo** (output cache) |
| Outputs deleted | Turborepo 1.8–5.3× faster on small repos; **ours 1.27× faster on layered100** | Depends on size: Turborepo has a fixed cost per run (~1.9 s at 101 packages) |
- **Why ours is now faster at full builds: not measured.** Possible reasons, **[my analysis, unverified]**:
  - Turborepo also hashes inputs as git blobs and **writes a cache archive** (`.tar.zst`) for every task;
  - it starts its own process;
  - our critical-path order (`uneven20` is not the project with the biggest gain, so this is not the main reason).
  - Measuring this would need Turborepo with cache writing off (`--cache=local:r`), not done.
- **Remaining gap = the output cache** (B5/B6), as found in Phase 3. Next step agreed earlier: add the output cache to E3 and measure again.

---

## Phase 7: Web app with login + projects + E4 (started 2026-12-01; presentation 2026-12-02)

### 7.1 Scope (HOD points II and III + E4) **[design]**
- **Reused:**
  - `demo_web\backend\server.py` patterns: one-at-a-time lock → 409, build in a background thread, WebSocket events, allow-list + real-path check;
  - `demo_web\web` (React 18.3.1 + React Flow): `state.js` and `layout.js`, with their tests.
- **New folder:** `TURBO_REPO_WORKING\js_web\` (`backend\app.py`, `tests\`, `web\`). `demo_web` is not modified.
- **No new library:** FastAPI 0.141.1, httpx 0.28.1 (for tests) and `hashlib.scrypt` are already installed (checked).
- **Login:**
  - passwords stored as **scrypt** hash + random salt (never plain text);
  - a session = random token in an **HttpOnly** cookie, stored server-side; logout deletes it.
- **Projects:**
  - a user adds a project from the JS monorepos found under the server's project folder (allow-list + real-path check, so no `../` tricks);
  - each user sees and uses **only their own** projects (others → 404).
- **Project page:**
  - task graph; **Build (ours)** with live states over WebSocket; **Run Turborepo** (`turbo.exe run build --concurrency=8`);
  - Clean (outputs + both caches); touch / change / restore a source file;
  - **build history** (tool, time, tasks run).
- Storage: one SQLite file with tables `users`, `sessions`, `projects`, `builds`.

### 7.2 Tests written BEFORE the code (`js_web\tests\test_app.py`)
| ID | Test | Expected |
|---|---|---|
| A1 | Register + log in | 201, then 200 with an HttpOnly `session` cookie; `/api/me` gives the username |
| A2 | Password storage | The DB has no plain password; the stored hash = scrypt(password, salt) |
| A3 | Wrong password / unknown user | 401, the **same** message for both |
| A4 | Bad input | Duplicate username 409; short password or bad username 400 |
| A5 | No login | Every project endpoint → 401; WebSocket refused |
| A6 | Logout | The old session cookie stops working (401) |
| P1 | Available projects | Only folders under the project root with `package.json` workspaces + `turbo.json` |
| P2 | Add project | Allowed path → 201; outside the root or not in the list → 400; twice → 409 |
| P3 | Ownership | User B gets 404 on user A's project (graph, build, turbo, files, history) |
| P4 | Graph | Tasks and edges from `js_engine` |
| B1 | Build | 202; WebSocket gets `build_start`, `task`, `build_end` with the project id; history row saved; 2nd request while busy → 409 |
| B2 | Event privacy | User B's WebSocket does not receive user A's build events |
| T1 | Run Turborepo | Returns time, tasks run, cached; history row saved (unit test with a stand-in runner; real run with `RUN_REAL=1`) |
| F1 | File actions | touch / change / restore on an allowed source file; a path outside the project → 400 |

### 7.3 Results (2026-12-01)
- **Backend** (`js_web\backend\app.py`):
  - **Red:** `pytest` → collection error (no `app.py`).
  - **Green:** **23 passed** (A1–A6, P1–P4, B1–B2, T1, F1; parametrised cases included).
- **Security mutation check** (copies in the scratchpad; the real file unchanged):

| Deliberate bug | Caught by |
|---|---|
| Owner check removed (anyone can open any project) | P3 |
| Build events sent to every user | B2 |
| Password stored as plain text | A2 (+ login breaks, 19 tests fail) |

- **Web** (`js_web\web`, copied from `demo_web\web`): `state.test.js` changed first (Ninja → Turborepo result, + build history).
  - Red: 2 failed; green: **18 passed** (`npx vitest run`).
  - `npx vite build` OK.
  - Mistake found and fixed: the first copy used robocopy `/XD dist`, which also skipped the `dist` folders inside `node_modules` (vitest broke). Re-copied `node_modules` without the exclusion.
- **End to end with real tools** (`RUN_REAL=1`, `test_E2E_real_project`, **1 passed**, 12 s). Through the real app:
  - page served;
  - register + login;
  - add `phase3_turbo_study`;
  - Clean → Build (ours): 3 ran → Run Turborepo: OK → Build again: 0 ran;
  - history = ours, turbo, ours.
  - This is an acceptance test written after the code, so not red-first (stated honestly).
- **Real server:** `python -m uvicorn backend.app:default_app --factory --port 8000` (from `js_web`) → `GET /` 200, `GET /api/me` 401 (not logged in).
- **Not verified by Claude:** clicking through the page in a browser (Claude has no browser here). The user should click through once before presenting.
- Known limits, stated:
  - projects are added from monorepos already on the server (no zip upload, no GitHub import);
  - one build at a time for the whole server (409);
  - HTTP only on 127.0.0.1 (no HTTPS needed locally; the cookie has no `Secure` flag for that reason).
