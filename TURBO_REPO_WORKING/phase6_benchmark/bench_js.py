"""Phase 6 benchmark: our JS engine vs Turborepo (method: TURBOREPO_BUILDING.md 6.1, RCA rules 5.2).

Usage:  python bench_js.py [project ...]      (default: all projects below)

Per repetition, for each tool (the first tool alternates):
  clean -> B1 full build -> correctness check -> B2 no-op -> B3 touch base file -> B4 change base file
        -> B5 undo the change -> B6 delete the base package's dist
Turborepo is timed with a stopwatch around turbo.exe (the real binary); ours in-process (engine.build), as in the RCA.
Raw results: results.json (rewritten after every repetition).
"""
import hashlib, json, os, re, shutil, statistics, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = HERE.parent
sys.path.insert(0, str(WORK / "js_engine"))
import js_engine as je  # noqa: E402

CORPUS = WORK / "phase4_test_projects" / "corpus"
PROJECTS = {  # name: (folder, base file, repetitions)
    "phase3":     (WORK / "phase3_turbo_study", "packages/utils/src/index.js", 5),
    "chain10":    (CORPUS / "chain10", "packages/p000/src/f0.js", 5),
    "wide20":     (CORPUS / "wide20", "packages/p000/src/f0.js", 5),
    "uneven20":   (CORPUS / "uneven20", "packages/p000/src/f0.js", 5),
    "layered30":  (CORPUS / "layered30", "packages/p000/src/f0.js", 5),
    "layered100": (CORPUS / "layered100", "packages/p000/src/f0.js", 3),
}
ENV = dict(os.environ, TURBO_TELEMETRY_DISABLED="1")
SCEN = ["B1_full", "B2_noop", "B3_touch", "B4_change", "B5_undo", "B6_dist_deleted"]


def clean(root):
    for d in list(root.glob("packages/*/dist")) + list(root.glob("packages/*/.turbo")) + [root / ".turbo"]:
        shutil.rmtree(d, ignore_errors=True)
    for f in root.glob(".js_engine.sqlite*"):
        f.unlink()


def run_turbo(root):
    exe = root / "node_modules" / "@turbo" / "windows-64" / "bin" / "turbo.exe"
    s = time.perf_counter()
    r = subprocess.run([str(exe), "run", "build", "--concurrency=8"], cwd=root, env=ENV,
                       capture_output=True, text=True, errors="replace")
    ms = (time.perf_counter() - s) * 1000
    if r.returncode:
        raise RuntimeError(f"turbo failed in {root}:\n{r.stdout[-3000:]}\n{r.stderr[-2000:]}")
    m = re.search(r"Cached:\s+(\d+) cached, (\d+) total", r.stdout)
    return ms, int(m.group(2)) - int(m.group(1))


def run_ours(root):
    eng = je.JsEngine()
    s = time.perf_counter()
    summ = eng.build(str(root), "build", jobs=8)
    ms = (time.perf_counter() - s) * 1000
    if not summ["ok"]:
        raise RuntimeError(f"our engine failed in {root}: {summ['failed']}")
    return ms, summ["ran"]


def dist_hashes(root):
    return {p.parent.parent.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.glob("packages/*/dist/index.js"))}


def checksum_ok(root):
    exp = root / "expected_checksum.txt"
    if not exp.exists():
        return None                                     # phase3 repo: compared by dist files only
    out = subprocess.run(["node", "packages/app/dist/index.js"], cwd=root, capture_output=True, text=True).stdout
    return out == exp.read_text()


def one_tool(tool, root, base):
    run = run_turbo if tool == "turbo" else run_ours
    f = root / base
    orig = f.read_bytes()
    res, check = {}, {}
    try:
        clean(root)
        res["B1_full"] = run(root)
        check["checksum_ok"] = checksum_ok(root)
        check["dist"] = dist_hashes(root)
        res["B2_noop"] = run(root)
        st = f.stat()
        os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
        res["B3_touch"] = run(root)
        f.write_bytes(orig + b"// bench change\n")
        res["B4_change"] = run(root)
        f.write_bytes(orig)
        res["B5_undo"] = run(root)
        shutil.rmtree(f.parents[1] / "dist")             # base package's dist (base file is <pkg>/src/<file>)
        res["B6_dist_deleted"] = run(root)
    finally:
        f.write_bytes(orig)
    return res, check


def main():
    names = sys.argv[1:] or list(PROJECTS)
    out_file = HERE / "results.json"
    results = json.loads(out_file.read_text()) if out_file.exists() else {}
    for name in names:
        root, base, reps = PROJECTS[name]
        results[name] = {"reps": [], "packages": len(list(root.glob("packages/*/package.json")))}
        for rep in range(reps):
            order = ["ours", "turbo"] if rep % 2 == 0 else ["turbo", "ours"]
            entry = {"order": order}
            for tool in order:
                res, check = one_tool(tool, root, base)
                entry[tool] = {k: {"ms": round(v[0], 1), "ran": v[1]} for k, v in res.items()}
                entry[tool + "_check"] = check
            entry["same_dist"] = entry["ours_check"]["dist"] == entry["turbo_check"]["dist"]
            results[name]["reps"].append(entry)
            out_file.write_text(json.dumps(results, indent=1))
            print(f"{name} rep {rep + 1}/{reps} order={order} same_dist={entry['same_dist']} "
                  f"checksum ours={entry['ours_check']['checksum_ok']} turbo={entry['turbo_check']['checksum_ok']} | " +
                  " ".join(f"{s[:2]} {entry['ours'][s]['ms']:.0f}/{entry['turbo'][s]['ms']:.0f}" for s in SCEN),
                  flush=True)
        clean(root)
    # medians
    print("\nmedian ms (ours / turbo = ratio) and tasks run (ours/turbo)")
    for name in names:
        reps = results[name]["reps"]
        line = [f"{name:10}"]
        for s in SCEN:
            o = statistics.median(r["ours"][s]["ms"] for r in reps)
            t = statistics.median(r["turbo"][s]["ms"] for r in reps)
            ro = sorted({r["ours"][s]["ran"] for r in reps})
            rt = sorted({r["turbo"][s]["ran"] for r in reps})
            line.append(f"{s}: {o:.0f}/{t:.0f}={o / t:.2f} ran {ro}/{rt}")
        print("  ".join(line))


if __name__ == "__main__":
    main()
