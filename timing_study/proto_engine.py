"""MEASUREMENT PROTOTYPE of our engine (not the final code).

It joins the pieces we already decided, so each phase can be timed:
  E1  our parser (Build_ninja_proof/tools/ninja_parse.py, proven 20/20) + graphlib
  E2  ThreadPoolExecutor + subprocess, N tasks at once, stop after the first failure
  E3  rebuilder (verifying trace) stored in SQLite; a task is skipped when its fingerprint is unchanged
      and its outputs exist. The fingerprint covers the command + every input + headers from gcc's .d file.

Usage:  python proto_engine.py <build folder> -j N [options]
  --rebuilder sha     (default) SHA-256 of every input file's CONTENT, every build
              mtime   the file's modification time + size only (a timestamp trace, like Ninja; never reads files)
              hybrid  stat first; read + SHA-256 a file only if its mtime/size changed since it was last hashed
  --commit    task    (default) one SQLite commit after every successful task
              batch   one commit every 10 successful tasks (and at the end)
              end     one commit at the end of the build
              wal     WAL journal + synchronous=NORMAL, one commit per task
  --priority  fifo    (default) ready tasks start in the order they became ready
              critical  longest remaining chain first (Ninja's rule: weight 1 per real task)
  --db NAME           SQLite file name (default .proto_engine.sqlite)
  --adopt             do not run anything: record fingerprints for tasks whose outputs exist (experiment helper)
  --durations FILE    write every task's start/end time and dependencies (for the scheduler analysis)
The defaults are exactly the configuration measured in results/SUMMARY.md.
The last line printed is a JSON object with the time of every phase (milliseconds).
"""
import time
T_START = time.perf_counter()                      # first line of our code (interpreter already started)

import hashlib, heapq, json, os, re, sqlite3, subprocess, sys
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from graphlib import TopologicalSorter, CycleError

TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "Build_ninja_proof", "tools")
sys.path.insert(0, os.path.abspath(TOOLS))
from ninja_parse import Parser, canon, NinjaError   # noqa: E402

T_IMPORTS = time.perf_counter()
ms = lambda a, b: round((b - a) * 1000, 3)
BATCH = 10


def build(bdir, jobs, rebuilder="sha", commit="task", priority="fifo", db_name=".proto_engine.sqlite",
          adopt=False, durations=None, t_start=None):
    t0 = t_start if t_start is not None else time.perf_counter()
    old_cwd = os.getcwd()
    os.chdir(bdir)
    try:
        return _build(jobs, rebuilder, commit, priority, db_name, adopt, durations, t0)
    finally:
        os.chdir(old_cwd)


def _build(jobs, rebuilder, commit, priority, db_name, adopt, durations, t0):
    t = {}
    # ---------------- E1a: parse build.ninja (+ rules.ninja via include)
    a = time.perf_counter()
    p = Parser()
    p.parse_file("build.ninja", p.root)
    edges = p.edges
    t["parse"] = ms(a, time.perf_counter())

    # ---------------- E1b: DAG = producer table, deps, reachable set, missing-input check, graphlib + cycle check
    a = time.perf_counter()
    producer = {}
    for i, e in enumerate(edges):
        for o in e.all_outputs():
            k = canon(o)
            if k in producer:
                raise NinjaError(f"multiple rules generate {o}")
            producer[k] = i
    deps = [{producer[canon(x)] for x in e.all_inputs() if canon(x) in producer} for e in edges]
    reach, stack = set(), [producer[d] for d in p.defaults if d in producer]
    while stack:
        i = stack.pop()
        if i not in reach:
            reach.add(i)
            stack.extend(deps[i])
    t["dag_build"] = ms(a, time.perf_counter())
    a = time.perf_counter()
    for i in reach:                                   # same check as Ninja: input missing and nobody makes it
        for x in edges[i].all_inputs():
            if canon(x) not in producer and not os.path.exists(x):
                raise NinjaError(f"'{x}' missing and no known rule to make it")
    t["dag_missing_input_check"] = ms(a, time.perf_counter())
    a = time.perf_counter()
    ts = TopologicalSorter()
    for i in reach:
        ts.add(i, *deps[i])
    try:
        ts.prepare()                                  # graphlib's cycle check (DFS) happens here
    except CycleError as ex:
        raise NinjaError(f"dependency cycle: {ex.args[1]}")
    t["dag_graphlib_prepare"] = ms(a, time.perf_counter())

    weight = {}
    if priority == "critical":                        # longest chain from the task to a target (Ninja's weights)
        a = time.perf_counter()
        users = {i: [] for i in reach}
        for i in reach:
            for j in deps[i]:
                users[j].append(i)
        order = list(TopologicalSorter({i: deps[i] for i in reach}).static_order())
        for i in reversed(order):
            weight[i] = (0 if edges[i].is_phony() else 1) + max((weight[u] for u in users[i]), default=0)
        t["critical_path_weights"] = ms(a, time.perf_counter())

    # ---------------- expand every command once (variables filled in)
    a = time.perf_counter()
    cmd = {i: edges[i].command() for i in reach if not edges[i].is_phony()}
    depfile = {i: edges[i].var("depfile") for i in cmd}
    t["expand_commands"] = ms(a, time.perf_counter())

    # ---------------- E3: open SQLite, load the stored traces in one query per table
    a = time.perf_counter()
    db = sqlite3.connect(db_name)
    if commit == "wal":
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
    db.execute("CREATE TABLE IF NOT EXISTS fp (task TEXT PRIMARY KEY, fingerprint TEXT, headers TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, mtime_ns INTEGER, size INTEGER, sha TEXT)")
    stored = {k: (f, json.loads(h)) for k, f, h in db.execute("SELECT task, fingerprint, headers FROM fp")}
    known = {}
    if rebuilder == "hybrid":
        known = {pth: (m, s, h) for pth, m, s, h in db.execute("SELECT path, mtime_ns, size, sha FROM files")}
    t["db_open_load"] = ms(a, time.perf_counter())

    memo = {}                                         # one answer per file per build
    new_known = {}                                    # hybrid: hashes computed in this build, saved with the next commit
    stats = {"files_stat": 0, "files_read_hashed": 0, "bytes_hashed": 0}

    def file_token(path):
        if path in memo:
            return memo[path]
        try:
            if rebuilder in ("mtime", "hybrid"):
                st = os.stat(path)
                stats["files_stat"] += 1
                if rebuilder == "mtime":
                    memo[path] = f"{st.st_mtime_ns}:{st.st_size}"
                    return memo[path]
                k = known.get(path)
                if k and k[0] == st.st_mtime_ns and k[1] == st.st_size:
                    memo[path] = k[2]
                    return memo[path]
            with open(path, "rb") as f:
                data = f.read()
            stats["files_read_hashed"] += 1
            stats["bytes_hashed"] += len(data)
            h = hashlib.sha256(data).hexdigest()
            if rebuilder == "hybrid":
                new_known[path] = (st.st_mtime_ns, st.st_size, h)
                known[path] = new_known[path]
            memo[path] = h
        except OSError:
            memo[path] = "MISSING"
        return memo[path]

    def fingerprint(i, headers):
        e = edges[i]
        h = hashlib.sha256(cmd[i].encode())
        for path in sorted(set(e.ins + e.implicit_ins) | set(headers)):   # order-only inputs excluded (as Ninja)
            h.update(path.encode() + b"\0" + file_token(path).encode())
        return h.hexdigest()

    def read_depfile(i):
        d = depfile.get(i)
        if not d or not os.path.exists(d):
            return []
        text = open(d, encoding="utf-8", errors="replace").read().replace("\\\r\n", " ").replace("\\\n", " ")
        rest = text.split(": ", 1)[1] if ": " in text else ""
        return [x.replace("\\ ", " ") for x in re.split(r"(?<!\\)\s+", rest.strip()) if x]

    def run(i):
        e = edges[i]
        for o in e.all_outputs():
            dn = os.path.dirname(o)
            if dn:
                os.makedirs(dn, exist_ok=True)
        rsp = e.var("rspfile")
        if rsp:
            with open(rsp, "w", encoding="utf-8", newline="\n") as f:
                f.write(e.var("rspfile_content"))
        s = time.perf_counter()
        r = subprocess.run(cmd[i], capture_output=True, text=True, errors="replace")
        return r.returncode, r.stdout + r.stderr, s, time.perf_counter()

    pending = [0]

    def save(i, headers):
        key = canon(edges[i].outs[0])
        db.execute("INSERT OR REPLACE INTO fp VALUES (?, ?, ?)", (key, fingerprint(i, headers), json.dumps(headers)))
        if new_known:
            db.executemany("INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?)",
                           [(pth, *v) for pth, v in new_known.items()])
            new_known.clear()
        pending[0] += 1
        if commit in ("task", "wal") or (commit == "batch" and pending[0] >= BATCH):
            db.commit()
            pending[0] = 0

    # ---------------- E2 + E3: schedule, check (skip or run), run, record
    t_check = t_record = t_cmd_sum = 0.0
    ran = skipped = phony = adopted = 0
    failed = None
    ready, running, timeline = [], {}, {}
    seq = 0
    a = time.perf_counter()

    def push(i):
        nonlocal seq
        seq += 1
        heapq.heappush(ready, (-weight.get(i, 0) if priority == "critical" else 0, seq, i))

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        while ts.is_active() and failed is None:
            for i in ts.get_ready():
                push(i)
            while ready and len(running) < jobs:
                i = heapq.heappop(ready)[2]
                if edges[i].is_phony():
                    phony += 1
                    ts.done(i)
                    continue
                if adopt:                             # experiment helper: record without running
                    if all(os.path.exists(o) for o in edges[i].all_outputs()):
                        save(i, read_depfile(i))
                        adopted += 1
                    ts.done(i)
                    continue
                c = time.perf_counter()
                key = canon(edges[i].outs[0])
                old = stored.get(key)
                up_to_date = (old is not None and all(os.path.exists(o) for o in edges[i].all_outputs())
                              and fingerprint(i, old[1]) == old[0])
                t_check += time.perf_counter() - c
                if up_to_date:
                    skipped += 1
                    ts.done(i)
                    continue
                for o in edges[i].all_outputs():      # its outputs will change: forget old answers
                    memo.pop(o, None)
                running[pool.submit(run, i)] = i
            if not running:
                continue                              # only skips/phony this round: ask graphlib again
            finished, _ = wait(running, return_when=FIRST_COMPLETED)
            for f in finished:
                i = running.pop(f)
                rc, out, s, e_ = f.result()
                t_cmd_sum += e_ - s
                timeline[i] = (round((s - a) * 1000, 3), round((e_ - a) * 1000, 3))
                if rc:
                    failed = (edges[i].outs[0], rc, out[-2000:])
                    continue
                ran += 1
                c = time.perf_counter()
                for o in edges[i].all_outputs():
                    memo.pop(o, None)
                save(i, read_depfile(i))
                t_record += time.perf_counter() - c
                ts.done(i)
        for f in wait(running).done:                  # after a failure: let running tasks finish
            f.result()
    c = time.perf_counter()
    db.commit()                                       # 'batch' / 'end': whatever is still pending
    t_record += time.perf_counter() - c
    t["schedule_and_run_wall"] = ms(a, time.perf_counter())
    t["check_main_thread"] = round(t_check * 1000, 3)
    t["record_main_thread"] = round(t_record * 1000, 3)
    t["commands_sum_of_durations"] = round(t_cmd_sum * 1000, 3)
    db.close()
    if durations:
        json.dump({"tasks": {str(i): {"out": edges[i].outs[0], "phony": edges[i].is_phony(),
                                      "deps": sorted(deps[i]), "run": timeline.get(i)} for i in reach},
                   "jobs": jobs, "wall_ms": t["schedule_and_run_wall"]}, open(durations, "w"))
    t["total_internal"] = ms(t0, time.perf_counter())
    return {"ok": failed is None, "failed": failed, "jobs": jobs, "rebuilder": rebuilder, "commit": commit,
            "priority": priority, "tasks_in_graph": len(reach), "ran": ran, "skipped": skipped,
            "phony": phony, "adopted": adopted, **stats, "ms": t}


def main():
    args = sys.argv[1:]
    opt = lambda name, default: args[args.index(name) + 1] if name in args else default
    info = build(os.path.abspath(args[0]), int(opt("-j", "8")), opt("--rebuilder", "sha"), opt("--commit", "task"),
                 opt("--priority", "fifo"), opt("--db", ".proto_engine.sqlite"), "--adopt" in args,
                 opt("--durations", None) and os.path.abspath(opt("--durations", None)), t_start=T_START)
    info["ms"] = {"imports": ms(T_START, T_IMPORTS), **info["ms"]}
    print(json.dumps(info))
    return 0 if info["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
