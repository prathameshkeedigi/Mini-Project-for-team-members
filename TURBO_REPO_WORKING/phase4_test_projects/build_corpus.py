"""Builds and validates the Phase 4 test corpus (like timing_study/inputs/validate_inputs.py for the Ninja RCA).

Usage:  python build_corpus.py [corpus_folder]        (default: ./corpus)

For each project: generate (or copy the Phase 3 repo) -> git init -> npm install -> turbo run build (one clean build)
-> run app with node -> compare with expected_checksum.txt. Prints one line per project and writes corpus.json.
"""
import json, os, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gen_js_monorepo as gen  # noqa: E402

# name, n_packages, shape, files per package, seed
PROJECTS = [
    ("chain10",    10, "chain",   5, 1),
    ("wide20",     20, "wide",    5, 1),
    ("uneven20",   20, "uneven",  5, 1),
    ("layered30",  30, "layered", 5, 1),
    ("layered100", 100, "layered", 5, 1),
]
ENV = dict(os.environ, TURBO_TELEMETRY_DISABLED="1")


def run(cmd, cwd):
    r = subprocess.run(cmd, cwd=cwd, env=ENV, capture_output=True, text=True, errors="replace")
    if r.returncode:
        raise RuntimeError(f"{cmd} failed in {cwd}:\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")
    return r.stdout


def main():
    corpus = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "corpus"))
    os.makedirs(corpus, exist_ok=True)
    rows = []
    for name, n, shape, files, seed in PROJECTS:
        out = os.path.join(corpus, name)
        if os.path.exists(out):
            shutil.rmtree(out)
        gen.generate(n, out, shape=shape, files=files, seed=seed)
        run(["git", "init", "-q"], out)
        run(["npm.cmd", "install", "--prefer-offline", "--no-audit", "--no-fund"], out)
        a = time.perf_counter()
        log = run(["npx.cmd", "turbo", "run", "build", "--concurrency=8"], out)
        ms = round((time.perf_counter() - a) * 1000)
        got = run(["node", "packages/app/dist/index.js"], out)
        want = open(os.path.join(out, "expected_checksum.txt")).read()
        tasks = next((l.strip() for l in log.splitlines() if "Tasks:" in l), "?")
        row = {"name": name, "packages": n + 1, "shape": shape, "files_per_package": files, "seed": seed,
               "checksum_ok": got == want, "checksum": want.strip(), "first_build_ms": ms, "turbo_tasks": tasks}
        rows.append(row)
        print(f"{name:11} {n + 1:4} pkgs  {shape:8} checksum {'OK ' if row['checksum_ok'] else 'BAD'}  "
              f"first turbo build {ms:6} ms  ({tasks})", flush=True)
    with open(os.path.join(corpus, "corpus.json"), "w", newline="\n") as f:
        json.dump(rows, f, indent=2)
    if not all(r["checksum_ok"] for r in rows):
        sys.exit("some checksums did not match")


if __name__ == "__main__":
    main()
