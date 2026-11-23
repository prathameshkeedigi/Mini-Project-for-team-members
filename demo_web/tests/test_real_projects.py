"""Acceptance test on the real demo projects (zlib, zstd) in demo_web/workspace. Slow (~2 min), so opt-in:
    set RUN_REAL=1 and run: python -m pytest tests/test_real_projects.py
Our engine and Ninja build the same sources in separate folders; the programs must behave the same."""
import filecmp, os, shutil, subprocess, time

import pytest

from backend.engine import Engine
from backend.projects import default_projects

pytestmark = pytest.mark.skipif(os.environ.get("RUN_REAL") != "1", reason="set RUN_REAL=1")
NINJA = shutil.which("ninja")


def ninja(b):
    r = subprocess.run([NINJA, "-j", "8"], cwd=b, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-1500:]


def check_zlib(b):
    r = subprocess.run([os.path.join(b, "example.exe")], cwd=b, capture_output=True, text=True)
    assert r.returncode == 0
    return r.stdout


def check_zstd(b, tmp, src):
    exe = os.path.join(b, "programs", "zstd.exe")
    data = os.path.join(tmp, "data.bin")                  # same input for both builds
    with open(data, "wb") as f:
        f.write(open(os.path.join(src, "lib", "zstd.h"), "rb").read() * 20)
    name = os.path.basename(b)
    z, back = os.path.join(tmp, f"{name}.zst"), os.path.join(tmp, f"{name}.out")
    assert subprocess.run([exe, "-q", "-f", "-19", data, "-o", z]).returncode == 0
    assert subprocess.run([exe, "-q", "-f", "-d", z, "-o", back]).returncode == 0
    assert filecmp.cmp(data, back, shallow=False)
    return open(z, "rb").read()                       # compressed bytes: must be equal for both builds


@pytest.mark.parametrize("name", ["zlib", "zstd"])
def test_real_project_same_result_as_ninja(name, tmp_path):
    p = default_projects()[name]
    assert p.ready(), "run: python -m backend.projects setup"
    eng = Engine()
    eng.clean(p.ours)
    subprocess.run([NINJA, "-t", "clean"], cwd=p.ninja, capture_output=True)

    res = eng.build(p.ours, jobs=8)
    assert res["ok"], res["failed"]
    assert res["ran"] == res["tasks"]
    ninja(p.ninja)

    if name == "zlib":
        assert check_zlib(p.ours) == check_zlib(p.ninja)
    else:
        assert check_zstd(p.ours, str(tmp_path), p.src) == check_zstd(p.ninja, str(tmp_path), p.src)

    assert eng.build(p.ours, jobs=8)["ran"] == 0                          # nothing changed
    f = os.path.join(p.src, p.edit_files[0])
    t = time.time() + 2
    os.utime(f, (t, t))
    assert eng.build(p.ours, jobs=8)["ran"] == 0                          # time only
