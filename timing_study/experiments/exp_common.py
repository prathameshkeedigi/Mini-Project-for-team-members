"""Shared helpers for the root-cause experiments (steps 2-6). Sources that experiments MODIFY are copied
to the scratch folder first, so Build_ninja_proof and inputs/real are never changed."""
import glob, hashlib, json, os, shutil, statistics, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
STUDY = os.path.dirname(HERE)
SCR = os.environ["EXP_SCRATCH"]                       # build folders + copied sources (temporary)
RES = os.path.join(STUDY, "results", "experiments")
ENGINE = os.path.join(STUDY, "proto_engine.py")
CMAKE, NINJA = shutil.which("cmake"), shutil.which("ninja")
os.makedirs(RES, exist_ok=True)
med = lambda xs: round(statistics.median(xs), 3) if xs else None

SOURCES = {   # name -> (original source folder, cmake source sub-folder, programs to run)
    "zlib": (os.path.join(STUDY, "..", "Build_ninja_proof", "projects", "20_zlib"), "", ["example.exe"]),
    "zstd": (os.path.join(STUDY, "inputs", "real", "src", "zstd-1.5.7"), os.path.join("build", "cmake"),
             ["programs/zstd.exe -V"]),
    "synthetic_100": (os.path.join(SCR, "..", "inputs", "s100"), "", ["app.exe"]),
    "synthetic_1000": (os.path.join(SCR, "..", "inputs", "s1000"), "", ["app.exe"]),
    "synthetic_10000": (os.path.join(SCR, "..", "inputs", "s10000"), "", ["app.exe"]),
}


def run(args, cwd=None):
    s = time.perf_counter()
    r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, errors="replace")
    return r, round((time.perf_counter() - s) * 1000, 3)


def src_copy(name):
    """Private copy of the sources (experiments edit files)."""
    orig, sub, _ = SOURCES[name]
    dst = os.path.join(SCR, "src", name)
    if not os.path.isdir(dst):
        shutil.copytree(os.path.abspath(orig), dst, symlinks=True,
                        ignore=shutil.ignore_patterns("cli-tests", "*.zst"))
    return os.path.join(dst, sub)


def configure(src, bdir, extra=()):
    shutil.rmtree(bdir, ignore_errors=True)
    r, _ = run([CMAKE, "-G", "Ninja", "-S", src, "-B", bdir, "-DCMAKE_MAKE_PROGRAM=" + NINJA, *extra])
    if r.returncode:
        raise RuntimeError("configure failed: " + r.stderr[-800:])


def reconfigure(src, bdir, extra=()):
    r, _ = run([CMAKE, "-S", src, "-B", bdir, *extra])
    if r.returncode:
        raise RuntimeError("reconfigure failed: " + r.stderr[-800:])


def ninja(bdir, j=8):
    r, wall = run([NINJA, "-j", str(j), "-d", "stats"], cwd=bdir)
    stats = {}
    for line in r.stdout.splitlines():
        parts = line.rsplit(None, 3)
        if len(parts) == 4 and parts[1].isdigit() and parts[0].strip() != "metric":
            try:
                stats[parts[0].strip()] = float(parts[3])
            except ValueError:
                pass
    return {"ok": r.returncode == 0, "wall_ms": wall, "ran": sum(l.startswith("[") for l in r.stdout.splitlines()),
            "noop": "no work to do" in r.stdout, "stats": stats, "tail": (r.stdout + r.stderr)[-600:]}


def ours(bdir, j=8, *opts):
    r, wall = run([sys.executable, ENGINE, bdir, "-j", str(j), *opts])
    try:
        info = json.loads(r.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        info = {"ok": False, "failed": (r.stdout + r.stderr)[-1500:]}
    info["wall_ms"] = wall
    info["ok"] = bool(info.get("ok")) and r.returncode == 0
    return info


def remove_dbs(bdir):
    for f in glob.glob(os.path.join(bdir, ".*sqlite*")):
        os.remove(f)


def clean(bdir):
    run([NINJA, "-t", "clean"], cwd=bdir)
    remove_dbs(bdir)


def prog_out(bdir, programs):
    out = []
    for prog in programs:
        exe, *args = prog.split()
        r, _ = run([os.path.join(bdir, exe)] + args, cwd=bdir)
        out.append(f"$ {prog} (exit {r.returncode})\n{r.stdout}{r.stderr}")
    return "".join(out)


def out_hashes(bdir):
    """SHA-256 of every build output (.obj .a .dll .exe), keyed by path relative to the build folder."""
    h = {}
    for ext in ("obj", "a", "dll", "exe"):
        for f in glob.glob(os.path.join(bdir, "**", "*." + ext), recursive=True):
            rel = os.path.relpath(f, bdir).replace("\\", "/")
            if "CompilerId" in rel or rel.startswith("CMakeFiles/CMakeScratch") or "/rt_" in rel:
                continue
            h[rel] = hashlib.sha256(open(f, "rb").read()).hexdigest()
    return h


def save(name, data):
    path = os.path.join(RES, name + ".json")
    json.dump(data, open(path, "w"), indent=1)
    return path
