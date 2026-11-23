"""Times Ninja and our engine prototype on the 20 proof projects.
Usage:  python bench.py [project ...]        (default: all 20)
For every project:
  1. CMake configures two fresh build folders (one for Ninja, one for our engine).
  2. Correctness first: one build with each tool; the programs from both folders must print the
     same output, and a second run of each tool must do nothing (our engine: ran == 0).
  3. REPS times: clean both folders (ninja -t clean; our SQLite file deleted), then
     a clean (full) build with each tool, then a no-op build (nothing changed) with each tool.
     The tool that goes first alternates between repetitions.
Both tools use the same number of parallel jobs (JOBS). Ninja runs with -d stats.
Raw numbers -> results/raw/<project>.json ; table -> results/SUMMARY.md (made by summarize.py).
"""
import json, os, re, shutil, statistics, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECTS = os.path.join(HERE, "..", "Build_ninja_proof", "projects")
BUILDS = os.environ.get("BENCH_BUILDS", os.path.join(HERE, "builds"))
RAW = os.path.join(HERE, "results", "raw")
ENGINE = os.path.join(HERE, "proto_engine.py")
JOBS, REPS = 8, 5
CMAKE, NINJA = shutil.which("cmake"), shutil.which("ninja")
STAT = re.compile(r"^(\S.*?)\s+(\d+)\s+([\d.]+)\s+([\d.]+)\s*$")


def run(args, cwd=None):
    s = time.perf_counter()
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, errors="replace")
    return r, round((time.perf_counter() - s) * 1000, 3)


def ninja_build(bdir):
    r, wall = run([NINJA, "-j", str(JOBS), "-d", "stats"], cwd=bdir)
    stats = {}
    for line in r.stdout.splitlines():
        m = STAT.match(line)
        if m and m.group(1) != "metric":
            stats[m.group(1).strip()] = {"count": int(m.group(2)), "total_ms": float(m.group(4))}
    ran = sum(1 for l in r.stdout.splitlines() if l.startswith("["))
    return {"ok": r.returncode == 0, "wall_ms": wall, "ran": ran, "stats": stats,
            "noop": "no work to do" in r.stdout, "tail": r.stdout[-300:] + r.stderr[-300:]}


def ours_build(bdir):
    r, wall = run([sys.executable, ENGINE, bdir, "-j", str(JOBS)])
    try:
        info = json.loads(r.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        info = {"ok": False, "failed": r.stdout[-500:] + r.stderr[-1500:]}
    info["wall_ms"] = wall
    info["ok"] = info.get("ok") and r.returncode == 0
    return info


def clean(b_ninja, b_ours):
    for b in (b_ninja, b_ours):
        run([NINJA, "-t", "clean"], cwd=b)
    db = os.path.join(b_ours, ".proto_engine.sqlite")
    if os.path.exists(db):
        os.remove(db)


def programs_output(bdir, programs):
    out = []
    for prog in programs:
        exe, *args = prog.split()
        r, _ = run([os.path.join(bdir, exe)] + args, cwd=bdir)
        out.append(f"$ {prog} (exit {r.returncode})\n{r.stdout}{r.stderr}")
    return "".join(out)


def bench(name):
    src = os.path.join(PROJECTS, name)
    meta = json.load(open(os.path.join(src, "proof.json"), encoding="utf-8"))
    b_ninja, b_ours = os.path.join(BUILDS, name, "ninja"), os.path.join(BUILDS, name, "ours")
    res = {"project": name, "jobs": JOBS, "reps": REPS}
    for b in (b_ninja, b_ours):
        shutil.rmtree(b, ignore_errors=True)
        r, _ = run([CMAKE, "-G", "Ninja", "-S", src, "-B", b, "-DCMAKE_MAKE_PROGRAM=" + NINJA]
                   + meta.get("cmake_args", []))
        if r.returncode:
            res["error"] = "configure failed: " + r.stderr[-500:]
            return res

    # ---- correctness first
    n1, o1 = ninja_build(b_ninja), ours_build(b_ours)
    if not (n1["ok"] and o1["ok"]):
        res["error"] = f"first build failed: ninja={n1['ok']} ours={o1.get('failed')}"
        return res
    pa, pb = programs_output(b_ninja, meta["run"]), programs_output(b_ours, meta["run"])
    n2, o2 = ninja_build(b_ninja), ours_build(b_ours)
    res["correctness"] = {"same_program_output": pa == pb and "(exit 0)" in pa,
                          "ninja_second_run_noop": n2["noop"], "ours_second_run_ran": o2.get("ran"),
                          "ours_tasks_in_graph": o1["tasks_in_graph"], "ours_ran_first": o1["ran"],
                          "ninja_ran_first": n1["ran"], "program_output": pa}

    # ---- timed repetitions
    res["clean"], res["noop"] = {"ninja": [], "ours": []}, {"ninja": [], "ours": []}
    for rep in range(REPS):
        clean(b_ninja, b_ours)
        order = [("ninja", ninja_build, b_ninja), ("ours", ours_build, b_ours)]
        if rep % 2:
            order.reverse()
        for kind in ("clean", "noop"):
            for tool, fn, b in order:
                res[kind][tool].append(fn(b))
    ok = all(x["ok"] for k in ("clean", "noop") for t in ("ninja", "ours") for x in res[k][t])
    res["all_runs_ok"] = ok
    return res


def main():
    names = sys.argv[1:] or sorted(d for d in os.listdir(PROJECTS) if os.path.isdir(os.path.join(PROJECTS, d)))
    os.makedirs(RAW, exist_ok=True)
    # Python start-up cost, measured alone (interpreter only, and with our imports)
    base = {}
    for label, code in (("python_empty", "pass"),
                        ("python_with_our_imports", "import hashlib,json,re,sqlite3,subprocess,graphlib,concurrent.futures")):
        base[label] = sorted(run([sys.executable, "-c", code])[1] for _ in range(10))
    json.dump(base, open(os.path.join(RAW, "_python_startup.json"), "w"), indent=1)
    for n in names:
        t = time.time()
        r = bench(n)
        json.dump(r, open(os.path.join(RAW, n + ".json"), "w"), indent=1)
        c = r.get("correctness", {})
        print(f"{n:28} {'ERROR ' + r['error'] if 'error' in r else 'ok' if r['all_runs_ok'] else 'RUN FAILED'}"
              f"  same_output={c.get('same_program_output')} ours_noop_ran={c.get('ours_second_run_ran')}"
              f"  ({time.time() - t:.0f}s)", flush=True)


if __name__ == "__main__":
    main()
