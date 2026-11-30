"""Tests for gen_js_monorepo.py, written BEFORE the generator (TDD). IDs G1-G8 match TURBOREPO_BUILDING.md 4.3."""
import graphlib, hashlib, json, os, re, shutil, subprocess, sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import gen_js_monorepo as gen  # noqa: E402


def make(tmp_path, n, shape, files=3, seed=1, name="repo"):
    out = tmp_path / name
    gen.generate(n, out, shape=shape, files=files, seed=seed)
    return out


def packages(out):
    """{name: (package.json dict, folder)} for every package in the repo."""
    res = {}
    for d in sorted((out / "packages").iterdir()):
        pj = json.loads((d / "package.json").read_text())
        res[pj["name"]] = (pj, d)
    return res


def deps(pj):
    return sorted(pj.get("dependencies", {}))


def longest_chain(pk, exclude_app=True):
    memo = {}
    def depth(n):
        if n not in memo:
            memo[n] = 1 + max((depth(d) for d in deps(pk[n][0])), default=0)
        return memo[n]
    return max(depth(n) for n in pk if not (exclude_app and n == "app"))


# G1
def test_root_files(tmp_path):
    out = make(tmp_path, 4, "chain")
    root = json.loads((out / "package.json").read_text())
    assert root["workspaces"] == ["packages/*"]
    assert root["packageManager"] == "npm@10.9.3"
    assert root["devDependencies"] == {"turbo": "2.11.13", "vite": "8.4.0"}
    turbo = json.loads((out / "turbo.json").read_text())
    assert turbo["tasks"]["build"] == {"dependsOn": ["^build"], "outputs": ["dist/**"]}
    assert (out / ".gitignore").read_text().split() == ["node_modules", "dist", ".turbo"]


# G2
def test_package_count_and_names(tmp_path):
    pk = packages(make(tmp_path, 5, "wide"))
    assert sorted(pk) == ["app", "p000", "p001", "p002", "p003", "p004"]
    for name, (pj, _) in pk.items():
        assert pj["version"] == "1.0.0" and pj["type"] == "module"
        assert pj["main"] == "dist/index.js" and pj["scripts"] == {"build": "vite build"}


# G3
@pytest.mark.parametrize("shape", ["chain", "wide", "uneven", "layered"])
def test_graph_is_dag_pointing_backwards(tmp_path, shape):
    pk = packages(make(tmp_path, 12, shape))
    order = {n: i for i, n in enumerate(sorted(n for n in pk if n != "app"))}
    for name, (pj, _) in pk.items():
        for d in deps(pj):
            assert d in pk
            if name != "app":
                assert order[d] < order[name], f"{name} -> {d} points forward"
            assert d != "app"
    ts = graphlib.TopologicalSorter({n: deps(pj) for n, (pj, _) in pk.items()})
    assert list(ts.static_order())[-1] == "app"


# G4
def test_shape_chain(tmp_path):
    pk = packages(make(tmp_path, 6, "chain"))
    assert deps(pk["p000"][0]) == []
    for i in range(1, 6):
        assert deps(pk[f"p{i:03d}"][0]) == [f"p{i - 1:03d}"]
    assert deps(pk["app"][0]) == ["p005"]
    assert longest_chain(pk) == 6


def test_shape_wide(tmp_path):
    pk = packages(make(tmp_path, 6, "wide"))
    assert all(deps(pk[f"p{i:03d}"][0]) == [] for i in range(6))
    assert deps(pk["app"][0]) == [f"p{i:03d}" for i in range(6)]


def test_shape_uneven(tmp_path):
    pk = packages(make(tmp_path, 10, "uneven"))
    assert longest_chain(pk) == 5                       # one chain of n/2
    leaves = [n for n in pk if n != "app" and not deps(pk[n][0])
              and not any(n in deps(pj) for m, (pj, _) in pk.items() if m != "app")]
    assert len(leaves) == 5                             # n/2 independent packages
    users = {d for n, (pj, _) in pk.items() if n != "app" for d in deps(pj)}
    assert deps(pk["app"][0]) == sorted(n for n in pk if n != "app" and n not in users)


def test_shape_layered(tmp_path):
    out = make(tmp_path, 20, "layered", seed=3)
    pk = packages(out)
    layers = json.loads((out / "layers.json").read_text())   # [[names in layer 0], [layer 1], ...]
    assert sorted(sum(layers, [])) == sorted(n for n in pk if n != "app")
    assert len(layers) >= 2
    assert all(deps(pk[n][0]) == [] for n in layers[0])
    for k in range(1, len(layers)):
        for n in layers[k]:
            d = deps(pk[n][0])
            assert 1 <= len(d) <= 2 and set(d) <= set(layers[k - 1])


# G5
@pytest.mark.parametrize("shape", ["chain", "uneven", "layered"])
def test_imports_match_dependencies(tmp_path, shape):
    pk = packages(make(tmp_path, 12, shape))
    for name, (pj, d) in pk.items():
        src = (d / "src" / "index.js").read_text()
        imported = sorted(re.findall(r"from '(p\d{3})'", src))
        assert imported == deps(pj), name


# G6
def tree_hash(out):
    h = hashlib.sha256()
    for p in sorted(out.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(out)).replace("\\", "/").encode() + b"\0" + p.read_bytes())
    return h.hexdigest()


def test_same_seed_same_files_different_seed_differs(tmp_path):
    a = make(tmp_path, 15, "layered", seed=7, name="a")
    b = make(tmp_path, 15, "layered", seed=7, name="b")
    c = make(tmp_path, 15, "layered", seed=8, name="c")
    assert tree_hash(a) == tree_hash(b)
    assert tree_hash(a) != tree_hash(c)


# G7
def test_files_per_package(tmp_path):
    pk = packages(make(tmp_path, 3, "chain", files=4))
    for name, (pj, d) in pk.items():
        srcs = sorted(p.name for p in (d / "src").iterdir())
        assert len(srcs) == 5 and "index.js" in srcs, (name, srcs)
        assert (d / "vite.config.js").exists()


def test_expected_checksum_written(tmp_path):
    out = make(tmp_path, 5, "layered")
    assert re.fullmatch(r"checksum=\d+\n", (out / "expected_checksum.txt").read_text())


# G8 - real build: needs network/npm cache, takes ~30 s
@pytest.mark.skipif(os.environ.get("RUN_REAL") != "1", reason="set RUN_REAL=1 for the real npm + turbo build")
def test_real_build_prints_expected_checksum(tmp_path):
    out = make(tmp_path, 6, "layered", files=2, seed=5)
    env = dict(os.environ, TURBO_TELEMETRY_DISABLED="1")
    subprocess.run(["npm.cmd", "install", "--prefer-offline", "--no-audit", "--no-fund"], cwd=out, env=env, check=True,
                   capture_output=True)
    r = subprocess.run(["npx.cmd", "turbo", "run", "build", "--concurrency=8"], cwd=out, env=env,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    got = subprocess.run(["node", "packages/app/dist/index.js"], cwd=out, capture_output=True, text=True, check=True)
    assert got.stdout == (out / "expected_checksum.txt").read_text()
