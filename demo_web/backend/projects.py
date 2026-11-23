"""Demo projects and their folders.

Each project gets its own private copy of the sources (the demo edits files), and two build folders made by
CMake (-G Ninja) from that same copy: 'ours' (built by our engine) and 'ninja' (built by Ninja, for comparison).

  python -m backend.projects setup            copy sources + configure both build folders (once, ~1 min)
"""
import os, shutil, subprocess, sys
from dataclasses import dataclass, field

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                                  # demo_web
MINI = os.path.dirname(ROOT)                                  # Mini_project
WORKSPACE = os.path.join(ROOT, "workspace")


@dataclass
class Project:
    name: str
    src: str                      # folder whose files the demo actions may change
    ours: str                     # build folder for our engine
    ninja: str | None             # build folder for Ninja (None = no comparison)
    edit_files: list = field(default_factory=list)   # files (relative to src) offered for the demo actions

    def ready(self):
        return os.path.isfile(os.path.join(self.ours, "build.ninja"))


# name -> (original sources, CMake source sub-folder, files offered for the demo actions)
SOURCES = {
    "zlib": (os.path.join(MINI, "Build_ninja_proof", "projects", "20_zlib"), "",
             ["adler32.c", "crc32.c", "deflate.c", "inflate.c", "trees.c", "zutil.c", "zutil.h", "zlib.h"]),
    "zstd": (os.path.join(MINI, "timing_study", "inputs", "real", "src", "zstd-1.5.7"), os.path.join("build", "cmake"),
             ["lib/compress/zstd_fast.c", "lib/compress/zstd_lazy.c", "lib/common/xxhash.c",
              "lib/decompress/zstd_decompress.c", "programs/fileio.c", "lib/common/mem.h", "lib/zstd.h"]),
}


def default_projects():
    out = {}
    for name, (_, _, files) in SOURCES.items():
        base = os.path.join(WORKSPACE, name)
        out[name] = Project(name, src=os.path.join(base, "src"), ours=os.path.join(base, "ours"),
                            ninja=os.path.join(base, "ninja"), edit_files=files)
    return out


def setup(name, log=print):
    orig, sub, _ = SOURCES[name]
    p = default_projects()[name]
    if not os.path.isdir(p.src):
        log(f"[{name}] copying sources")
        shutil.copytree(orig, p.src, ignore=shutil.ignore_patterns("cli-tests", "*.zst", ".git"))
    cmake, ninja = shutil.which("cmake"), shutil.which("ninja")
    for b in (p.ours, p.ninja):
        if os.path.isfile(os.path.join(b, "build.ninja")):
            log(f"[{name}] {os.path.basename(b)}: already configured")
            continue
        log(f"[{name}] configuring {os.path.basename(b)}")
        r = subprocess.run([cmake, "-G", "Ninja", "-S", os.path.join(p.src, sub), "-B", b,
                            "-DCMAKE_MAKE_PROGRAM=" + ninja], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"cmake failed for {name}: {r.stderr[-800:]}")
    missing = [f for f in p.edit_files if not os.path.isfile(os.path.join(p.src, f))]
    if missing:
        raise RuntimeError(f"{name}: demo files missing: {missing}")
    log(f"[{name}] ready")


if __name__ == "__main__":
    if sys.argv[1:] != ["setup"]:
        sys.exit(__doc__)
    for n in SOURCES:
        setup(n)
