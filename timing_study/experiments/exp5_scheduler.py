"""STEP 5 - Level 2 (scheduler): is the schedule the problem, does priority help, which -j, what does a process cost?
Part A: clean builds with FIFO vs critical-path priority (zlib 5 reps, zstd 3, synthetic_1000 3). Every run logs
        each task's start/end. From that log: work = sum of task durations, critical path = longest chain of
        durations, lower bound = max(critical path, work / jobs), achieved parallelism = work / schedule time.
        Ninja's clean build of the same project is measured the same way from its .ninja_log (deleted before each run).
        Our engine uses --commit end here, so SQLite saving does not hide the scheduling effect (step 2 measures it).
Part B: -j sweep on zlib: 1, 2, 4, 8, 16, 18 jobs, Ninja vs ours, 3 reps.
Part C: process start cost: a hand-written build.ninja with 200 tasks that do nothing (cmd /c rem), -j 1 and -j 8.
"""
import json, os
from exp_common import *                                           # noqa: F401,F403


def bounds(tasks, wall_ms, jobs):
    """tasks: id -> (deps, start, end) in ms. Returns work, critical path, lower bound, achieved parallelism."""
    finish, done = {}, set()
    pending = dict(tasks)
    while pending:
        for i, (deps, s, e) in list(pending.items()):
            if all(d in done for d in deps):
                finish[i] = max((finish[d] for d in deps), default=0) + ((e - s) if s is not None else 0)
                done.add(i)
                del pending[i]
    work = sum((e - s) for _, s, e in tasks.values() if s is not None)
    cp = max(finish.values())
    lb = max(cp, work / jobs)
    return {"work_ms": round(work, 1), "critical_path_ms": round(cp, 1), "lower_bound_ms": round(lb, 1),
            "schedule_ms": round(wall_ms, 1), "achieved_parallelism": round(work / wall_ms, 2),
            "efficiency_vs_bound": round(lb / wall_ms, 3)}


def ours_bounds(dur_file):
    d = json.load(open(dur_file))
    tasks = {i: (t["deps"], *(t["run"] or (None, None))) for i, t in d["tasks"].items()}
    tasks = {i: ([str(x) for x in deps], s, e) for i, (deps, s, e) in tasks.items()}
    return bounds(tasks, d["wall_ms"], d["jobs"])


def ninja_bounds(bdir, wall_ms, jobs):
    """Ninja logs start/end per output, not dependencies; we only use work and parallelism from it."""
    seen = {}
    for line in open(os.path.join(bdir, ".ninja_log")).read().splitlines()[1:]:
        s, e, _, out, _ = line.split("\t")
        seen[out] = (int(s), int(e))
    work = sum(e - s for s, e in {v: v for v in seen.values()}.values())
    span = max(e for _, e in seen.values()) - min(s for s, _ in seen.values())
    return {"work_ms": work, "schedule_ms_from_log": span, "achieved_parallelism": round(work / span, 2),
            "wall_ms": wall_ms}


def part_a():
    out = {}
    for name, reps in (("zlib", 5), ("zstd", 3), ("synthetic_1000", 3)):
        src = src_copy(name) if name in ("zlib", "zstd") else os.path.abspath(SOURCES[name][0])
        bo, bn = os.path.join(SCR, "exp5", name, "ours"), os.path.join(SCR, "exp5", name, "ninja")
        configure(src, bo)
        configure(src, bn)
        ours(bo, 8, "--commit", "end")
        ninja(bn)
        res = {"fifo": [], "critical": [], "ninja": []}
        for rep in range(reps):
            order = ["fifo", "critical", "ninja"] if rep % 2 == 0 else ["ninja", "critical", "fifo"]
            for k in order:
                if k == "ninja":
                    run([NINJA, "-t", "clean"], cwd=bn)
                    log = os.path.join(bn, ".ninja_log")
                    if os.path.exists(log):
                        os.remove(log)
                    r = ninja(bn)
                    res[k].append({"ok": r["ok"], "wall_ms": r["wall_ms"], **ninja_bounds(bn, r["wall_ms"], 8)})
                else:
                    clean(bo)
                    df = os.path.join(SCR, "exp5", name, f"dur_{k}_{rep}.json")
                    r = ours(bo, 8, "--commit", "end", "--priority", k, "--durations", df)
                    res[k].append({"ok": r["ok"], "wall_ms": r["wall_ms"], **ours_bounds(df)})
        out[name] = {k: {"runs": v, "wall_med": med([x["wall_ms"] for x in v]),
                         "parallelism_med": med([x["achieved_parallelism"] for x in v]),
                         "all_ok": all(x["ok"] for x in v)} for k, v in res.items()}
        print(name, {k: (out[name][k]["wall_med"], out[name][k]["parallelism_med"]) for k in res}, flush=True)
    return out


def part_b():
    bo, bn = os.path.join(SCR, "exp5", "zlib", "ours"), os.path.join(SCR, "exp5", "zlib", "ninja")
    out = {}
    for j in (1, 2, 4, 8, 16, 18):
        res = {"ninja": [], "ours": []}
        for rep in range(3):
            for k in (["ninja", "ours"] if rep % 2 == 0 else ["ours", "ninja"]):
                if k == "ninja":
                    run([NINJA, "-t", "clean"], cwd=bn)
                    res[k].append(ninja(bn, j))
                else:
                    clean(bo)
                    res[k].append(ours(bo, j, "--commit", "end"))
        out[j] = {k: {"wall_med": med([x["wall_ms"] for x in v]), "all_ok": all(x["ok"] for x in v)} for k, v in res.items()}
        print("j", j, {k: out[j][k]["wall_med"] for k in res}, flush=True)
    return out


def part_c():
    b = os.path.join(SCR, "exp5", "launch")
    os.makedirs(b, exist_ok=True)
    n = 200
    lines = ["rule nothing", "  command = cmd /c rem"] + [f"build t{i}: nothing" for i in range(n)]
    lines += ["build all: phony " + " ".join(f"t{i}" for i in range(n)), "default all", ""]
    open(os.path.join(b, "build.ninja"), "w").write("\n".join(lines))
    out = {"tasks": n}
    for j in (1, 8):
        res = {"ninja": [], "ours": []}
        for rep in range(3):
            res["ninja"].append(ninja(b, j))
            remove_dbs(b)
            res["ours"].append(ours(b, j, "--commit", "end"))
        out[j] = {k: {"wall_med": med([x["wall_ms"] for x in v]), "per_task_ms": round(med([x["wall_ms"] for x in v]) / n, 2),
                      "ran": v[0]["ran"], "all_ok": all(x["ok"] for x in v)} for k, v in res.items()}
        print("launch j", j, out[j], flush=True)
    return out


if __name__ == "__main__":
    a = part_a()
    b = part_b()
    c = part_c()
    print("saved", save("exp5_scheduler", {"priority_and_bounds": a, "jobs_sweep_zlib": b, "process_launch": c}))
