"""Engine tests. Written before backend/engine.py (TDD). IDs refer to docs/REQUIREMENTS_AND_DESIGN.md."""
import os, shutil, sqlite3, subprocess

import pytest

from conftest import make_project, ran, touch_later, write, TOOL
from backend.engine import Engine, EngineError


def build(eng, root, **kw):
    events = []
    res = eng.build(root, jobs=kw.pop("jobs", 8), on_event=events.append, **kw)
    return res, events


# ---------------------------------------------------------------- graph (R2)
def test_graph_has_real_tasks_and_dependency_edges(chain):
    g = Engine().load_graph(chain)
    ids = sorted(t["id"] for t in g["tasks"])
    assert ids == ["a.o", "app", "b.o", "c.o", "lib.a", "stamp.txt"]       # phony 'all' is not a task
    edges = {(e["from"], e["to"]) for e in g["edges"]}
    assert edges == {("a.o", "lib.a"), ("b.o", "lib.a"), ("lib.a", "app"), ("c.o", "app"), ("stamp.txt", "app")}
    by = {t["id"]: t for t in g["tasks"]}
    assert by["a.o"]["layer"] == 0 and by["lib.a"]["layer"] == 1 and by["app"]["layer"] == 2
    assert "cat a.o a.txt" in by["a.o"]["command"].replace('"', "")
    assert by["lib.a"]["inputs"] == ["a.o", "b.o"]


# ---------------------------------------------------------------- C1, C2
def test_clean_build_runs_everything_in_dependency_order(chain):
    eng = Engine()
    res, _ = build(eng, chain)
    assert res["ok"] and res["ran"] == 6 and res["skipped"] == 0
    order = ran(chain)
    assert sorted(order) == ["a.o", "app", "b.o", "c.o", "lib.a", "stamp.txt"]
    assert order.index("lib.a") > max(order.index("a.o"), order.index("b.o"))
    assert order.index("app") > max(order.index("lib.a"), order.index("c.o"), order.index("stamp.txt"))
    assert open(os.path.join(chain, "app")).read() == "A\nB\nC\n"


def test_second_build_runs_nothing(chain):
    eng = Engine()
    build(eng, chain)
    ran(chain)
    res, _ = build(eng, chain)
    assert res["ok"] and res["ran"] == 0 and res["skipped"] == 6
    assert ran(chain) == []


def test_new_engine_instance_also_runs_nothing(chain):
    build(Engine(), chain)                                  # state must be in the database, not in memory
    ran(chain)
    res, _ = build(Engine(), chain)
    assert res["ran"] == 0


# ---------------------------------------------------------------- C3
def test_touch_only_runs_nothing(chain):
    eng = Engine()
    build(eng, chain)
    ran(chain)
    touch_later(os.path.join(chain, "a.txt"))
    res, _ = build(eng, chain)
    assert res["ran"] == 0 and ran(chain) == []


def test_branch_switch_same_bytes_runs_nothing(chain):
    eng = Engine()
    build(eng, chain)
    ran(chain)
    p = os.path.join(chain, "b.txt")
    write(p, "OTHER BRANCH\n")
    write(p, "B\n")
    touch_later(p)
    res, _ = build(eng, chain)
    assert res["ran"] == 0


# ---------------------------------------------------------------- C4
def test_content_change_reruns_only_its_chain(chain):
    eng = Engine()
    build(eng, chain)
    ran(chain)
    write(os.path.join(chain, "a.txt"), "A2\n")
    touch_later(os.path.join(chain, "a.txt"))
    res, _ = build(eng, chain)
    assert sorted(ran(chain)) == ["a.o", "app", "lib.a"]
    assert res["ran"] == 3 and res["skipped"] == 3
    assert open(os.path.join(chain, "app")).read() == "A2\nB\nC\n"


def test_dependent_skipped_when_rebuilt_input_has_same_content(tmp_path):
    manifest = """rule cat
  command = $TOOL cat $out $in
build mid: cat y.txt
build top: cat mid
default top
"""
    root = make_project(tmp_path / "p", manifest, {"y.txt": "Y\n"})
    eng = Engine()
    build(eng, root)
    ran(root)
    # force 'mid' to rerun by deleting its output; it produces the same bytes, so 'top' must be skipped
    os.remove(os.path.join(root, "mid"))
    res, _ = build(eng, root)
    assert ran(root) == ["mid"] and res["ran"] == 1 and res["skipped"] == 1


# ---------------------------------------------------------------- C6
def test_missing_output_reruns_task(chain):
    eng = Engine()
    build(eng, chain)
    ran(chain)
    os.remove(os.path.join(chain, "c.o"))
    res, _ = build(eng, chain)
    assert ran(chain) == ["c.o"]                            # same bytes again -> app is skipped


def test_command_change_reruns_task(chain):
    eng = Engine()
    build(eng, chain)
    ran(chain)
    p = os.path.join(chain, "build.ninja")
    old = f"rule stamp\n  command = {TOOL} cat $out $in\n"
    text = open(p).read()
    assert old in text
    write(p, text.replace(old, f"rule stamp\n  command = {TOOL} cat $out $in s.txt\n"))
    res, _ = build(eng, chain)
    assert ran(chain) == ["stamp.txt"]                     # app depends on it only order-only (C7)


# ---------------------------------------------------------------- C7
def test_order_only_change_does_not_rerun_dependent(chain):
    eng = Engine()
    build(eng, chain)
    ran(chain)
    write(os.path.join(chain, "s.txt"), "S2\n")
    touch_later(os.path.join(chain, "s.txt"))
    build(eng, chain)
    assert ran(chain) == ["stamp.txt"]


# ---------------------------------------------------------------- C5 (header from depfile)
def test_header_from_depfile_change_reruns(tmp_path):
    manifest = """rule cc
  command = $TOOL catd $out $out.d $in -- h.h
  depfile = $out.d
build m.o: cc m.c
default m.o
"""
    root = make_project(tmp_path / "p", manifest, {"m.c": "M\n", "h.h": "H\n"})
    eng = Engine()
    build(eng, root)
    ran(root)
    touch_later(os.path.join(root, "h.h"))
    build(eng, root)
    assert ran(root) == []                                  # time only
    write(os.path.join(root, "h.h"), "H2\n")
    touch_later(os.path.join(root, "h.h"))
    build(eng, root)
    assert ran(root) == ["m.o"]


@pytest.mark.skipif(shutil.which("gcc") is None, reason="gcc not installed")
def test_real_gcc_header_change_reruns_and_program_works(tmp_path):
    manifest = """rule cc
  command = gcc -MD -MF $out.d -c $in -o $out
  depfile = $out.d
rule link
  command = gcc $in -o $out
build main.o: cc main.c
build add.o: cc add.c
build app.exe: link main.o add.o
default app.exe
"""
    files = {"add.h": "#define BASE 40\nint add(int a, int b);\n",
             "add.c": '#include "add.h"\nint add(int a, int b) { return a + b + BASE - 40; }\n',
             "main.c": '#include <stdio.h>\n#include "add.h"\nint main(void) { printf("%d\\n", add(1, BASE)); return 0; }\n'}
    root = make_project(tmp_path / "c", manifest, files)
    eng = Engine()
    res, _ = build(eng, root)
    assert res["ok"] and res["ran"] == 3
    out = lambda: subprocess.run([os.path.join(root, "app.exe")], capture_output=True, text=True).stdout.strip()
    assert out() == "41"
    write(os.path.join(root, "add.h"), "#define BASE 50\nint add(int a, int b);\n")
    touch_later(os.path.join(root, "add.h"))
    res, _ = build(eng, root)
    assert res["ran"] == 3                                  # both .c include add.h, then the link
    assert out() == "61"                                    # add(1, 50) = 1 + 50 + 50 - 40
    res, _ = build(eng, root)
    assert res["ran"] == 0


# ---------------------------------------------------------------- C8
def test_failure_stops_and_is_retried(tmp_path):
    manifest = """rule cat
  command = $TOOL cat $out $in
rule bad
  command = $TOOL fail
build ok1: cat x.txt
build broken: bad x.txt
build top: cat ok1 broken
default top
"""
    root = make_project(tmp_path / "p", manifest, {"x.txt": "X\n"})
    eng = Engine()
    res, events = build(eng, root, jobs=1)
    assert not res["ok"]
    assert res["failed"]["id"] == "broken" and "failing on purpose" in res["failed"]["output"]
    assert not os.path.exists(os.path.join(root, "top"))
    assert any(e["type"] == "task" and e["id"] == "broken" and e["state"] == "failed" for e in events)
    first = ran(root)
    res, _ = build(eng, root, jobs=1)
    assert not res["ok"] and res["failed"]["id"] == "broken"   # retried (still fails)
    second = ran(root)
    # 'fail' does not log; ok1 runs exactly once over the two builds, 'top' never runs
    assert sorted(first + second) == ["ok1"]


# ---------------------------------------------------------------- C9
@pytest.mark.parametrize("manifest, msg", [
    ("rule c\n  command = x\nbuild a: c b\nbuild b: c a\ndefault a\n", "cycle"),
    ("rule c\n  command = x\nbuild a: c s\nbuild a: c s\ndefault a\n", "multiple rules generate"),
    ("rule c\n  command = x\nbuild a: c nothere.txt\ndefault a\n", "missing and no known rule"),
])
def test_bad_graph_is_rejected_before_running(tmp_path, manifest, msg):
    root = make_project(tmp_path / "p", manifest, {"s": "s"})
    with pytest.raises(EngineError, match=msg):
        Engine().build(root, jobs=2)


# ---------------------------------------------------------------- R3 events, R4 summary
def test_events_and_summary(chain):
    eng = Engine()
    res, events = build(eng, chain)
    assert events[0]["type"] == "build_start" and events[0]["tasks"] == 6
    assert events[-1]["type"] == "build_end" and events[-1]["summary"]["ran"] == 6
    states = [(e["id"], e["state"]) for e in events if e["type"] == "task"]
    for tid in ("a.o", "b.o", "c.o", "lib.a", "app", "stamp.txt"):
        assert states.index((tid, "running")) < states.index((tid, "ran"))
    assert all("ms" in e for e in events if e["type"] == "task" and e["state"] == "ran")
    for k in ("parse", "check", "run", "total"):
        assert k in res["ms"]
    assert res["parse_cache_hit"] is False
    res, events = build(eng, chain)
    assert res["parse_cache_hit"] is True
    assert sorted(e["id"] for e in events if e["type"] == "task" and e["state"] == "skipped") == \
        ["a.o", "app", "b.o", "c.o", "lib.a", "stamp.txt"]


# ---------------------------------------------------------------- parse cache
def test_parse_cache_invalidated_when_included_file_changes(tmp_path):
    root = make_project(tmp_path / "p", "include rules.ninja\nbuild o: cat i\ndefault o\n", {"i": "I\n"})
    write(os.path.join(root, "rules.ninja"), f"rule cat\n  command = {TOOL} cat $out $in\n")
    eng = Engine()
    assert eng.load_graph(root)["parse_cache_hit"] is False
    assert eng.load_graph(root)["parse_cache_hit"] is True
    write(os.path.join(root, "rules.ninja"), f"rule cat\n  command = {TOOL} cat $out $in i\n")
    g = eng.load_graph(root)
    assert g["parse_cache_hit"] is False and g["tasks"][0]["command"].endswith("cat o i i")


# ---------------------------------------------------------------- scheduler: critical path first
def test_critical_path_task_starts_first_with_one_job(tmp_path):
    manifest = """rule cat
  command = $TOOL cat $out $in
build short: cat s.txt
build l1: cat l.txt
build l2: cat l1
build l3: cat l2
build top: cat short l3
default top
"""
    root = make_project(tmp_path / "p", manifest, {"s.txt": "s", "l.txt": "l"})
    build(Engine(), root, jobs=1)
    assert ran(root)[0] == "l1"                              # 'short' is listed first but has the shorter chain


# ---------------------------------------------------------------- store: WAL
def test_database_uses_wal(chain):
    build(Engine(), chain)
    con = sqlite3.connect(os.path.join(chain, Engine.DB_NAME))
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    con.close()


# ---------------------------------------------------------------- server use: no shared working folder
def test_build_does_not_depend_on_or_change_the_process_working_folder(tmp_path):
    """The web server answers other requests while a build runs; the build must not use os.chdir."""
    import threading, time as _t
    slow = """rule slow
  command = $TOOL slow 1500 $out $in
rule cat
  command = $TOOL cat $out $in
build s.out: slow s.txt
build t.out: cat s.out
default t.out
"""
    a = make_project(tmp_path / "a", slow, {"s.txt": "S\n"})
    b = make_project(tmp_path / "b", "rule cat\n  command = $TOOL cat $out $in\nbuild o: cat i\ndefault o\n", {"i": "I\n"})
    eng, other = Engine(), Engine()
    start = os.getcwd()
    res = {}
    th = threading.Thread(target=lambda: res.update(eng.build(a, jobs=2)))
    th.start()
    _t.sleep(0.6)                                           # build of 'a' is now running its slow task
    assert os.getcwd() == start
    os.chdir(b)                                             # another request changes the folder meanwhile
    try:
        other.load_graph(b)
        _t.sleep(0.2)
    finally:
        os.chdir(start)
    th.join()
    assert res["ok"] and res["ran"] == 2
    assert open(os.path.join(a, "t.out")).read() == "S\n"
    assert not os.path.exists(os.path.join(b, "s.out")) and not os.path.exists(os.path.join(b, "t.out"))


# ---------------------------------------------------------------- R5 clean
def test_clean_keeps_generator_outputs(tmp_path):
    """CMake's build.ninja regenerates itself (rule with generator = 1). Ninja's clean keeps those outputs."""
    manifest = """rule gen
  command = cmake-would-run-here
  generator = 1
rule cat
  command = $TOOL cat $out $in
build build.ninja: gen CMakeLists.txt
build o: cat i
default o
"""
    root = make_project(tmp_path / "p", manifest, {"i": "I\n", "CMakeLists.txt": "x"})
    eng = Engine()
    build(eng, root)
    assert eng.clean(root) == 1
    assert os.path.exists(os.path.join(root, "build.ninja")) and not os.path.exists(os.path.join(root, "o"))


def test_clean_removes_outputs_then_build_reruns(chain):
    eng = Engine()
    build(eng, chain)
    ran(chain)
    removed = eng.clean(chain)
    assert removed == 6 and not os.path.exists(os.path.join(chain, "app"))
    res, _ = build(eng, chain)
    assert res["ran"] == 6
