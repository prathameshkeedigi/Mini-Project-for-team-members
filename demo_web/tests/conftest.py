import os, sys, time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))                  # so "import backend" works
TOOL = f'"{sys.executable}" "{os.path.join(HERE, "tool.py")}"'


def write(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", newline="\n") as f:
        f.write(text)


def make_project(root, manifest, files):
    """Create a build folder with build.ninja (manifest; '$TOOL' is replaced) and the given source files."""
    for rel, text in files.items():
        write(os.path.join(root, rel), text)
    write(os.path.join(root, "build.ninja"), manifest.replace("$TOOL", TOOL))
    return str(root)


def ran(root):
    """Outputs that ran since the last call, in start order (reads and clears runlog/)."""
    d = os.path.join(root, "runlog")
    if not os.path.isdir(d):
        return []
    out = []
    for name in sorted(os.listdir(d)):
        out.append(open(os.path.join(d, name)).read())
        os.remove(os.path.join(d, name))
    return out


def touch_later(path):
    """Change only the modification time (2 s later than now), content stays the same."""
    t = time.time() + 2
    os.utime(path, (t, t))


# chain: a.txt -> a.o -> lib.a -> app ; b.txt -> b.o -> lib.a ; c.txt -> c.o -> app (order-only: stamp)
CHAIN = """rule cat
  command = $TOOL cat $out $in
rule stamp
  command = $TOOL cat $out $in
build a.o: cat a.txt
build b.o: cat b.txt
build c.o: cat c.txt
build lib.a: cat a.o b.o
build stamp.txt: stamp s.txt
build app: cat lib.a c.o || stamp.txt
build all: phony app
default all
"""
CHAIN_FILES = {"a.txt": "A\n", "b.txt": "B\n", "c.txt": "C\n", "s.txt": "S\n"}


@pytest.fixture
def chain(tmp_path):
    return make_project(tmp_path / "chain", CHAIN, CHAIN_FILES)
