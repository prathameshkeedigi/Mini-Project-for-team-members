"""STEP 6 - Level 1 (parser): how does parse time grow, where inside the parser does it go, can it be cached?
Part A: parse time in one process (5 runs, median) for build.ninja files from 138 KB to 8.6 MB, next to Ninja's own
        '.ninja parse' metric for the same files (from step 3, part A).
Part B: cProfile of one parse of the largest file (synthetic_10000, 8.6 MB): the 12 most expensive functions.
Part C: cache experiment: save the parsed result with pickle, load it back; compare load time with parse time.
"""
import cProfile, io, json, os, pickle, pstats, sys, time
from exp_common import *                                           # noqa: F401,F403
sys.path.insert(0, os.path.join(STUDY, "..", "Build_ninja_proof", "tools"))
from ninja_parse import Parser                                     # noqa: E402

VALID = os.path.join(SCR, "..", "inputs", "validate")
FOLDERS = {"zlib": os.path.join(SCR, "exp3a", "zlib", "ours"),
           "synthetic_100": os.path.join(VALID, "synthetic_100", "ours"),
           "zstd": os.path.join(VALID, "zstd_1.5.7", "ours"),
           "synthetic_1000": os.path.join(VALID, "synthetic_1000", "ours"),
           "synthetic_10000": os.path.join(VALID, "synthetic_10000", "ours")}


def parse(b):
    old = os.getcwd()
    os.chdir(b)
    try:
        p = Parser()
        p.parse_file("build.ninja", p.root)
        return p
    finally:
        os.chdir(old)


def timed(fn, n=5):
    ts = []
    for _ in range(n):
        s = time.perf_counter()
        x = fn()
        ts.append((time.perf_counter() - s) * 1000)
    return med(ts), x


if __name__ == "__main__":
    sys.setrecursionlimit(100000)
    exp3 = json.load(open(os.path.join(RES, "exp3_rebuilder.json")))["noop_scaling"]
    a, c = {}, {}
    for name, b in FOLDERS.items():
        size = os.path.getsize(os.path.join(b, "build.ninja")) + os.path.getsize(os.path.join(b, "CMakeFiles", "rules.ninja"))
        t, p = timed(lambda: parse(b))
        a[name] = {"bytes": size, "build_statements": len(p.edges), "ours_parse_ms": t,
                   "ours_ms_per_statement": round(t / len(p.edges), 4),
                   "ninja_parse_ms": exp3[name]["ninja_parse_med"]}
        blob = pickle.dumps(p, protocol=pickle.HIGHEST_PROTOCOL)
        tl, p2 = timed(lambda: pickle.loads(blob))
        c[name] = {"parse_ms": t, "pickle_bytes": len(blob), "pickle_load_ms": tl,
                   "same_commands": [e.command() for e in p2.edges] == [e.command() for e in p.edges]}
        print(name, a[name], c[name], flush=True)
    pr = cProfile.Profile()
    pr.enable()
    parse(FOLDERS["synthetic_10000"])
    pr.disable()
    st = pstats.Stats(pr)
    rows = sorted(st.stats.items(), key=lambda kv: -kv[1][2])[:12]
    prof = [{"function": f"{os.path.basename(k[0])}:{k[1]} {k[2]}", "calls": v[1], "own_time_ms": round(v[2] * 1000, 1),
             "cumulative_ms": round(v[3] * 1000, 1)} for k, v in rows]
    for r in prof:
        print(r)
    print("saved", save("exp6_parser", {"scaling": a, "profile_synthetic_10000": prof, "cache": c}))
