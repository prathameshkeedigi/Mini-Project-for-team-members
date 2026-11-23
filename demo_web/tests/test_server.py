"""Server (API) tests. Written before backend/server.py (TDD). IDs refer to docs/REQUIREMENTS_AND_DESIGN.md."""
import os, shutil, time

import pytest
from fastapi.testclient import TestClient

from conftest import CHAIN, CHAIN_FILES, make_project
from backend.projects import Project
from backend.server import create_app


@pytest.fixture
def client(tmp_path):
    src = make_project(tmp_path / "chain", CHAIN, CHAIN_FILES)            # sources and build in one folder
    app = create_app({"chain": Project("chain", src=src, ours=src, ninja=None, edit_files=["a.txt", "b.txt"])})
    with TestClient(app) as c:
        c.root = src
        yield c


def wait_done(c, name="chain", timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        s = c.get(f"/api/status/{name}").json()
        if not s["running"]:
            return s
        time.sleep(0.05)
    raise AssertionError("build did not finish")


# R1
def test_projects_list(client):
    r = client.get("/api/projects").json()
    assert r == [{"name": "chain", "ready": True, "has_ninja": False}]


def test_unknown_project_is_404(client):
    assert client.get("/api/graph/nope").status_code == 404
    assert client.post("/api/build/nope").status_code == 404


# R2, R6
def test_graph(client):
    g = client.get("/api/graph/chain").json()
    assert {t["id"] for t in g["tasks"]} == {"a.o", "b.o", "c.o", "lib.a", "stamp.txt", "app"}
    t = next(t for t in g["tasks"] if t["id"] == "lib.a")
    assert t["inputs"] == ["a.o", "b.o"] and "command" in t and t["layer"] == 1
    assert {"from": "a.o", "to": "lib.a"} in g["edges"]


# R3, R4
def test_build_then_status_has_summary_and_states(client):
    r = client.post("/api/build/chain")
    assert r.status_code == 202
    s = wait_done(client)
    assert s["summary"]["ok"] and s["summary"]["ran"] == 6
    assert s["states"]["app"]["state"] == "ran"
    client.post("/api/build/chain")
    s = wait_done(client)
    assert s["summary"]["ran"] == 0 and s["states"]["app"]["state"] == "skipped"


def test_events_are_streamed_over_websocket(client):
    with client.websocket_connect("/api/events") as ws:
        assert client.post("/api/build/chain").status_code == 202
        seen = []
        while True:
            ev = ws.receive_json()
            seen.append(ev)
            if ev["type"] == "build_end":
                break
    assert seen[0]["type"] == "build_start" and seen[0]["project"] == "chain"
    assert sum(1 for e in seen if e["type"] == "task" and e["state"] == "ran") == 6


# R9
def test_second_build_while_running_is_409(client, tmp_path):
    # make one task slow so the build is surely still running
    p = os.path.join(client.root, "build.ninja")
    text = open(p).read().replace(" cat $out $in\nrule stamp", " slow 1500 $out $in\nrule stamp", 1)
    open(p, "w", newline="\n").write(text)
    assert client.post("/api/build/chain").status_code == 202
    assert client.post("/api/build/chain").status_code == 409
    assert client.post("/api/clean/chain").status_code == 409
    wait_done(client)


# R5
def test_clean(client):
    client.post("/api/build/chain")
    wait_done(client)
    r = client.post("/api/clean/chain").json()
    assert r["removed"] == 6 and not os.path.exists(os.path.join(client.root, "app"))


# R7
def test_files_and_actions(client):
    assert client.get("/api/files/chain").json() == ["a.txt", "b.txt"]
    client.post("/api/build/chain")
    wait_done(client)
    a = os.path.join(client.root, "a.txt")
    original = open(a, "rb").read()

    assert client.post("/api/action/chain", json={"action": "touch", "file": "a.txt"}).status_code == 200
    assert open(a, "rb").read() == original
    client.post("/api/build/chain")
    assert wait_done(client)["summary"]["ran"] == 0

    assert client.post("/api/action/chain", json={"action": "comment", "file": "a.txt"}).status_code == 200
    assert open(a, "rb").read() != original
    client.post("/api/build/chain")
    assert wait_done(client)["summary"]["ran"] == 3                      # a.o, lib.a, app

    assert client.post("/api/action/chain", json={"action": "restore", "file": "a.txt"}).status_code == 200
    assert open(a, "rb").read() == original


@pytest.mark.parametrize("body", [
    {"action": "touch", "file": "../outside.txt"},
    {"action": "touch", "file": "c.txt"},                                   # exists, but not in the allowed list
    {"action": "delete", "file": "a.txt"},                                  # unknown action
])
def test_actions_are_restricted(client, body):
    assert client.post("/api/action/chain", json=body).status_code == 400


def test_restore_without_change_is_ok(client):
    a = os.path.join(client.root, "a.txt")
    before = open(a, "rb").read()
    assert client.post("/api/action/chain", json={"action": "restore", "file": "a.txt"}).status_code == 200
    assert open(a, "rb").read() == before


# R8
@pytest.mark.skipif(shutil.which("ninja") is None, reason="ninja not installed")
def test_ninja_run(tmp_path):
    src = make_project(tmp_path / "s", CHAIN, CHAIN_FILES)
    nin = make_project(tmp_path / "n", CHAIN, CHAIN_FILES)
    app = create_app({"chain": Project("chain", src=src, ours=src, ninja=nin, edit_files=[])})
    with TestClient(app) as c:
        r = c.post("/api/ninja/chain").json()
        assert r["ok"] and r["ran"] == 6 and r["wall_ms"] > 0
        r = c.post("/api/ninja/chain").json()
        assert r["ok"] and r["ran"] == 0
        assert c.post("/api/clean/chain").json()["removed_ninja"] == 6
