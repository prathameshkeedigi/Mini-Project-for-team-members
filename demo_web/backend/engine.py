"""Our build engine: the best combination from the root cause analysis (timing_study, steps 2-6).

  parser     Build_ninja_proof/tools/ninja_parse.py (proven 20/20, not modified) + an in-memory parse cache
  DAG        producer table + graphlib (cycle check), critical-path priority (Ninja's weights), 8 jobs
  rebuilder  hybrid verifying trace: stat every file; read + SHA-256 only when mtime/size changed.
             fingerprint = SHA-256(command + every input + headers from gcc's .d file); skip when unchanged
             and all outputs exist
  store      SQLite, WAL + synchronous=NORMAL, one commit per finished task
It runs inside the web server process (no Python start-up per build).
"""
import hashlib, heapq, json, os, re, sqlite3, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from graphlib import TopologicalSorter, CycleError

TOOLS = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "Build_ninja_proof", "tools"))
sys.path.insert(0, TOOLS)
from ninja_parse import Parser, canon, NinjaError   # noqa: E402


class EngineError(Exception):
    pass


_CWD_LOCK = threading.Lock()       # the parser reads files relative to the working folder: parse one at a time


class _RecordingParser(Parser):
    """Same parser; also remembers every manifest file it read (build.ninja + include/subninja), for the cache."""

    def __init__(self):
        super().__init__()
        self.files = []

    def parse_file(self, path, scope):
        self.files.append(path)
        return super().parse_file(path, scope)


def _sha_file(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _ms(a, b):
    return round((b - a) * 1000, 3)


class _Graph:
    """Everything that depends only on the manifest (cached while the manifest files are unchanged)."""

    def __init__(self, p):
        self.edges = p.edges
        producer = {}
        for i, e in enumerate(self.edges):
            for o in e.all_outputs():
                k = canon(o)
                if k in producer:
                    raise EngineError(f"multiple rules generate {o}")
                producer[k] = i
        self.producer = producer
        # dependencies through any input kind (order-only too: it must be built first)
        self.deps = [sorted({producer[canon(x)] for x in e.all_inputs() if canon(x) in producer})
                     for e in self.edges]
        if p.defaults:
            roots = [producer[d] for d in p.defaults if d in producer]
        else:                                             # Ninja: no default -> every output nobody uses
            used = {d for ds in self.deps for d in ds}
            roots = [i for i in range(len(self.edges)) if i not in used]
        reach, stack = set(), list(roots)
        while stack:
            i = stack.pop()
            if i not in reach:
                reach.add(i)
                stack.extend(self.deps[i])
        self.reach = reach
        try:
            self.order = list(TopologicalSorter({i: self.deps[i] for i in reach}).static_order())
        except CycleError as ex:
            names = [canon(self.edges[i].outs[0]) for i in ex.args[1]]
            raise EngineError(f"dependency cycle: {' -> '.join(names)}")
        users = {i: [] for i in reach}
        for i in reach:
            for j in self.deps[i]:
                users[j].append(i)
        self.weight = {}                                  # longest chain from the task to a target
        for i in reversed(self.order):
            self.weight[i] = (0 if self.edges[i].is_phony() else 1) + max((self.weight[u] for u in users[i]), default=0)
        self.tid = {i: canon(self.edges[i].outs[0]) for i in reach}
        self.cmd = {i: self.edges[i].command() for i in reach if not self.edges[i].is_phony()}
        self.depfile = {i: self.edges[i].var("depfile") for i in self.cmd}
        self._view = None

    def real_deps(self, i):
        """Dependencies of task i with phony targets looked through (for the picture)."""
        out = set()
        for d in self.deps[i]:
            if self.edges[d].is_phony():
                out |= self.real_deps(d)
            else:
                out.add(d)
        return out

    def view(self):
        if self._view is None:
            real = [i for i in self.order if not self.edges[i].is_phony()]
            rd = {i: self.real_deps(i) for i in real}
            layer = {}
            for i in real:                                # self.order is topological: deps come first
                layer[i] = max((layer[d] + 1 for d in rd[i]), default=0)
            tasks = [{"id": self.tid[i], "label": os.path.basename(self.tid[i]), "layer": layer[i],
                      "kind": _kind(self.tid[i]), "command": self.cmd[i],
                      "inputs": self.edges[i].ins + self.edges[i].implicit_ins,
                      "order_only": self.edges[i].order_only, "weight": self.weight[i]} for i in real]
            edges = [{"from": self.tid[d], "to": self.tid[i]} for i in real for d in sorted(rd[i])]
            self._view = {"tasks": tasks, "edges": edges}
        return self._view


def _kind(path):
    p = path.lower()
    for ext, k in ((".obj", "compile"), (".o", "compile"), (".a", "library"), (".lib", "library"),
                   (".dll", "library"), (".exe", "program")):
        if p.endswith(ext):
            return k
    return "other"


class Engine:
    DB_NAME = ".demo_engine.sqlite"

    def __init__(self):
        self._cache = {}                                  # build folder -> (manifest hashes, _Graph)
        self._lock = threading.Lock()

    # ------------------------------------------------------------ parse (+ cache)
    def _graph(self, bdir):
        """Returns (graph, cache_hit, parse_ms). bdir must be absolute."""
        a = time.perf_counter()
        hit = self._cache.get(bdir)
        if hit:
            try:
                if all(_sha_file(os.path.join(bdir, f)) == h for f, h in hit[0].items()):
                    return hit[1], True, _ms(a, time.perf_counter())
            except OSError:
                pass
        p = _RecordingParser()
        with _CWD_LOCK:
            old = os.getcwd()
            try:
                os.chdir(bdir)
                p.parse_file("build.ninja", p.root)
            except NinjaError as ex:
                raise EngineError(str(ex))
            except OSError as ex:
                raise EngineError(f"cannot read manifest: {ex}")
            finally:
                os.chdir(old)
        g = _Graph(p)
        self._cache[bdir] = ({f: _sha_file(os.path.join(bdir, f)) for f in p.files}, g)
        return g, False, _ms(a, time.perf_counter())

    def load_graph(self, bdir):
        g, hit, ms = self._graph(os.path.abspath(bdir))
        return {**g.view(), "parse_cache_hit": hit, "parse_ms": ms}

    # ------------------------------------------------------------ clean
    def clean(self, bdir):
        bdir = os.path.abspath(bdir)
        g, _, _ = self._graph(bdir)
        removed = 0
        for i, e in enumerate(g.edges):
            if e.is_phony() or e.var("generator"):        # as Ninja's -t clean: keep build.ninja & co.
                continue
            for o in e.all_outputs():
                if os.path.isfile(os.path.join(bdir, o)):
                    os.remove(os.path.join(bdir, o))
                    removed += 1
            d = g.depfile.get(i) if i in g.depfile else e.var("depfile")
            if d and os.path.isfile(os.path.join(bdir, d)):
                os.remove(os.path.join(bdir, d))
        return removed

    # ------------------------------------------------------------ build
    def build(self, bdir, jobs=8, on_event=None):
        if not self._lock.acquire(blocking=False):
            raise EngineError("a build is already running")
        try:
            return self._build(os.path.abspath(bdir), jobs, on_event or (lambda ev: None))
        finally:
            self._lock.release()

    def _build(self, bdir, jobs, emit):
        t0 = time.perf_counter()
        g, cache_hit, parse_ms = self._graph(bdir)
        edges, reach = g.edges, g.reach
        J = lambda p: os.path.join(bdir, p)              # never os.chdir: the server shares one process
        for i in reach:                                   # Ninja's check: input missing and nobody builds it
            for x in edges[i].all_inputs():
                if canon(x) not in g.producer and not os.path.exists(J(x)):
                    raise EngineError(f"'{x}' missing and no known rule to make it")
        ts = TopologicalSorter()
        for i in reach:
            ts.add(i, *g.deps[i])
        ts.prepare()

        db = sqlite3.connect(J(self.DB_NAME), check_same_thread=False)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
        db.execute("CREATE TABLE IF NOT EXISTS fp (task TEXT PRIMARY KEY, fingerprint TEXT, headers TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, mtime_ns INTEGER, size INTEGER, sha TEXT)")
        stored = {k: (f, json.loads(h)) for k, f, h in db.execute("SELECT task, fingerprint, headers FROM fp")}
        known = {p: (m, s, h) for p, m, s, h in db.execute("SELECT path, mtime_ns, size, sha FROM files")}
        memo, new_known = {}, {}

        def token(path):                                  # hybrid: stat, hash only when time/size changed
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

        def fingerprint(i, headers):
            e = edges[i]
            h = hashlib.sha256(g.cmd[i].encode())
            for path in sorted(set(e.ins + e.implicit_ins) | set(headers)):   # order-only excluded (as Ninja)
                h.update(path.encode() + b"\0" + token(path).encode())
            return h.hexdigest()

        def read_depfile(i):
            d = g.depfile.get(i)
            if not d or not os.path.exists(J(d)):
                return []
            text = open(J(d), encoding="utf-8", errors="replace").read().replace("\\\r\n", " ").replace("\\\n", " ")
            rest = text.split(": ", 1)[1] if ": " in text else ""
            return [x.replace("\\ ", " ") for x in re.split(r"(?<!\\)\s+", rest.strip()) if x]

        def forget_outputs(i):
            for o in edges[i].all_outputs():
                memo.pop(o, None)

        def save(i, headers):
            db.execute("INSERT OR REPLACE INTO fp VALUES (?, ?, ?)", (g.tid[i], fingerprint(i, headers), json.dumps(headers)))
            if new_known:
                db.executemany("INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?)", [(p, *v) for p, v in new_known.items()])
                new_known.clear()
            db.commit()

        def run(i):
            e = edges[i]
            for o in e.all_outputs():
                dn = os.path.dirname(o)
                if dn:
                    os.makedirs(J(dn), exist_ok=True)
            rsp = e.var("rspfile")
            if rsp:
                with open(J(rsp), "w", encoding="utf-8", newline="\n") as f:
                    f.write(e.var("rspfile_content"))
            s = time.perf_counter()
            r = subprocess.run(g.cmd[i], cwd=bdir, capture_output=True, text=True, errors="replace")
            return r.returncode, r.stdout + r.stderr, s, time.perf_counter()

        n_real = sum(1 for i in reach if not edges[i].is_phony())
        emit({"type": "build_start", "tasks": n_real, "jobs": jobs})
        ran = skipped = 0
        failed = None
        t_check = 0.0
        ready, running, seq = [], {}, 0
        a = time.perf_counter()
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            while ts.is_active() and failed is None:
                for i in ts.get_ready():
                    seq += 1
                    heapq.heappush(ready, (-g.weight[i], seq, i))
                while ready and len(running) < jobs:
                    i = heapq.heappop(ready)[2]
                    if edges[i].is_phony():
                        ts.done(i)
                        continue
                    c = time.perf_counter()
                    old = stored.get(g.tid[i])
                    up_to_date = (old is not None and all(os.path.exists(J(o)) for o in edges[i].all_outputs())
                                  and fingerprint(i, old[1]) == old[0])
                    t_check += time.perf_counter() - c
                    if up_to_date:
                        skipped += 1
                        emit({"type": "task", "id": g.tid[i], "state": "skipped"})
                        ts.done(i)
                        continue
                    forget_outputs(i)
                    emit({"type": "task", "id": g.tid[i], "state": "running"})
                    running[pool.submit(run, i)] = i
                if not running:
                    continue
                finished, _ = wait(running, return_when=FIRST_COMPLETED)
                for f in finished:
                    i = running.pop(f)
                    rc, out, s, e_ = f.result()
                    forget_outputs(i)
                    if rc:
                        if failed is None:
                            failed = {"id": g.tid[i], "code": rc, "command": g.cmd[i], "output": out[-4000:]}
                        emit({"type": "task", "id": g.tid[i], "state": "failed", "ms": _ms(s, e_), "output": out[-4000:]})
                        continue
                    ran += 1
                    save(i, read_depfile(i))
                    emit({"type": "task", "id": g.tid[i], "state": "ran", "ms": _ms(s, e_)})
                    ts.done(i)
            for f in wait(running).done:                  # after a failure: let running tasks finish
                i = running[f]
                rc, out, s, e_ = f.result()
                forget_outputs(i)
                if rc:
                    emit({"type": "task", "id": g.tid[i], "state": "failed", "ms": _ms(s, e_), "output": out[-4000:]})
                else:
                    ran += 1
                    save(i, read_depfile(i))
                    emit({"type": "task", "id": g.tid[i], "state": "ran", "ms": _ms(s, e_)})
        db.close()
        run_ms = _ms(a, time.perf_counter())
        summary = {"ok": failed is None, "failed": failed, "tasks": n_real, "ran": ran, "skipped": skipped,
                   "jobs": jobs, "parse_cache_hit": cache_hit,
                   "ms": {"parse": parse_ms, "check": round(t_check * 1000, 3), "run": run_ms,
                          "total": _ms(t0, time.perf_counter())}}
        emit({"type": "build_end", "summary": summary})
        return summary
