"""STEP 4 - Level 0 (fixed costs): where do the ~170 ms before our first line of work go, and can we avoid them?
Part A: interpreter alone (python -c pass), with -S (skip the 'site' module), and with our imports. 10 runs each.
Part B: python -X importtime on our engine (5 runs) -> cost of each imported module.
Part C: the engine called 11 times INSIDE ONE long-running Python process (as it would run inside the FastAPI
        server), no-op builds of zlib and synthetic_10000 with sha and hybrid. Run 1 is the cold one; the median
        of runs 2-11 is compared with the same no-op started as a new process (from step 3, part A).
"""
import json, os, sys
from exp_common import *                                           # noqa: F401,F403

IMPORTS = "import hashlib,heapq,json,os,re,sqlite3,subprocess,sys;import concurrent.futures,graphlib"


def part_a():
    res = {}
    for label, args in (("python_empty", ["-c", "pass"]), ("python_no_site_-S", ["-S", "-c", "pass"]),
                        ("python_with_engine_imports", ["-c", IMPORTS]),
                        ("python_-S_with_engine_imports", ["-S", "-c", IMPORTS])):
        res[label] = med([run([sys.executable, *args])[1] for _ in range(10)])
    return res


def part_b():
    agg = {}
    for _ in range(5):
        r, _ = run([sys.executable, "-X", "importtime", "-c", "import proto_engine"], cwd=STUDY)
        for line in r.stderr.splitlines():
            if not line.startswith("import time:") or "|" not in line:
                continue
            _, cum, name = line.split("|")
            if "cumulative" in cum:
                continue
            depth = (len(name) - len(name.lstrip()) - 1) // 2      # 0 = top level, 1 = imported by a top-level module
            if depth > 1:
                continue
            agg.setdefault(("  " * depth) + name.strip(), []).append(int(cum) / 1000)
    return dict(sorted(((k, med(v)) for k, v in agg.items()), key=lambda kv: -kv[1])[:12])


def part_c():
    code = ("import sys,time,json; sys.path.insert(0, sys.argv[1]); import proto_engine as pe\n"
            "res=[]\n"
            "for _ in range(11):\n"
            "    s=time.perf_counter(); info=pe.build(sys.argv[2], 8, rebuilder=sys.argv[3], db_name=sys.argv[4])\n"
            "    res.append(round((time.perf_counter()-s)*1000,3)); assert info['ok'] and info['ran']==0\n"
            "print(json.dumps(res))")
    folders = {"zlib": os.path.join(SCR, "exp3a", "zlib", "ours"),
               "synthetic_10000": os.path.join(SCR, "..", "inputs", "validate", "synthetic_10000", "ours")}
    out = {}
    for name, b in folders.items():
        for reb in ("sha", "hybrid"):
            r, _ = run([sys.executable, "-c", code, STUDY, b, reb, f".r_{reb}.sqlite"])
            times = json.loads(r.stdout.strip().splitlines()[-1])
            out[f"{name}/{reb}"] = {"first_call_ms": times[0], "warm_median_ms": med(times[1:]), "all": times}
    return out


if __name__ == "__main__":
    a, b, c = part_a(), part_b(), part_c()
    print(json.dumps({"interpreter": a, "imports": b, "in_process": c}, indent=1))
    print("saved", save("exp4_startup", {"interpreter": a, "imports_cumulative_ms": b, "in_process": c}))
