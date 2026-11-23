"""STEP 3 - Level 3 (rebuilder): which verifying trace is best?  sha (content) / mtime (timestamp+size) / hybrid
Part A - no-op cost as projects grow: synthetic 100 / 1,000 / 10,000, zstd, zlib. Already fully built folders;
         each rebuilder has its own SQLite file, primed with --adopt (records without running). 5 runs each,
         plus Ninja's no-op in its own folder. (Also gives the parse/DAG scaling numbers for step 6.)
Part B - 7 everyday scenarios on zlib (3 reps) and zstd (1 rep). Four build folders per project
         (ninja, sha, mtime, hybrid) share ONE private copy of the sources, so every change hits all four.
         All folders link with -Wl,--no-insert-timestamp so identical inputs give identical .exe/.dll bytes.
         For each scenario: apply the change -> time one build in every folder -> compare the four folders'
         output files (a missed rebuild shows up as a difference) -> undo the change -> rebuild (not timed).
"""
import os, time
from exp_common import *                                           # noqa: F401,F403

REB = ["sha", "mtime", "hybrid"]
DET = ["-DCMAKE_EXE_LINKER_FLAGS=-Wl,--no-insert-timestamp", "-DCMAKE_SHARED_LINKER_FLAGS=-Wl,--no-insert-timestamp"]
VALID = os.path.join(SCR, "..", "inputs", "validate")


def part_a():
    out = {}
    for name in ("synthetic_100", "synthetic_1000", "synthetic_10000", "zstd", "zlib"):
        if name == "zlib":
            bn, bo = os.path.join(SCR, "exp3a", "zlib", "ninja"), os.path.join(SCR, "exp3a", "zlib", "ours")
            for b in (bn, bo):
                configure(src_copy("zlib"), b)
            assert ninja(bn)["ok"] and ours(bo)["ok"]
        else:
            v = "zstd_1.5.7" if name == "zstd" else name
            bn, bo = os.path.join(VALID, v, "ninja"), os.path.join(VALID, v, "ours")
        for r in REB:
            assert ours(bo, 8, "--rebuilder", r, "--db", f".r_{r}.sqlite", "--adopt")["ok"]
        runs = {k: [] for k in REB + ["ninja"]}
        for rep in range(5):
            order = (REB + ["ninja"])[rep % 4:] + (REB + ["ninja"])[:rep % 4]
            for k in order:
                runs[k].append(ninja(bn) if k == "ninja" else ours(bo, 8, "--rebuilder", k, "--db", f".r_{k}.sqlite"))
        row = {"ninja_wall_med": med([x["wall_ms"] for x in runs["ninja"]]),
               "ninja_noop_all": all(x["noop"] for x in runs["ninja"]),
               "ninja_parse_med": med([x["stats"].get(".ninja parse", 0) for x in runs["ninja"]]),
               "ninja_stats_med": {k: med([x["stats"].get(k, 0) for x in runs["ninja"]])
                                   for k in (".ninja parse", ".ninja_log load", ".ninja_deps load", "node stat")}}
        for k in REB:
            rs = runs[k]
            row[k] = {"wall_med": med([x["wall_ms"] for x in rs]), "ran_max": max(x["ran"] for x in rs),
                      "all_ok": all(x["ok"] for x in rs), "files_stat": rs[0]["files_stat"],
                      "files_read_hashed": rs[0]["files_read_hashed"], "bytes_hashed": rs[0]["bytes_hashed"],
                      "phases_med": {p: med([x["ms"][p] for x in rs]) for p in rs[0]["ms"]},
                      "tasks_in_graph": rs[0]["tasks_in_graph"]}
        out[name] = row
        print("noop", name, {k: row[k]["wall_med"] for k in REB}, "ninja", row["ninja_wall_med"], flush=True)
    return out


def scenario_list(name):
    if name == "zlib":
        return dict(touch="adler32.c", edit="adler32.c", header="zutil.h",
                    branch=["adler32.c", "crc32.c", "deflate.c", "inflate.c", "trees.c"])
    return dict(touch="lib/common/xxhash.c", edit="lib/compress/zstd_fast.c", header="lib/common/mem.h",
                branch=[f"lib/compress/{f}.c" for f in ("zstd_fast", "zstd_lazy", "zstd_opt", "zstd_double_fast", "hist")])


def part_b():
    out = {}
    for name, reps in (("zlib", 3), ("zstd", 1)):
        src = src_copy(name)
        root = os.path.join(SCR, "src", name)
        sc = scenario_list(name)
        folders = {k: os.path.join(SCR, "exp3b", name, k) for k in ["ninja"] + REB}
        for b in folders.values():
            configure(src, b, DET)
        build = lambda k: ninja(folders[k]) if k == "ninja" else ours(folders[k], 8, "--rebuilder", k)
        for k in folders:
            assert build(k)["ok"], k
        base = {k: out_hashes(b) for k, b in folders.items()}
        same_base = {k: sorted(f for f in set(base[k]) | set(base["ninja"]) if base[k].get(f) != base["ninja"].get(f))
                     for k in folders}                      # files that differ from Ninja's folder at the start
        print(name, "baseline differences vs ninja folder:", same_base, flush=True)
        orig = {}

        def rd(rel):
            return open(os.path.join(root, rel), "rb").read()

        def wr(rel, data):
            with open(os.path.join(root, rel), "wb") as f:
                f.write(data)

        def apply(s):
            if s == "touch":
                os.utime(os.path.join(root, sc["touch"]))
            elif s in ("comment_in_c", "code_in_c"):
                orig[sc["edit"]] = rd(sc["edit"])
                add = b"\n/* bench comment */\n" if s == "comment_in_c" else b"\nint bench_extra_fn(void) { return 42; }\n"
                wr(sc["edit"], orig[sc["edit"]] + add)
            elif s == "comment_in_header":
                orig[sc["header"]] = rd(sc["header"])
                wr(sc["header"], orig[sc["header"]] + b"\n/* bench comment */\n")
            elif s == "compiler_flag":
                for b in folders.values():
                    reconfigure(src, b, DET + ["-DCMAKE_C_FLAGS=-DBENCH_FLAG=1"])
            elif s == "branch_switch":                     # content changes, then goes back: same bytes, new mtime
                for rel in sc["branch"]:
                    data = rd(rel)
                    wr(rel, data + b"\n/* other branch */\n")
                    wr(rel, data)

        def undo(s):
            for rel, data in orig.items():
                wr(rel, data)
            orig.clear()
            if s == "compiler_flag":
                for b in folders.values():
                    reconfigure(src, b, DET + ["-DCMAKE_C_FLAGS="])

        res = {}
        scen = ["no_op", "touch", "comment_in_c", "code_in_c", "comment_in_header", "compiler_flag", "branch_switch"]
        for s in scen:
            res[s] = {k: [] for k in folders}
            checks = []
            for rep in range(reps):
                before = out_hashes(folders["ninja"])
                apply(s)
                keys = list(folders)
                for k in keys[rep % 4:] + keys[:rep % 4]:
                    r = build(k)
                    res[s][k].append({"ok": r["ok"], "wall_ms": r["wall_ms"], "ran": r["ran"],
                                      "check_ms": r.get("ms", {}).get("check_main_thread"),
                                      "files_read_hashed": r.get("files_read_hashed")})
                after = {k: out_hashes(b) for k, b in folders.items()}
                changed = sum(1 for f, h in after["ninja"].items() if before.get(f) != h)
                objs = {k: {f: h for f, h in v.items() if f.endswith(".obj")} for k, v in after.items()}
                progs = {k: prog_out(b, SOURCES[name][2]) for k, b in folders.items()}
                checks.append({"outputs_changed": changed,
                               "all_folders_identical": all(after[k] == after["ninja"] for k in folders),
                               "objects_identical": all(objs[k] == objs["ninja"] for k in folders),
                               "program_output_identical": all(progs[k] == progs["ninja"] for k in folders)
                               and "(exit 0)" in progs["ninja"]})
                undo(s)
                for k in folders:                           # back to the baseline (not timed)
                    build(k)
            res[s]["checks"] = checks
            print(name, s, {k: (med([x["wall_ms"] for x in res[s][k]]), res[s][k][0]["ran"]) for k in folders},
                  checks[0], flush=True)
        out[name] = {"reps": reps, "baseline_differences_vs_ninja": same_base, "scenarios": res,
                     "files": sc}
    return out


if __name__ == "__main__":
    a = part_a()
    save("exp3_rebuilder", {"noop_scaling": a})
    b = part_b()
    print("saved", save("exp3_rebuilder", {"noop_scaling": a, "scenarios": b}))
