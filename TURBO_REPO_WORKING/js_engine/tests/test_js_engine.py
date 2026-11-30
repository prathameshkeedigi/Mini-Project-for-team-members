"""Tests for js_engine.py, written BEFORE the engine (TDD). IDs match TURBOREPO_BUILDING.md 5.3."""
import hashlib, json, os, sqlite3, subprocess, sys, threading, time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "phase4_test_projects"))
import js_engine as je          # noqa: E402
import gen_js_monorepo as gen   # noqa: E402

TURBO = {"tasks": {"build": {"dependsOn": ["^build"], "outputs": ["dist/**"]}}}


def write(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")


def ws(tmp, pkgs, turbo=TURBO, workspaces=("packages/*",)):
    """pkgs = {name: {"deps": [...], "script": "vite build" | None, "src": "..."}} -> repo folder."""
    root = tmp / "repo"
    rp = {"name": "root", "private": True}
    if workspaces is not None:
        rp["workspaces"] = list(workspaces)
    write(root / "package.json", json.dumps(rp))
    if turbo is not None:
        write(root / "turbo.json", json.dumps(turbo))
    for name, spec in pkgs.items():
        pj = {"name": spec.get("pkgname", name), "version": "1.0.0"}
        if spec.get("script", "vite build") is not None:
            pj["scripts"] = {"build": spec.get("script", "vite build")}
        if spec.get("deps"):
            pj["dependencies"] = {d: "1.0.0" for d in spec["deps"]}
        write(root / "packages" / name / "package.json", json.dumps(pj))
        write(root / "packages" / name / "src" / "index.js", spec.get("src", f"// {name}\n"))
    return root


CHAIN = {"utils": {}, "ui": {"deps": ["utils"]}, "web": {"deps": ["ui"]}}


class FakeRunner:
    """Stands in for `npm run <task>`: writes dist/index.js = own src + dependencies' dist. Records timing."""

    def __init__(self, root, sleep=0.0):
        self.root, self.sleep = Path(root), sleep
        self.lock = threading.Lock()
        self.started, self.spans, self.now, self.max_now = [], {}, 0, 0

    def dirs(self):
        return {json.loads((d / "package.json").read_text())["name"]: d for d in (self.root / "packages").iterdir()}

    def __call__(self, pkg_dir, task):
        pkg_dir = Path(pkg_dir)
        pj = json.loads((pkg_dir / "package.json").read_text())
        script = pj["scripts"][task]
        with self.lock:
            self.started.append(pj["name"])
            self.now += 1
            self.max_now = max(self.max_now, self.now)
        a = time.perf_counter()
        try:
            time.sleep(self.sleep + (0.3 if "slow" in script else 0))
            if "fail" in script:
                return 1, "error: build failed on purpose"
            text = "".join(p.read_text() for p in sorted((pkg_dir / "src").rglob("*.js")))
            dirs = self.dirs()
            for d in sorted(pj.get("dependencies", {})):
                f = dirs[d] / "dist" / "index.js"
                if f.exists():
                    text += f.read_text()
            write(pkg_dir / "dist" / "index.js", text)
            return 0, "built"
        finally:
            with self.lock:
                self.now -= 1
                self.spans[pj["name"]] = (a, time.perf_counter())


def build(root, runner=None, jobs=8):
    events = []
    eng = je.JsEngine()
    s = eng.build(str(root), "build", jobs=jobs, on_event=events.append, runner=runner or FakeRunner(root))
    s["events"] = events
    s["ran_ids"] = sorted(e["id"] for e in events if e.get("type") == "task" and e["state"] == "ran")
    s["skipped_ids"] = sorted(e["id"] for e in events if e.get("type") == "task" and e["state"] == "skipped")
    return s


# ---------------------------------------------------------------- E1 reader
def test_R1_reads_chain(tmp_path):
    root = ws(tmp_path, CHAIN)
    g = je.JsEngine().load_graph(str(root), "build")
    assert sorted(t["id"] for t in g["tasks"]) == ["ui#build", "utils#build", "web#build"]
    assert sorted((e["from"], e["to"]) for e in g["edges"]) == [("ui#build", "web#build"), ("utils#build", "ui#build")]


def test_R2_no_workspaces(tmp_path):
    root = ws(tmp_path, CHAIN, workspaces=None)
    with pytest.raises(je.EngineError, match="workspaces"):
        build(root)


def test_R3_cycle(tmp_path):
    root = ws(tmp_path, {"utils": {"deps": ["web"]}, "ui": {"deps": ["utils"]}, "web": {"deps": ["ui"]}})
    with pytest.raises(je.EngineError, match="dependency cycle: .*#build -> .*#build"):
        build(root)


def test_R4_duplicate_name(tmp_path):
    root = ws(tmp_path, {"a": {}, "b": {"pkgname": "a"}})
    with pytest.raises(je.EngineError, match="duplicate package name 'a'"):
        build(root)


def test_R5_package_without_script(tmp_path):
    root = ws(tmp_path, {"utils": {}, "ui": {"deps": ["utils"], "script": None}, "web": {"deps": ["ui"]}})
    r = FakeRunner(root)
    s = build(root, r)
    assert s["ok"] and s["tasks"] == 2 and s["ran_ids"] == ["utils#build", "web#build"]
    assert "ui" not in r.started
    assert r.spans["utils"][1] <= r.spans["web"][0]           # order still goes through ui


@pytest.mark.parametrize("turbo,msg", [(None, "turbo.json"), ({"tasks": {"lint": {}}}, "task 'build'")])
def test_R6_no_turbo_or_task(tmp_path, turbo, msg):
    root = ws(tmp_path, CHAIN, turbo=turbo)
    with pytest.raises(je.EngineError, match=msg):
        build(root)


def test_R7_unsupported_dependson(tmp_path):
    root = ws(tmp_path, CHAIN, turbo={"tasks": {"build": {"dependsOn": ["lint"], "outputs": ["dist/**"]}}})
    with pytest.raises(je.EngineError, match="unsupported dependsOn entry 'lint'"):
        build(root)


def test_R8_weights(tmp_path):
    g = je.JsEngine().load_graph(str(ws(tmp_path, CHAIN)), "build")
    assert {t["id"]: t["weight"] for t in g["tasks"]} == {"utils#build": 3, "ui#build": 2, "web#build": 1}


# ---------------------------------------------------------------- E3 rebuilder
def test_C1_second_build_skips_all(tmp_path):
    root = ws(tmp_path, CHAIN)
    assert build(root)["ran"] == 3
    s = build(root)
    assert s["ran"] == 0 and s["skipped"] == 3


def test_C2_touch_skips(tmp_path):
    root = ws(tmp_path, CHAIN)
    build(root)
    f = root / "packages/utils/src/index.js"
    st = f.stat()
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    assert build(root)["ran"] == 0


def test_C3_base_change_reruns_dependents(tmp_path):
    root = ws(tmp_path, CHAIN)
    build(root)
    write(root / "packages/utils/src/index.js", "// utils changed\n")
    assert build(root)["ran_ids"] == ["ui#build", "utils#build", "web#build"]


def test_C4_top_change_reruns_only_it(tmp_path):
    root = ws(tmp_path, CHAIN)
    build(root)
    write(root / "packages/web/src/index.js", "// web changed\n")
    s = build(root)
    assert s["ran_ids"] == ["web#build"] and s["skipped"] == 2


def test_C5_deleted_outputs_rerun_only_that_task(tmp_path):
    root = ws(tmp_path, CHAIN)
    build(root)
    os.remove(root / "packages/ui/dist/index.js")
    s = build(root)
    assert s["ran_ids"] == ["ui#build"] and s["skipped_ids"] == ["utils#build", "web#build"]


def test_C6_script_change(tmp_path):
    root = ws(tmp_path, CHAIN)
    build(root)
    p = root / "packages/ui/package.json"
    pj = json.loads(p.read_text())
    pj["scripts"]["build"] = "vite build --mode other"
    write(p, json.dumps(pj))
    assert build(root)["ran_ids"] == ["ui#build", "web#build"]


def test_C7_undo_reruns_and_keeps_history(tmp_path):
    root = ws(tmp_path, CHAIN)
    f = root / "packages/utils/src/index.js"
    orig = f.read_text()
    build(root)
    write(f, "// changed\n")
    build(root)
    write(f, orig)
    assert "utils#build" in build(root)["ran_ids"]
    db = sqlite3.connect(root / je.JsEngine.DB_NAME)
    assert db.execute("SELECT COUNT(*) FROM fp WHERE task='utils#build'").fetchone()[0] == 2
    db.close()


def test_C8_ignored_folders(tmp_path):
    root = ws(tmp_path, CHAIN)
    build(root)
    for rel in ("node_modules/x/index.js", "dist/extra.js", ".turbo/log.txt"):
        write(root / "packages/utils" / rel, "noise\n")
    assert build(root)["ran"] == 0


def test_C9_outputs_change(tmp_path):
    root = ws(tmp_path, CHAIN)
    build(root)
    write(root / "turbo.json", json.dumps({"tasks": {"build": {"dependsOn": ["^build"], "outputs": ["dist/**", "out/**"]}}}))
    assert build(root)["ran"] == 3
    assert build(root)["ran"] == 0


class CountSha:
    """Wraps je._sha_file to count which files are read and hashed."""

    def __init__(self, monkeypatch):
        self.paths, real = [], je._sha_file
        monkeypatch.setattr(je, "_sha_file", lambda p: (self.paths.append(p), real(p))[1])


def test_H1_hybrid_no_change_reads_no_file(tmp_path, monkeypatch):
    root = ws(tmp_path, CHAIN)
    build(root)
    c = CountSha(monkeypatch)
    assert build(root)["ran"] == 0
    assert c.paths == []                                       # time + size equal -> saved hash reused


def test_H2_hybrid_touch_rereads_only_that_file(tmp_path, monkeypatch):
    root = ws(tmp_path, CHAIN)
    build(root)
    f = root / "packages/utils/src/index.js"
    st = f.stat()
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    c = CountSha(monkeypatch)
    assert build(root)["ran"] == 0
    assert [Path(p).resolve() for p in c.paths] == [f.resolve()]


# ---------------------------------------------------------------- E2 execution
def test_X2_dependency_order(tmp_path):
    root = ws(tmp_path, CHAIN)
    r = FakeRunner(root, sleep=0.05)
    build(root, r)
    assert r.spans["utils"][1] <= r.spans["ui"][0] and r.spans["ui"][1] <= r.spans["web"][0]


def test_X3_job_limit(tmp_path):
    root = tmp_path / "wide"
    gen.generate(12, root, shape="wide", files=1)
    r = FakeRunner(root, sleep=0.05)
    s = build(root, r, jobs=3)
    assert s["ok"] and r.max_now == 3


def test_X4_failure(tmp_path):
    root = ws(tmp_path, {"utils": {"script": "fail"}, "slow": {"script": "vite build slow"},
                         "ui": {"deps": ["utils"]}, "web": {"deps": ["ui"]}})
    r = FakeRunner(root)
    s = build(root, r)
    assert not s["ok"] and s["failed"]["id"] == "utils#build" and "on purpose" in s["failed"]["output"]
    assert s["ran_ids"] == ["slow#build"]                     # running task finished and was saved
    assert "ui" not in r.started and "web" not in r.started
    p = root / "packages/utils/package.json"
    pj = json.loads(p.read_text())
    pj["scripts"]["build"] = "vite build"
    write(p, json.dumps(pj))
    s2 = build(root)
    assert s2["ok"] and s2["ran_ids"] == ["ui#build", "utils#build", "web#build"] and s2["skipped_ids"] == ["slow#build"]


def test_X5_critical_path_first(tmp_path):
    root = tmp_path / "uneven"
    gen.generate(10, root, shape="uneven", files=1)            # chain p000..p004 + leaves p005..p009
    r = FakeRunner(root)
    build(root, r, jobs=1)
    assert r.started[0] == "p000"


# ---------------------------------------------------------------- N: how npm is started (Phase 6 root cause fix)
WIN = pytest.mark.skipif(os.name != "nt", reason="the npm.cmd wrapper exists only on Windows")


@WIN
def test_N1_resolve_npm_gives_node_and_npm_cli(monkeypatch):
    je.resolve_npm.cache_clear()
    node, cli = je.resolve_npm()
    assert os.path.basename(node).lower() == "node.exe" and os.path.isfile(node)
    assert cli.replace("\\", "/").endswith("node_modules/npm/bin/npm-cli.js") and os.path.isfile(cli)


@WIN
def test_N2_runner_runs_node_npm_cli_directly(monkeypatch, tmp_path):
    je.resolve_npm.cache_clear()
    node, cli = je.resolve_npm()
    seen = []
    monkeypatch.setattr(je.subprocess, "run",
                        lambda argv, **kw: (seen.append((argv, kw.get("cwd"))), subprocess.CompletedProcess(argv, 0, "", ""))[1])
    assert je.npm_runner(str(tmp_path), "build") == (0, "")
    assert seen == [([node, cli, "run", "build"], str(tmp_path))]      # no cmd.exe, no npm-prefix.js per task


@WIN
def test_N3_npm_is_resolved_once(monkeypatch, tmp_path):
    je.resolve_npm.cache_clear()
    real, prefix_calls = je.subprocess.run, []

    def spy(argv, **kw):
        if any("npm-prefix.js" in str(a) for a in argv):
            prefix_calls.append(argv)
            return real(argv, **kw)
        return subprocess.CompletedProcess(argv, 0, "", "")
    monkeypatch.setattr(je.subprocess, "run", spy)
    for _ in range(3):
        je.npm_runner(str(tmp_path), "build")
    assert len(prefix_calls) <= 1


# ---------------------------------------------------------------- real npm + Turborepo (slow)
REAL = pytest.mark.skipif(os.environ.get("RUN_REAL") != "1", reason="set RUN_REAL=1 for real npm/vite/turbo")


def npm_repo(tmp_path, name):
    out = tmp_path / name
    gen.generate(6, out, shape="layered", files=2, seed=5)
    subprocess.run(["npm.cmd", "install", "--prefer-offline", "--no-audit", "--no-fund"], cwd=out, check=True,
                   capture_output=True)
    return out


def dist_hashes(root):
    return {p.parent.parent.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(Path(root).glob("packages/*/dist/index.js"))}


@REAL
def test_I1_real_npm_build(tmp_path):
    root = npm_repo(tmp_path, "ours")
    s = build(root, runner=je.npm_runner)
    assert s["ok"] and s["ran"] == 7, s.get("failed")
    out = subprocess.run(["node", "packages/app/dist/index.js"], cwd=root, capture_output=True, text=True).stdout
    assert out == (root / "expected_checksum.txt").read_text()
    assert build(root, runner=je.npm_runner)["ran"] == 0


@REAL
def test_I2_same_output_as_turborepo(tmp_path):
    ours = npm_repo(tmp_path, "ours")
    assert build(ours, runner=je.npm_runner)["ok"]
    theirs = npm_repo(tmp_path, "theirs")
    env = dict(os.environ, TURBO_TELEMETRY_DISABLED="1")
    subprocess.run(["npx.cmd", "turbo", "run", "build", "--concurrency=8"], cwd=theirs, env=env, check=True,
                   capture_output=True)
    assert dist_hashes(ours) == dist_hashes(theirs) and len(dist_hashes(ours)) == 7
