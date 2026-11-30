"""Tests for js_web/backend/app.py, written BEFORE the app (TDD). IDs match TURBOREPO_BUILDING.md 7.2."""
import hashlib, json, os, sqlite3, sys, time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from backend.app import create_app  # noqa: E402

PW = "correct-horse-1"


def write(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")


def make_repo(root):
    """A 3-package chain monorepo (utils <- ui <- web)."""
    write(root / "package.json", json.dumps({"name": "r", "private": True, "workspaces": ["packages/*"]}))
    write(root / "turbo.json", json.dumps({"tasks": {"build": {"dependsOn": ["^build"], "outputs": ["dist/**"]}}}))
    for name, dep in (("utils", None), ("ui", "utils"), ("web", "ui")):
        pj = {"name": name, "version": "1.0.0", "scripts": {"build": "vite build"}}
        if dep:
            pj["dependencies"] = {dep: "1.0.0"}
        write(root / "packages" / name / "package.json", json.dumps(pj))
        write(root / "packages" / name / "src" / "index.js", f"// {name}\n")


class FakeRunner:
    """Stands in for `npm run build`: writes dist/index.js. `sleep` makes builds slow enough to test 409."""

    def __init__(self, sleep=0.0):
        self.sleep = sleep

    def __call__(self, pkg_dir, task):
        time.sleep(self.sleep)
        write(Path(pkg_dir) / "dist" / "index.js", "built\n")
        return 0, "built"


def fake_turbo(root):
    return 0, "Tasks:    3 successful, 3 total\nCached:    1 cached, 3 total\n"


@pytest.fixture
def env(tmp_path):
    proots = tmp_path / "projects"
    make_repo(proots / "demo")
    make_repo(proots / "group" / "second")
    (proots / "notarepo").mkdir(parents=True)
    write(proots / "notarepo" / "package.json", "{}")
    runner = FakeRunner()
    app = create_app(data_dir=tmp_path / "data", projects_root=proots, runner=runner, turbo_runner=fake_turbo)
    return app, proots, runner, tmp_path


def client(app):
    return TestClient(app)


def signup(c, user="alice", pw=PW):
    assert c.post("/api/register", json={"username": user, "password": pw}).status_code == 201
    r = c.post("/api/login", json={"username": user, "password": pw})
    assert r.status_code == 200
    return r


def add(c, path="demo"):
    r = c.post("/api/projects", json={"path": path})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def wait_done(c, pid, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        s = c.get(f"/api/projects/{pid}/status").json()
        if not s["running"]:
            return s
        time.sleep(0.05)
    raise AssertionError("build did not finish")


# ---------------------------------------------------------------- A: login
def test_A1_register_login_me(env):
    app = env[0]
    with client(app) as c:
        r = signup(c)
        cookie = r.headers["set-cookie"].lower()
        assert "session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie
        assert c.get("/api/me").json() == {"username": "alice"}


def test_A2_password_is_hashed(env):
    app, _, _, tmp = env
    with client(app) as c:
        signup(c)
    db = sqlite3.connect(tmp / "data" / "app.sqlite")
    rows = db.execute("SELECT * FROM users").fetchall()
    username, pw_hash, salt = db.execute("SELECT username, pw_hash, salt FROM users").fetchone()
    db.close()
    assert all(PW not in str(v) for row in rows for v in row)
    assert pw_hash == hashlib.scrypt(PW.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()


def test_A3_wrong_password_and_unknown_user_same_401(env):
    with client(env[0]) as c:
        signup(c)
        a = c.post("/api/login", json={"username": "alice", "password": "wrong-password"})
        b = c.post("/api/login", json={"username": "nobody", "password": "wrong-password"})
    assert a.status_code == b.status_code == 401 and a.json() == b.json()


@pytest.mark.parametrize("user,pw,code", [("bo", PW, 400), ("bad name!", PW, 400), ("bob", "short", 400)])
def test_A4_bad_input(env, user, pw, code):
    with client(env[0]) as c:
        assert c.post("/api/register", json={"username": user, "password": pw}).status_code == code


def test_A4_duplicate_username(env):
    with client(env[0]) as c:
        signup(c)
        assert c.post("/api/register", json={"username": "alice", "password": PW}).status_code == 409


def test_A5_login_required(env):
    with client(env[0]) as c:
        for method, url in (("GET", "/api/me"), ("GET", "/api/projects"), ("GET", "/api/available"),
                            ("POST", "/api/projects"), ("GET", "/api/projects/1/graph"),
                            ("POST", "/api/projects/1/build"), ("POST", "/api/projects/1/turbo"),
                            ("GET", "/api/projects/1/history")):
            assert c.request(method, url, json={}).status_code == 401, url
        with pytest.raises(Exception):
            with c.websocket_connect("/api/events") as ws:
                ws.receive_json()


def test_A6_logout_ends_session(env):
    with client(env[0]) as c:
        signup(c)
        token = c.cookies.get("session")
        assert c.post("/api/logout").status_code == 200
        c.cookies.set("session", token)                    # even if the old cookie is sent again
        assert c.get("/api/me").status_code == 401


# ---------------------------------------------------------------- P: projects
def test_P1_available_lists_only_monorepos(env):
    with client(env[0]) as c:
        signup(c)
        assert sorted(c.get("/api/available").json()) == ["demo", "group/second"]


@pytest.mark.parametrize("path", ["../", "..", "notarepo", "C:/Windows", "demo/../../x", "nope"])
def test_P2_add_only_allowed(env, path):
    with client(env[0]) as c:
        signup(c)
        assert c.post("/api/projects", json={"path": path}).status_code == 400


def test_P2_add_and_list(env):
    with client(env[0]) as c:
        signup(c)
        pid = add(c, "demo")
        assert c.post("/api/projects", json={"path": "demo"}).status_code == 409
        assert c.get("/api/projects").json() == [{"id": pid, "name": "demo", "path": "demo"}]


def test_P3_other_users_project_is_404(env):
    app = env[0]
    with client(app) as a, client(app) as b:
        signup(a, "alice")
        pid = add(a)
        signup(b, "bob")
        assert b.get("/api/projects").json() == []
        for method, url in (("GET", f"/api/projects/{pid}/graph"), ("POST", f"/api/projects/{pid}/build"),
                            ("POST", f"/api/projects/{pid}/turbo"), ("GET", f"/api/projects/{pid}/files"),
                            ("GET", f"/api/projects/{pid}/history"), ("GET", f"/api/projects/{pid}/status")):
            assert b.request(method, url).status_code == 404, url


def test_P4_graph(env):
    with client(env[0]) as c:
        signup(c)
        pid = add(c)
        g = c.get(f"/api/projects/{pid}/graph").json()
        assert sorted(t["id"] for t in g["tasks"]) == ["ui#build", "utils#build", "web#build"]
        assert sorted((e["from"], e["to"]) for e in g["edges"]) == [("ui#build", "web#build"), ("utils#build", "ui#build")]


# ---------------------------------------------------------------- B: build
def test_B1_build_events_history_and_409(env):
    app, _, runner, _ = env
    with client(app) as c:
        signup(c)
        pid = add(c)
        with c.websocket_connect("/api/events") as ws:
            assert c.post(f"/api/projects/{pid}/build").status_code == 202
            seen = []
            while True:
                ev = ws.receive_json()
                seen.append(ev)
                if ev["type"] == "build_end":
                    break
        assert seen[0] == {**seen[0], "type": "build_start", "project": pid}
        assert sum(1 for e in seen if e["type"] == "task" and e["state"] == "ran") == 3
        wait_done(c, pid)
        h = c.get(f"/api/projects/{pid}/history").json()
        assert len(h) == 1 and h[0]["tool"] == "ours" and h[0]["ok"] and h[0]["ran"] == 3 and h[0]["ms"] > 0
        runner.sleep = 0.3
        assert c.post(f"/api/projects/{pid}/build").status_code == 202
        assert c.post(f"/api/projects/{pid}/build").status_code == 409
        wait_done(c, pid)


def test_B2_events_only_to_owner(env):
    app = env[0]
    with client(app) as a, client(app) as b:
        signup(a, "alice")
        pa = add(a)
        signup(b, "bob")
        pb = add(b, "group/second")
        with b.websocket_connect("/api/events") as wsb:
            assert a.post(f"/api/projects/{pa}/build").status_code == 202
            wait_done(a, pa)
            assert b.post(f"/api/projects/{pb}/build").status_code == 202
            first = wsb.receive_json()
            assert first["type"] == "build_start" and first["project"] == pb   # nothing of alice's arrived first
            while wsb.receive_json()["type"] != "build_end":
                pass


# ---------------------------------------------------------------- T: Turborepo
def test_T1_run_turbo(env):
    with client(env[0]) as c:
        signup(c)
        pid = add(c)
        r = c.post(f"/api/projects/{pid}/turbo").json()
        assert r["ok"] and r["ran"] == 2 and r["cached"] == 1 and r["total"] == 3 and r["wall_ms"] >= 0
        h = c.get(f"/api/projects/{pid}/history").json()
        assert h[0]["tool"] == "turbo" and h[0]["ran"] == 2


# ---------------------------------------------------------------- E2E: real npm + Vite + Turborepo through the app
@pytest.mark.skipif(os.environ.get("RUN_REAL") != "1", reason="set RUN_REAL=1 for real npm/vite/turbo")
def test_E2E_real_project(tmp_path):
    work = HERE.parent                                          # TURBO_REPO_WORKING: real monorepos live here
    app = create_app(data_dir=tmp_path / "data", projects_root=work)
    with client(app) as c:
        assert c.get("/").status_code == 200 and '<div id="root">' in c.get("/").text      # the built page is served
        signup(c)
        assert "phase3_turbo_study" in c.get("/api/available").json()
        pid = add(c, "phase3_turbo_study")
        assert c.post(f"/api/projects/{pid}/clean").status_code == 200
        assert c.post(f"/api/projects/{pid}/build").status_code == 202
        s = wait_done(c, pid, timeout=120)
        assert s["summary"]["ok"] and s["summary"]["ran"] == 3, s
        t = c.post(f"/api/projects/{pid}/turbo").json()
        assert t["ok"] and t["total"] == 3, t
        assert c.post(f"/api/projects/{pid}/build").status_code == 202
        assert wait_done(c, pid)["summary"]["ran"] == 0                                   # no-op
        h = c.get(f"/api/projects/{pid}/history").json()
        assert [x["tool"] for x in h] == ["ours", "turbo", "ours"] and all(x["ok"] for x in h)


# ---------------------------------------------------------------- F: file actions
def test_F1_file_actions(env):
    _, proots, _, _ = env
    f = proots / "demo" / "packages" / "utils" / "src" / "index.js"
    orig = f.read_bytes()
    with client(env[0]) as c:
        signup(c)
        pid = add(c)
        files = c.get(f"/api/projects/{pid}/files").json()
        assert "packages/utils/src/index.js" in files
        t0 = f.stat().st_mtime_ns
        assert c.post(f"/api/projects/{pid}/action", json={"action": "touch", "file": "packages/utils/src/index.js"}).status_code == 200
        assert f.stat().st_mtime_ns != t0 and f.read_bytes() == orig
        assert c.post(f"/api/projects/{pid}/action", json={"action": "change", "file": "packages/utils/src/index.js"}).status_code == 200
        assert f.read_bytes() != orig
        assert c.post(f"/api/projects/{pid}/action", json={"action": "restore", "file": "packages/utils/src/index.js"}).status_code == 200
        assert f.read_bytes() == orig
        for bad in ("../../notarepo/package.json", "package.json", "packages/utils/dist/index.js"):
            assert c.post(f"/api/projects/{pid}/action", json={"action": "touch", "file": bad}).status_code == 400, bad
        assert c.post(f"/api/projects/{pid}/action", json={"action": "delete", "file": "packages/utils/src/index.js"}).status_code == 400
