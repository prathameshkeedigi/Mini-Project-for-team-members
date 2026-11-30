# JS ecosystem research: HOD feedback, JS build tools, comparison with our engine

Date: 2026-11-28.
Rule used: every fact has a source (official docs, tool source code, the paper, or our code and RCA).
Labels:
- **[my analysis]**: my opinion, not a fact from a source;
- **[not verified]**: could not be checked.

---

## Part 1: HOD sir's feedback, point by point

### Point I: "Work on JS source files instead of C/C++"
- What we have now: our engine reads `build.ninja`, which CMake writes for a C project. One task = one gcc command (compile one `.c` file, or link). Source: RCA §2.
- In JS, "building" happens at **two levels**. They are different tools, so we must pick one:

| Level | What it does | Main tools | One task = |
|---|---|---|---|
| A. File level (bundler) | Turns many `.js`/`.ts` files into a few output files | Vite (since Vite 8, the Rolldown bundler; before, esbuild + Rollup) | Not a separate process per file; the bundler does it inside itself **[my analysis]** |
| B. Package level (task runner / monorepo build system) | Runs `build`, `test`, `lint` scripts of many packages in dependency order, in parallel, skipping unchanged ones | Turborepo, Nx, `pnpm -r run` | One `npm run <script>` in one package, as a child process |

- Level B matches our project: a dependency-aware parallel build with skipping. Our engine already does this, but for C. **[my analysis]**
- What changes in our code: mainly the input reader. Instead of build.ninja, it reads `package.json` workspaces plus a task config. Scheduler and SQLite stay the same. The fingerprint must also include the fingerprints of the tasks it depends on (see Part 5, lesson 1). **[my analysis]**

### Point II: "Not just a web page: a login authentication system"
- Now: there is no login. Anyone who opens `127.0.0.1:8000` can build. Source: `server.py` has no auth.
- Needed: a users table, password hashing (never store plain passwords), a login session, and protected routes that return 401 when not logged in. **[my analysis]**

### Point III: "Project management, like GitHub but not GitHub: all projects in one place"
- Now: the project list is fixed (zlib, zstd), and an unknown project gives 404 (`server.py:36`).
- Needed:
  - projects table (owner, name);
  - add a project (upload a zip, or give a Git URL to clone);
  - list "my projects";
  - open one → its graph → Build;
  - build history. **[my analysis]**

### The storage question: "why pay for Google Drive when I can use a private repo?"
Checked in GitHub's official docs:

| Fact | Source |
|---|---|
| Files over **100 MiB** are blocked; Git warns over **50 MiB** | [About large files on GitHub](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github) |
| Upload from the browser: max **25 MiB** per file | same page |
| Repository: ideally **< 1 GB**, **< 5 GB strongly recommended** | same page |
| Bigger files need **Git LFS**; free plan has **10 GiB** storage + 10 GiB bandwidth | [Git LFS billing](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-storage-and-bandwidth-usage) |
| GitHub may suspend accounts or throttle file hosting if bandwidth is "significantly excessive" | [Acceptable Use Policies §9](https://docs.github.com/en/site-policy/acceptable-use-policies/github-acceptable-use-policies) |

- **Answer:**
  - Yes, you can keep source code and small files in a private repo for free.
  - It is version control for code, not a Drive replacement: large files and backup-style use run into the limits above.
- **For our project** **[my analysis]**: our system should store each project's files on **our server** (one folder per project + a row in our database). Importing from a GitHub URL (`git clone`) can be an optional way to add a project.

### GitHub's "Dependency graph" (your screenshot) is a different kind of graph
- GitHub docs: the dependency graph is "a summary of the manifest and lock files stored in a repository". For npm it reads `package-lock.json`. Source: [Dependency graph](https://docs.github.com/en/code-security/concepts/supply-chain-security/dependency-graph), [supported ecosystems](https://docs.github.com/en/code-security/reference/supply-chain-security/dependency-graph-supported-package-ecosystems).
- It lists which libraries (and versions) a repo uses. The page links it to **Dependabot alerts** ("View and update vulnerable dependencies"), and it sits in the docs' supply-chain-security section. That is why your screenshot shows "256 Total, Transitive, MIT".
- It does **not** run anything, decide build order, run in parallel, or skip work.
- Ours is a **task graph**: what runs, in which order, what can be skipped. Turborepo's `--graph` (Part 2) is the same kind of graph as ours.

---

## Part 2: Research on the JS build tools

### 2.1 Which tool is "the" JS build tool?
- There is no single one. They split into the 2 levels in Part 1.
- State of JS 2024, monorepo tools ([page](https://2024.stateofjs.com/en-US/libraries/monorepo_tools)):
  - "Monorepos have yet to cross over into the mainstream … pnpm seems like the clear front-runner."
  - "Used at work" counts (raw numbers, not percentages; read from the page text, not the chart): pnpm 3,508 · npm Workspaces 2,438 · Nx 1,917 · Yarn Workspaces 1,784 · **Turborepo 1,412** · Lerna 1,230 · Rush 147.
- **Correction:** Turborepo is a well-known build system for JS monorepos, but not the most used one. pnpm and npm workspaces are package managers with workspace features; among dedicated build systems, Nx is used more than Turborepo in this survey.

### 2.2 Turborepo (official docs + source code on GitHub, `vercel/turborepo`)

| Topic | Fact | Source |
|---|---|---|
| Language | Rust. It was ported from Go ("our porting effort is in full swing", 2023). "Turborepo 1.11 sets the Rust-based foundation". The version that finished the port: **[not found]** | [Vercel blog](https://vercel.com/blog/how-turborepo-is-porting-from-go-to-rust), [turborepo.dev/blog](https://turborepo.dev/blog); the source repo is all Rust crates |
| Package graph | "created by your package manager"; installing internal packages into each other creates the edges | [Package and task graph](https://turborepo.dev/docs/core-concepts/package-and-task-graph) |
| Task graph | Defined in `turbo.json`; a DAG of tasks | same page |
| `dependsOn: ["^build"]` | "run the task in direct dependencies before the target package" | [Configuring tasks](https://turborepo.dev/docs/crafting-your-repository/configuring-tasks) |
| Scheduler | Starts a task "only once all of their dependencies have been processed". **No priority / critical path found in the source** | `crates/turborepo-graph-utils/src/walker.rs`, `crates/turborepo-engine/src/execute.rs` |
| Parallel limit | `Semaphore::new(concurrency)`; `DEFAULT_CONCURRENCY: u32 = 10`; can also be a percentage | `execute.rs`; `crates/turborepo-run-opts/src/lib.rs`; [run reference](https://turborepo.dev/docs/reference/run) |
| Execution | Each task is a **child process**: the package manager runs the package's script | `crates/turborepo-task-executor/src/exec.rs`, `command.rs` |
| Change detection | Files hashed as **git blob objects** (uses `git ls-tree` + `git status`), with a manual fallback | `crates/turborepo-scm/src/hash_object.rs`, `package_deps.rs` |
| What is hashed | Global hash: turbo.json, lockfile, global deps, env vars, flags. Task hash: package config, lockfile part, package.json, **all git-tracked files in the package** (narrowed with `inputs`) | [Caching](https://turborepo.dev/docs/crafting-your-repository/caching) |
| What is stored | The task's **output files** (listed in `outputs`) and its logs, in `.turbo/cache` | same page |
| Cache hit | "Turborepo will restore the files from the cache" and replays the logs, without running the task | same page; [Remote caching](https://turborepo.dev/docs/core-concepts/remote-caching) |
| Remote cache | Shares the cache between machines; can be self-hosted (any HTTP server following its API spec) | Remote caching page |
| Graph view | `--graph` outputs svg / html / mermaid / dot | run reference |
| Other | `--dry` (show what would run), `--summarize` (JSON in `.turbo/runs`), `--affected` (only packages changed on this branch) | run reference |

### 2.3 Nx (official docs only)
- Builds a **project graph** from `project.json` / `package.json` and the source code. The **task graph** is built from the project graph. [How Nx works](https://nx.dev/docs/concepts/mental-model)
- Caching: hashes the task's inputs; on a match it "replays" from the cache, restoring terminal output and files. Remote cache is optional. Same page.
- `affected`: run only the tasks touched by a change. [Affected](https://nx.dev/docs/features/ci-features/affected)
- Default parallel limit and scheduler order: **[not verified]**.

### 2.4 pnpm (package manager, simplest level-B tool)
- `pnpm -r run build`: "By default, recursive `run` … execute[s] projects in topological order". Default concurrency: "the smaller of 4 and the number of available CPU cores". [pnpm -r](https://pnpm.io/cli/recursive)
- **Correction (earlier I wrote "pnpm has no cache"):**
  - "A recursive `pnpm run` never restores a task from the cache." ([task orchestration](https://pnpm.io/workspace-task-orchestration))
  - But the **experimental `pnpm pipeline`** (added in v12.4.0, pnpm 12 only) does cache: "A cache hit restores the output files and replays the recorded log". ([pnpm pipeline](https://pnpm.io/cli/pipeline))
- Order of ready tasks: "independent tasks may run in any order". "Task priority" (v12.6.0) is a **number the user sets**, not an automatic critical path. No critical path was found.
- Default `--bail`: "stops dispatching new tasks after the first failure and **cancels** the tasks already running".
- Earlier search snippet "since pnpm 11.25 …": **not found on the pages; removed**.

### 2.5 The theory link (our Gate 1 paper, already in the RCA)
"Build Systems à la Carte" (Mokhov, Mitchell, Peyton Jones), `gate1_prep\gate_1_research_paper_build-systems.pdf`:
- p. 26: "A verifying trace records only hashes or time stamps … a **constructive trace** also stores the resulting value … providing cloud-build functionality."
- p. 33: topological scheduler + constructive traces = Microsoft CloudBuild.
- **[my analysis, using the paper's terms]:**
  - **Ours** = topological scheduler (with critical-path priority) + **verifying traces** (like Ninja; RCA §4.3).
  - **Turborepo** = topological scheduler + **constructive traces** (it stores outputs and can share them).

---

## Part 3: Strict comparison: our engine vs Turborepo

| # | Aspect | Ours (S2 engine) | Turborepo | Who is ahead |
|---|---|---|---|---|
| 1 | Projects it builds | C (CMake → build.ninja) | JS/TS monorepos (package.json workspaces) | Turborepo, for the HOD's ask |
| 2 | One task = | One gcc command for one file | One npm script for one package | Different level |
| 3 | Graph | DAG; refuses a cycle, a duplicate output, or a missing input before running (`engine.py`) | DAG of package × task (petgraph). A task-graph cycle → "Cyclic dependency detected" (Tarjan SCC). Package-graph cycles are allowed | Same idea |
| 4 | Order of ready tasks | **Critical path first** (max-heap, `engine.py:282`) | No priority found in the source | **Ours**. Measured gain is small: **1.4–8.1%** (RCA step 5: zlib 8.1%, zstd 1.4%, synthetic 1.5%). *Corrected from "2–8%"* |
| 5 | Parallel limit | 8, fixed in `server.py:79` | 10 by default, configurable | Turborepo (configurable) |
| 6 | Running a task | Thread pool + child process (`subprocess.run`) | Async (tokio) + child process | Same idea |
| 7 | Change detection | Time + size check, then SHA-256 of contents | File = SHA-1 git blob hash. Task hash = **xxHash64** over all inputs, **including the hashes of the tasks it depends on** | Both content-based. Turborepo also covers env vars, the lockfile and dependency hashes |
| 8 | Touch without change | 0 tasks run (RCA §7.2) | Also skipped: 3 × cache hit (**tested**, `TURBOREPO_BUILDING.md` T5) | **Equal.** Our "beats Ninja on touch" point does **not** hold against Turborepo |
| 9 | What is stored | Fingerprint only (SQLite) | Output files + logs (`.turbo/cache`) | Turborepo |
| 10 | Outputs deleted / branch switch | Task must run again | Outputs restored from the cache, no run | Turborepo |
| 11 | Sharing between machines | No | Remote cache | Turborepo |
| 12 | Seeing the build | **Live web page**: each task's state and time over WebSocket | `--graph` file, `--dry`, `--summarize` JSON | **Ours**, for a live view |
| 13 | Users / projects / login | None | None: it is a command-line tool | Neither. This is the HOD's new ask |
| 14 | Crash safety of saved data | SQLite WAL, commit per task (RCA step 2) | **[not verified]** | — |
| 15 | Long-running tasks (dev servers) | No | Yes (`persistent`) | Turborepo |
| 16 | When a task fails | No new task starts; running tasks **finish and are saved** (`engine.py:317`) | Default `--continue=never`: "turbo will **cancel all tasks**". **Tested** (T9): a parallel 6 s task was cancelled; turbo exited with the task's code 3 | Different choice. Ours keeps finished work |
| 17 | Saved only on success? | Yes: fingerprint saved only on exit code 0 | Yes: outputs cached only on exit code 0 (`exec.rs`) | Same |
| 18 | A change is reverted | Reruns: only the latest fingerprint is kept (one `fp` row per task) **[my analysis]** | Cache hit: the old hash comes back and old outputs are restored (**tested**, `TURBOREPO_BUILDING.md` §3.4 fact 3) | Turborepo |

### What this means
1. Turborepo already does content hashing and much more (output cache, remote cache). If we only port our engine to JS, it is a smaller copy of Turborepo.
2. What we have that Turborepo doesn't:
   - critical-path ordering (verified absent in its source);
   - a live web view of the build.
3. The HOD's ask (login + all projects in one place + graph per project) is something Turborepo does not have at all. That can be our "what we add": **a web platform where a logged-in user keeps JS projects and builds them with a dependency-aware, parallel, incremental engine, with a live graph.** **[my analysis / proposal]**
4. Honest limit to say in the review: we don't replace Turborepo's output cache or remote cache. Storing outputs by fingerprint (a constructive trace) is possible future work. **[proposal]**

---

## Part 4: Final verification, Phase 1 (every earlier claim rechecked against the page itself)

| Claim | Status | Fix |
|---|---|---|
| GitHub: 100 MiB block, 50 MiB warning, 25 MiB browser, < 1 GB / < 5 GB | Verified (quotes on the pages) | — |
| Git LFS free 10 GiB storage + 10 GiB bandwidth | Verified. Bandwidth is per month; storage is not described as monthly | — |
| AUP §9 "Excessive Bandwidth Use" | Verified, section 9 | — |
| Dependency graph = "summary of the manifest and lock files" | Verified | "Supply chain security" was only in the URL path → reworded |
| npm recommended file = `package-lock.json` | Verified (table column) | — |
| Vite "is a build tool …"; Vite 8 = Rolldown | Verified. Vite 8.0 released 12 Mar 2026 | — |
| pnpm "no cache" | **Wrong** | Fixed in 2.4 (`pnpm pipeline` caches) |
| pnpm "since 11.25 …" | **Not found** on the pages | Removed |
| State of JS "pnpm and Nx headline" | Weak | Replaced with the page quote and counts (2.1) |
| Turborepo ported Go → Rust | Port verified; finishing version not found | Reworded (2.2) |
| Critical-path gain "2–8%" | **Wrong arithmetic** | 1.4–8.1% (Part 3, row 4) |
| `server.py:36` (404), `:79` (`jobs=8`) | Verified in our code | — |
| Paper p. 26 and p. 33 | Verified in the PDF text | — |
| All Turborepo doc facts in 2.2 | Verified on turborepo.dev | `--force` docs conflict: "will overwrite existing task caches" (run page) vs "disables **reading** the cache, **not writing**" (caching page) |

---

## Part 5: Final verification, Phase 2: what happens inside `turbo run build`, end to end

Source: the Turborepo source code (`github.com/vercel/turborepo`, branch main, read 2026-11-28) + turborepo.dev docs.
Each stage shows the matching part of our engine.

| Stage | What Turborepo does | Source (crate / file) | Ours |
|---|---|---|---|
| 1. Find packages | Package manager from root `package.json` `"packageManager"` (or the lockfile). npm/yarn/bun: package list from root `package.json` `"workspaces"`; pnpm: `pnpm-workspace.yaml`. Error if none: "package.json: no workspaces found. Turborepo requires npm workspaces…" | `turborepo-repository/src/package_manager/mod.rs`, `discovery.rs` | Read build.ninja (CMake wrote it) |
| 2. Package graph | petgraph `Graph`, with a root node. An internal dependency = a `dependencies`/`devDependencies` entry naming a workspace package (`workspace:` or a matching version). **Package cycles are allowed** | `turborepo-repository/src/package_graph/builder.rs`, `dep_splitter.rs` | — (C has no packages) |
| 3. Task graph | For each package × task in `turbo.json`; `^build` → an edge to `build` in each direct dependency package. Cycle check with Tarjan SCC: "Cyclic dependency detected". A task may not depend on a `persistent` task | `turborepo-engine/src/builder.rs`, `validate_engine.rs`; `turborepo-graph-utils/src/lib.rs` | `_Graph`, graphlib cycle check (`engine.py:48-91`) |
| 4. Hash | Each file → SHA-1 git blob hash ("blob <len>\0" + bytes, same as `git hash-object`). Task hash = **xxHash64** over a Cap'n Proto message of: global hash, **hashes of the tasks it depends on**, file hashes, external dependencies, task, outputs, env vars, args… | `turborepo-scm/src/crlf.rs`, `hash_object.rs`; `turborepo-hash/src/traits.rs` (`xxh64(buf, 0)`); `turborepo-task-hash/src/lib.rs` | Time + size → SHA-256 per file; fingerprint = SHA-256 of command + input shas (`engine.py:215-236`) |
| 5. Cache lookup | Local cache `.turbo/cache/<hash>.tar.zst` + `<hash>-meta.json` (+ a manifest). If the outputs on disk still match, nothing is extracted; otherwise unpack the archive. Remote cache optional | `turborepo-cache/src/fs.rs`; `turborepo-run-cache/src/lib.rs` | SQLite `fp` row equal + outputs exist → skip |
| 6. Hit → no process | On a hit it returns `CacheHit` **before** spawning; logs replayed | `turborepo-task-executor/src/exec.rs` | `skipped`, no process (`engine.py:293-297`) |
| 7. Schedule | A task is sent "only once all of their dependencies have been processed"; `Semaphore::new(concurrency)`, default 10. **No priority** | `turborepo-graph-utils/src/walker.rs`; `turborepo-engine/src/execute.rs` | Max-heap by critical path, 8 threads (`engine.py:276-303`) |
| 8. Run | Child process: `<package manager> run <script>` (`prefix: ["run", name]`), working directory = package folder, stdout/stderr piped. **Tested on Windows** (T9 error text): turbo ran `node.exe …\npm\bin\npm-cli.js run build`, and npm ran the script with `cmd.exe /d /s /c` | `turborepo-repository/src/native_tasks.rs`; `turborepo-task-executor/src/command.rs`; `turborepo-process` | `subprocess.run(cmd, cwd=bdir)` (`engine.py:268`) |
| 9. Save | Outputs cached **only after exit code 0** (`should_save_outputs_after_execute`) | `exec.rs` | Fingerprint saved only after exit code 0 (`save`) |
| 10. Failure | Default `--continue=never`: stop scheduling **and stop running tasks**; turbo exits with "the highest exit code" | `execute.rs`; [run docs](https://turborepo.dev/docs/reference/run) | Stop scheduling; running tasks finish and are saved |
| 11. Report | Stream output by default (`ui: "stream"`, or `tui`); `--summarize` JSON in `.turbo/runs`; `--graph` | run + configuration docs | Live WebSocket events + summary |
| Extra | A **daemon** exists in the source ("watches files and pre-computes data to speed up turbo's execution", `turborepo-daemon/src/lib.rs`). **Correction (Phase 6 check, 2026-11-29):** `turbo run --help` in 2.11.13 says "The daemon is no longer used for `turbo run`". So it does **not** speed up our benchmark runs | `turborepo-daemon/src/lib.rs`; `turbo run --help` | None (the engine lives inside the server process, RCA step 4) |

### Key lessons for our JS version **[my analysis]**
1. **Task hash includes the dependencies' hashes.** A change in `utils` changes `ui`'s hash. We must do the same: our JS fingerprint must include the fingerprints of the tasks it depends on. Without that, `ui` would be wrongly skipped after `utils` changes.
2. **Inputs = files in the package folder.** Turborepo uses git-tracked files; we skip `node_modules`, `dist` and `.turbo` ourselves.
3. **`npm run <script>` in the package folder.** Matches our plan. On Windows we need `npm.cmd` (tested in Session 16).
4. **Failure policy differs.** Turborepo kills running tasks; ours lets them finish. Keep ours and explain why: finished work is saved.
5. **What we can't match today:** output cache/restore, remote cache. Say so honestly. (The daemon was listed here before; removed, since `turbo run` no longer uses it.)

### Not confirmed in Phase 2 (files not read, or only summarised). Status after the Phase 3 tests:
- Which `package.json` fields create package edges: `dependencies` **confirmed** (T3). `devDependencies`: still not tested.
- A task whose package has no such script: **confirmed** in the graph but not run (T10).
- Local-then-remote lookup order: still open (remote cache not used).
- Where the `<package>:<task>:` log prefix is added: still open (not needed).
- npm needs `"packageManager"` in the root `package.json`: **confirmed** (T2 error).

---

## Part 6: Phase 3, hands-on tests on this laptop: ✅ done 2026-11-28. Results in `TURBOREPO_BUILDING.md` §3.3–3.6
The test list as planned:
1. Install: `npx create-turbo` (or a hand-made 3-package npm workspace: utils → ui → web, each with `vite build`). Check that Turborepo runs on Windows and whether `"packageManager"` is required.
2. `turbo run build --concurrency=8 --summarize`: see the task graph, timings, hashes.
3. Run again → expect "cache hit, replaying logs".
4. Touch a file only → expect a cache hit (tests Part 3, row 8).
5. Change one file in `utils` → expect utils, ui and web to rerun (tests lesson 1).
6. Delete `dist`, run again → expect a restore from the cache, no process.
7. Make a cycle in `turbo.json` → record the exact error text.
8. Make one task fail → see whether running tasks are cancelled.
9. Time one `vite build`; build twice and compare `dist` hashes (is Vite output byte-identical?).

## Still not verified
- Nx default parallelism and scheduling order (not needed for our comparison).
- Turborepo crash behaviour (the cache is written with temp file + rename, `fs.rs`; behaviour after a kill not tested).
- `devDependencies` as package edges; local-then-remote cache order (see Part 5 list).
