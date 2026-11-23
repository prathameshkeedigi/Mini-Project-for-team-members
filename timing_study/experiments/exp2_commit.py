"""STEP 2 - Level 3 (cache): cost and crash safety of the 4 SQLite commit modes.
Part A, time: clean builds of zlib (5 reps) and zstd (3 reps) with --commit task / batch / end / wal.
          Mode order rotates every repetition. Rebuilder = sha, priority = fifo (the measured defaults).
Part B, crash: zstd clean build, the engine and its gcc children are killed after KILL_S seconds
          (taskkill /T /F). Then the engine is run again to the end. We record how many tasks were already
          saved, how many had to be redone, and whether the final outputs equal a reference build.
"""
import os, sqlite3, subprocess, sys, time
from exp_common import *                                           # noqa: F401,F403

MODES = ["task", "batch", "end", "wal"]
KILL_S = 9


def part_a():
    out = {}
    for name, reps in (("zlib", 5), ("zstd", 3)):
        b = os.path.join(SCR, "exp2", name)
        configure(src_copy(name), b)
        ours(b, 8)                                                 # warm-up build (not measured)
        res = {m: [] for m in MODES}
        for rep in range(reps):
            order = MODES[rep % 4:] + MODES[:rep % 4]
            for m in order:
                clean(b)
                r = ours(b, 8, "--commit", m, "--db", f".c_{m}.sqlite")
                res[m].append({"ok": r["ok"], "wall_ms": r["wall_ms"], "record_ms": r["ms"]["record_main_thread"],
                               "ran": r.get("ran")})
        out[name] = {m: {"runs": res[m], "wall_med": med([x["wall_ms"] for x in res[m]]),
                         "record_med": med([x["record_ms"] for x in res[m]]),
                         "all_ok": all(x["ok"] for x in res[m])} for m in MODES}
        print(name, {m: (out[name][m]["wall_med"], out[name][m]["record_med"]) for m in MODES}, flush=True)
    return out


def part_b():
    name = "zstd"
    b = os.path.join(SCR, "exp2", "zstd_crash")
    configure(src_copy(name), b)
    ref = ours(b, 8)
    assert ref["ok"]
    ref_hashes = {k: v for k, v in out_hashes(b).items() if k.endswith((".obj", ".a"))}
    progs = SOURCES[name][2]
    ref_prog = prog_out(b, progs)
    out = {}
    for m in MODES:
        clean(b)
        db = f".k_{m}.sqlite"
        p = subprocess.Popen([sys.executable, ENGINE, b, "-j", "8", "--commit", m, "--db", db],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        time.sleep(KILL_S)
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
        p.wait()
        time.sleep(1)
        objs_on_disk = sum(1 for k in out_hashes(b) if k.endswith(".obj"))
        try:
            con = sqlite3.connect(os.path.join(b, db))
            saved = con.execute("SELECT COUNT(*) FROM fp").fetchone()[0]
            con.close()
            db_ok = True
        except sqlite3.Error as ex:
            saved, db_ok = 0, f"error: {ex}"
        r2 = ours(b, 8, "--commit", m, "--db", db)
        h2 = {k: v for k, v in out_hashes(b).items() if k.endswith((".obj", ".a"))}
        out[m] = {"objs_on_disk_after_kill": objs_on_disk, "tasks_saved_before_kill": saved, "db_readable": db_ok,
                  "rerun_ok": r2["ok"], "tasks_redone": r2.get("ran"), "tasks_skipped": r2.get("skipped"),
                  "objects_and_libs_equal_reference": h2 == ref_hashes, "program_output_equal": prog_out(b, progs) == ref_prog}
        print("crash", m, out[m], flush=True)
    return {"kill_after_s": KILL_S, "tasks_total": ref["ran"], "modes": out}


if __name__ == "__main__":
    a = part_a()
    save("exp2_commit", {"time": a})
    b = part_b()
    print("saved", save("exp2_commit", {"time": a, "crash": b}))
