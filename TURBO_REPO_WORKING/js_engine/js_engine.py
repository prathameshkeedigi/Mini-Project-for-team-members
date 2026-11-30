"""Our build engine for JS monorepos (npm workspaces + turbo.json), the JS version of demo_web/backend/engine.py.

  E1 reader     root package.json "workspaces" -> packages; turbo.json tasks.<name> (dependsOn "^<name>", outputs)
                graph node = "<package>#<task>"; edges from dependencies / devDependencies / optionalDependencies
                that name a workspace package. A package without the script stays as a node with no command.
  E2 scheduler  same as the C engine: critical-path max-heap, thread pool (8 jobs), wait(FIRST_COMPLETED);
                on a failure no new task starts, running tasks finish and are saved. Each task = `npm run <task>`
                in the package folder, started as `node npm-cli.js run <task>` (npm found once; see resolve_npm).
  E3 rebuilder  hybrid file check (stat; SHA-256 only when mtime/size changed). fingerprint = SHA-256 of the task
                definition, the script, every input file (package folder minus node_modules/.turbo/.git/outputs,
                plus the root lockfile) AND the fingerprints of the tasks it depends on. Skip when the fingerprint
                equals the latest saved one and every output file recorded then still exists.
  store         SQLite, WAL + synchronous=NORMAL, one commit per finished task; several fingerprints per task.
Design and tests: TURBO_REPO_WORKING/TURBOREPO_BUILDING.md, Phase 5.
"""
import fnmatch, functools, glob, hashlib, heapq, json, os, shutil, sqlite3, subprocess, threading, time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from graphlib import TopologicalSorter, CycleError

SKIP_DIRS = {"node_modules", ".turbo", ".git"}
DEP_FIELDS = ("dependencies", "devDependencies", "optionalDependencies")
LOCKFILE = "package-lock.json"


class EngineError(Exception):
    pass


def _ms(a, b):
    return round((b - a) * 1000, 3)


def _sha_file(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _load_json(path, what):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        raise EngineError(f"{what} not found: {path}")
    except (OSError, ValueError) as ex:
        raise EngineError(f"cannot read {what}: {ex}")


@functools.lru_cache(maxsize=None)
def resolve_npm():
    """Returns the command that starts npm, found ONCE per process.

    On Windows `npm.cmd` is a batch file that, on EVERY call, starts cmd.exe and an extra `node npm-prefix.js`
    before `node npm-cli.js` (read in C:\\Program Files\\nodejs\\npm.cmd). That costs ~385 ms per task (Phase 6.7).
    We do the same lookup once, then start `node npm-cli.js` directly, as Turborepo does (Phase 3, T9).
    """
    if os.name != "nt":
        return ("npm",)
    npm_cmd = shutil.which("npm.cmd")
    if not npm_cmd:
        raise EngineError("npm.cmd not found on PATH (is Node.js installed?)")
    here = os.path.dirname(npm_cmd)
    node = os.path.join(here, "node.exe")              # npm.cmd: NODE_EXE=%~dp0\node.exe, else "node"
    if not os.path.isfile(node):
        node = shutil.which("node") or "node"
    cli = os.path.join(here, "node_modules", "npm", "bin", "npm-cli.js")
    prefix_js = os.path.join(here, "node_modules", "npm", "bin", "npm-prefix.js")
    if os.path.isfile(prefix_js):                      # npm.cmd: prefer the npm-cli.js under `npm prefix -g`
        r = subprocess.run([node, prefix_js], capture_output=True, text=True, errors="replace")
        prefix = r.stdout.strip().splitlines()[-1] if r.returncode == 0 and r.stdout.strip() else ""
        alt = os.path.join(prefix, "node_modules", "npm", "bin", "npm-cli.js") if prefix else ""
        if alt and os.path.isfile(alt):
            cli = alt
    if not os.path.isfile(cli):
        raise EngineError(f"npm-cli.js not found next to {npm_cmd}")
    return (node, cli)


def npm_runner(pkg_dir, task):
    """Runs `npm run <task>` in the package folder. Returns (exit code, output)."""
    r = subprocess.run([*resolve_npm(), "run", task], cwd=pkg_dir, capture_output=True, text=True, errors="replace")
    return r.returncode, r.stdout + r.stderr


class _Graph:
    """The task graph of one repo for one task name (E1)."""

    def __init__(self, root, task):
        self.root, self.task = root, task
        rp = _load_json(os.path.join(root, "package.json"), "package.json")
        patterns = rp.get("workspaces")
        if isinstance(patterns, dict):
            patterns = patterns.get("packages")
        if not isinstance(patterns, list) or not patterns:
            raise EngineError("package.json: no workspaces found (npm workspaces are required)")
        self.pkgs = {}                                     # package name -> (folder relative to root, package.json)
        for pat in patterns:
            if pat.startswith("!"):
                raise EngineError(f"unsupported workspaces pattern '{pat}'")
            for d in sorted(glob.glob(os.path.join(root, pat))):
                if not os.path.isfile(os.path.join(d, "package.json")):
                    continue
                pj = _load_json(os.path.join(d, "package.json"), "package.json")
                name = pj.get("name")
                if not name:
                    raise EngineError(f"package without a name in {d}")
                rel = os.path.relpath(d, root).replace("\\", "/")
                if name in self.pkgs and self.pkgs[name][0] != rel:
                    raise EngineError(f"duplicate package name '{name}'")
                self.pkgs[name] = (rel, pj)

        tj = _load_json(os.path.join(root, "turbo.json"), "turbo.json")
        tdef = (tj.get("tasks") or {}).get(task)
        if not isinstance(tdef, dict):
            raise EngineError(f"task '{task}' is not defined in turbo.json")
        topo = False
        for entry in tdef.get("dependsOn", []):
            if entry == "^" + task:
                topo = True
            else:
                raise EngineError(f"unsupported dependsOn entry '{entry}' (only '^{task}' is supported)")
        self.outputs = list(tdef.get("outputs", []))
        for o in self.outputs:
            if o.startswith("!"):
                raise EngineError(f"unsupported outputs pattern '{o}'")
        self.tdef = json.dumps(tdef, sort_keys=True)

        self.ids = {name: f"{name}#{task}" for name in self.pkgs}
        self.deps = {}
        for name, (_, pj) in self.pkgs.items():
            ds = set()
            if topo:
                for field in DEP_FIELDS:
                    ds |= {d for d in (pj.get(field) or {}) if d in self.pkgs and d != name}
            self.deps[name] = sorted(ds)
        self.script = {n: ((pj.get("scripts") or {}).get(task) or "") for n, (_, pj) in self.pkgs.items()}
        try:
            self.order = list(TopologicalSorter(self.deps).static_order())
        except CycleError as ex:
            raise EngineError("dependency cycle: " + " -> ".join(self.ids[n] for n in ex.args[1]))
        users = {n: [] for n in self.pkgs}
        for n, ds in self.deps.items():
            for d in ds:
                users[d].append(n)
        self.weight = {}                                   # longest chain from the task to the end (C engine :87)
        for n in reversed(self.order):
            self.weight[n] = (1 if self.script[n] else 0) + max((self.weight[u] for u in users[n]), default=0)

    def has_cmd(self, n):
        return bool(self.script[n])

    def real_deps(self, n):
        """Dependencies with script-less packages looked through (for the picture)."""
        out = set()
        for d in self.deps[n]:
            out |= self.real_deps(d) if not self.has_cmd(d) else {d}
        return out

    def view(self):
        real = [n for n in self.order if self.has_cmd(n)]
        rd = {n: self.real_deps(n) for n in real}
        layer = {}
        for n in real:
            layer[n] = max((layer[d] + 1 for d in rd[n]), default=0)
        tasks = [{"id": self.ids[n], "label": n, "layer": layer[n], "kind": "package",
                  "command": f"npm run {self.task}", "script": self.script[n], "folder": self.pkgs[n][0],
                  "weight": self.weight[n]} for n in real]
        edges = [{"from": self.ids[d], "to": self.ids[n]} for n in real for d in sorted(rd[n])]
        return {"tasks": tasks, "edges": edges}


class JsEngine:
    DB_NAME = ".js_engine.sqlite"

    def __init__(self):
        self._lock = threading.Lock()

    def load_graph(self, root, task="build"):
        return _Graph(os.path.abspath(root), task).view()

    def build(self, root, task="build", jobs=8, on_event=None, runner=None):
        if not self._lock.acquire(blocking=False):
            raise EngineError("a build is already running")
        try:
            return self._build(os.path.abspath(root), task, jobs, on_event or (lambda ev: None), runner or npm_runner)
        finally:
            self._lock.release()

    def _build(self, root, task, jobs, emit, runner):
        t0 = time.perf_counter()
        g = _Graph(root, task)
        read_ms = _ms(t0, time.perf_counter())
        J = lambda p: os.path.join(root, p)
        ts = TopologicalSorter(g.deps)
        ts.prepare()

        db = sqlite3.connect(J(self.DB_NAME), check_same_thread=False)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
        db.execute("CREATE TABLE IF NOT EXISTS fp (task TEXT, fingerprint TEXT, outputs TEXT, saved_at INTEGER, "
                   "PRIMARY KEY (task, fingerprint))")
        db.execute("CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, mtime_ns INTEGER, size INTEGER, sha TEXT)")
        latest = {t: (f, json.loads(o)) for t, f, o in db.execute(
            "SELECT task, fingerprint, outputs FROM fp AS a WHERE saved_at = "
            "(SELECT MAX(saved_at) FROM fp AS b WHERE b.task = a.task)")}
        known = {p: (m, s, h) for p, m, s, h in db.execute("SELECT path, mtime_ns, size, sha FROM files")}
        memo, new_known, cur_fp = {}, {}, {}

        def token(path):                                   # hybrid: stat, hash only when time/size changed
            if path in memo:
                return memo[path]
            try:
                st = os.stat(J(path))
                k = known.get(path)
                if k and k[0] == st.st_mtime_ns and k[1] == st.st_size:
                    memo[path] = k[2]
                else:
                    h = _sha_file(J(path))
                    known[path] = new_known[path] = (st.st_mtime_ns, st.st_size, h)
                    memo[path] = h
            except OSError:
                memo[path] = "MISSING"
            return memo[path]

        def walk(n, want_outputs):
            """Repo-relative files of package n: inputs (want_outputs=False) or output files (True)."""
            base = g.pkgs[n][0]
            res = []
            for dirpath, dirnames, filenames in os.walk(J(base)):
                dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
                for fn in filenames:
                    rel_pkg = os.path.relpath(os.path.join(dirpath, fn), J(base)).replace("\\", "/")
                    is_out = any(fnmatch.fnmatchcase(rel_pkg, o) for o in g.outputs)
                    if is_out == want_outputs:
                        res.append(f"{base}/{rel_pkg}")
            return sorted(res)

        def fingerprint(n):
            h = hashlib.sha256(b"def\0" + g.tdef.encode() + b"\0script\0" + g.script[n].encode())
            for path in walk(n, False) + ([LOCKFILE] if os.path.exists(J(LOCKFILE)) else []):
                h.update(b"\0" + path.encode() + b"\0" + token(path).encode())
            for d in g.deps[n]:                            # a change in a dependency changes this task too
                h.update(b"\0dep\0" + g.ids[d].encode() + b"\0" + cur_fp[d].encode())
            return h.hexdigest()

        def save(n):
            outs = walk(n, True)
            db.execute("INSERT OR REPLACE INTO fp VALUES (?, ?, ?, ?)", (g.ids[n], cur_fp[n], json.dumps(outs),
                                                                        time.time_ns()))
            if new_known:
                db.executemany("INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?)", [(p, *v) for p, v in new_known.items()])
                new_known.clear()
            db.commit()

        def run(n):
            s = time.perf_counter()
            rc, out = runner(J(g.pkgs[n][0]), task)
            return rc, out, s, time.perf_counter()

        n_real = sum(1 for n in g.pkgs if g.has_cmd(n))
        emit({"type": "build_start", "tasks": n_real, "jobs": jobs})
        ran = skipped = 0
        failed = None
        t_check = 0.0
        ready, running, seq = [], {}, 0
        a = time.perf_counter()
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            while ts.is_active() and failed is None:
                for n in ts.get_ready():
                    seq += 1
                    heapq.heappush(ready, (-g.weight[n], seq, n))
                while ready and len(running) < jobs:
                    n = heapq.heappop(ready)[2]
                    c = time.perf_counter()
                    cur_fp[n] = fingerprint(n)
                    t_check += time.perf_counter() - c
                    if not g.has_cmd(n):                   # no script: nothing to run, order passes through
                        ts.done(n)
                        continue
                    old = latest.get(g.ids[n])
                    if old and old[0] == cur_fp[n] and all(os.path.exists(J(o)) for o in old[1]):
                        skipped += 1
                        emit({"type": "task", "id": g.ids[n], "state": "skipped"})
                        ts.done(n)
                        continue
                    emit({"type": "task", "id": g.ids[n], "state": "running"})
                    running[pool.submit(run, n)] = n
                if not running:
                    continue
                finished, _ = wait(running, return_when=FIRST_COMPLETED)
                for f in finished:
                    n = running.pop(f)
                    rc, out, s, e_ = f.result()
                    if rc:
                        if failed is None:
                            failed = {"id": g.ids[n], "code": rc, "command": f"npm run {task}", "output": out[-4000:]}
                        emit({"type": "task", "id": g.ids[n], "state": "failed", "ms": _ms(s, e_), "output": out[-4000:]})
                        continue
                    ran += 1
                    save(n)
                    emit({"type": "task", "id": g.ids[n], "state": "ran", "ms": _ms(s, e_)})
                    ts.done(n)
            for f in wait(running).done:                   # after a failure: let running tasks finish
                n = running[f]
                rc, out, s, e_ = f.result()
                if rc:
                    emit({"type": "task", "id": g.ids[n], "state": "failed", "ms": _ms(s, e_), "output": out[-4000:]})
                else:
                    ran += 1
                    save(n)
                    emit({"type": "task", "id": g.ids[n], "state": "ran", "ms": _ms(s, e_)})
        db.close()
        summary = {"ok": failed is None, "failed": failed, "tasks": n_real, "ran": ran, "skipped": skipped,
                   "jobs": jobs, "ms": {"read": read_ms, "check": round(t_check * 1000, 3),
                                        "run": _ms(a, time.perf_counter()), "total": _ms(t0, time.perf_counter())}}
        emit({"type": "build_end", "summary": summary})
        return summary
