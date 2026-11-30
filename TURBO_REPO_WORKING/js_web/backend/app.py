"""Web app for the JS build engine: login, a user's projects, task graph, live build, Run Turborepo, history.

  python -m uvicorn backend.app:default_app --factory --port 8000      (from the js_web folder)

Design and tests: TURBO_REPO_WORKING/TURBOREPO_BUILDING.md, Phase 7. Patterns reused from demo_web/backend/server.py
(one-at-a-time lock -> 409, build in a background thread, WebSocket events, allow-list + real-path check).
"""
import asyncio, hashlib, hmac, json, os, re, secrets, shutil, sqlite3, subprocess, sys, threading, time
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

HERE = Path(__file__).resolve().parent.parent                 # js_web
sys.path.insert(0, str(HERE.parent / "js_engine"))
import js_engine as je  # noqa: E402

USERNAME = re.compile(r"^[A-Za-z0-9_]{3,32}$")
SCRYPT = dict(n=2**14, r=8, p=1)
SKIP = {"node_modules", ".git", ".turbo", "dist"}
ACTIONS = ("touch", "change", "restore")
CHANGE = b"\n// demo: code change\nexport const demoChange = 42;\n"
BAD_LOGIN = "wrong username or password"


class Creds(BaseModel):
    username: str
    password: str


class AddProject(BaseModel):
    path: str


class Action(BaseModel):
    action: str
    file: str


def hash_password(pw, salt_hex):
    return hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt_hex), **SCRYPT).hex()


def default_turbo_runner(root):
    """Runs Turborepo's real binary (not the npx/Node wrapper), as in the Phase 6 benchmark."""
    exe = Path(root) / "node_modules" / "@turbo" / "windows-64" / "bin" / "turbo.exe"
    if not exe.is_file():
        raise HTTPException(400, "turbo.exe not found in this project (run npm install first)")
    r = subprocess.run([str(exe), "run", "build", "--concurrency=8"], cwd=root, capture_output=True, text=True,
                       errors="replace", env=dict(os.environ, TURBO_TELEMETRY_DISABLED="1"))
    return r.returncode, r.stdout + r.stderr


def create_app(data_dir, projects_root, runner=None, turbo_runner=None, web_dist=None):
    data_dir, proot = Path(data_dir), Path(projects_root).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    turbo_runner = turbo_runner or default_turbo_runner
    engine = je.JsEngine()
    db = sqlite3.connect(data_dir / "app.sqlite", check_same_thread=False)
    dbl = threading.Lock()
    with dbl:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL,
                                              pw_hash TEXT NOT NULL, salt TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
                                                 created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS projects (id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL REFERENCES users(id),
                                                 name TEXT NOT NULL, path TEXT NOT NULL, UNIQUE (owner_id, path));
            CREATE TABLE IF NOT EXISTS builds (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id),
                                               tool TEXT NOT NULL, ok INTEGER NOT NULL, ms REAL NOT NULL,
                                               ran INTEGER NOT NULL, skipped INTEGER NOT NULL, at REAL NOT NULL);
        """)
        db.commit()

    def q(sql, args=(), one=False, commit=False):
        with dbl:
            cur = db.execute(sql, args)
            rows = cur.fetchall()
            if commit:
                db.commit()
            return (rows[0] if rows else None) if one else rows

    app = FastAPI(title="Team 10 JS build engine")
    busy = threading.Lock()                                    # one build / turbo / clean at a time
    status, originals, subscribers = {}, {}, set()            # subscribers: (loop, queue, user_id)

    # ------------------------------------------------------------ helpers
    def user_from_token(token):
        row = q("SELECT u.id, u.username FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token = ?",
                (token or "",), one=True)
        return {"id": row[0], "username": row[1]} if row else None

    def current_user(request: Request):
        u = user_from_token(request.cookies.get("session"))
        if not u:
            raise HTTPException(401, "login required")
        return u

    def available():
        """Relative paths of JS monorepos (package.json with workspaces + turbo.json) under the project root."""
        found = []
        for dirpath, dirnames, filenames in os.walk(proot):
            depth = len(Path(dirpath).relative_to(proot).parts)
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP) if depth < 4 else []
            if "turbo.json" in filenames and "package.json" in filenames:
                try:
                    ws = json.loads(Path(dirpath, "package.json").read_text(encoding="utf-8")).get("workspaces")
                except (OSError, ValueError):
                    ws = None
                if ws and Path(dirpath) != proot:
                    found.append(Path(dirpath).relative_to(proot).as_posix())
                    dirnames[:] = []                            # don't look inside a found monorepo
        return sorted(found)

    def project(pid, user):
        row = q("SELECT id, name, path FROM projects WHERE id = ? AND owner_id = ?", (pid, user["id"]), one=True)
        if not row:
            raise HTTPException(404, "project not found")          # also for other users' projects: no leak
        root = (proot / row[2]).resolve()
        if proot not in root.parents:
            raise HTTPException(404, "project not found")
        return {"id": row[0], "name": row[1], "path": row[2], "root": root, "owner": user["id"]}

    def publish(ev, owner):
        for loop, qu, uid in list(subscribers):
            if uid == owner:
                loop.call_soon_threadsafe(qu.put_nowait, ev)

    def take_lock():
        if not busy.acquire(blocking=False):
            raise HTTPException(409, "busy: a build is running")

    def record(pid, tool, ok, ms, ran, skipped):
        q("INSERT INTO builds (project_id, tool, ok, ms, ran, skipped, at) VALUES (?, ?, ?, ?, ?, ?, ?)",
          (pid, tool, int(ok), ms, ran, skipped, time.time()), commit=True)

    def source_files(p):
        g = je._Graph(str(p["root"]), "build")
        files = []
        for rel, _ in g.pkgs.values():
            src = p["root"] / rel / "src"
            for f in sorted(src.rglob("*")) if src.is_dir() else []:
                if f.is_file() and not (set(f.relative_to(p["root"]).parts) & SKIP):
                    files.append(f.relative_to(p["root"]).as_posix())
        return files[:300]

    # ------------------------------------------------------------ auth
    @app.post("/api/register", status_code=201)
    def register(c: Creds):
        if not USERNAME.match(c.username):
            raise HTTPException(400, "username: 3-32 letters, digits or _")
        if not 8 <= len(c.password) <= 128:
            raise HTTPException(400, "password: 8-128 characters")
        if q("SELECT 1 FROM users WHERE username = ?", (c.username,), one=True):
            raise HTTPException(409, "username already taken")
        salt = secrets.token_hex(16)
        q("INSERT INTO users (username, pw_hash, salt) VALUES (?, ?, ?)",
          (c.username, hash_password(c.password, salt), salt), commit=True)
        return {"username": c.username}

    @app.post("/api/login")
    def login(c: Creds, response: Response):
        row = q("SELECT id, pw_hash, salt FROM users WHERE username = ?", (c.username,), one=True)
        if row:
            ok = hmac.compare_digest(hash_password(c.password, row[2]), row[1])
        else:                                                   # same work and same answer for unknown users
            hash_password(c.password, "00" * 16)
            ok = False
        if not ok:
            raise HTTPException(401, BAD_LOGIN)
        token = secrets.token_urlsafe(32)
        q("INSERT INTO sessions VALUES (?, ?, ?)", (token, row[0], time.time()), commit=True)
        response.set_cookie("session", token, httponly=True, samesite="lax", path="/")
        return {"username": c.username}

    @app.post("/api/logout")
    def logout(request: Request, response: Response):
        q("DELETE FROM sessions WHERE token = ?", (request.cookies.get("session") or "",), commit=True)
        response.delete_cookie("session", path="/")
        return {"ok": True}

    @app.get("/api/me")
    def me(user=Depends(current_user)):
        return {"username": user["username"]}

    # ------------------------------------------------------------ projects
    @app.get("/api/available")
    def list_available(user=Depends(current_user)):
        return available()

    @app.get("/api/projects")
    def my_projects(user=Depends(current_user)):
        return [{"id": i, "name": n, "path": p} for i, n, p in
                q("SELECT id, name, path FROM projects WHERE owner_id = ? ORDER BY id", (user["id"],))]

    @app.post("/api/projects", status_code=201)
    def add_project(body: AddProject, user=Depends(current_user)):
        if body.path not in available():                      # allow-list: only monorepos found under the root
            raise HTTPException(400, "not an available project")
        root = (proot / body.path).resolve()
        if proot not in root.parents:
            raise HTTPException(400, "not an available project")
        if q("SELECT 1 FROM projects WHERE owner_id = ? AND path = ?", (user["id"], body.path), one=True):
            raise HTTPException(409, "project already added")
        name = Path(body.path).name
        q("INSERT INTO projects (owner_id, name, path) VALUES (?, ?, ?)", (user["id"], name, body.path), commit=True)
        pid = q("SELECT id FROM projects WHERE owner_id = ? AND path = ?", (user["id"], body.path), one=True)[0]
        return {"id": pid, "name": name, "path": body.path}

    @app.get("/api/projects/{pid}/graph")
    def graph(pid: int, user=Depends(current_user)):
        return engine.load_graph(str(project(pid, user)["root"]), "build")

    @app.get("/api/projects/{pid}/status")
    def get_status(pid: int, user=Depends(current_user)):
        project(pid, user)
        return status.get(pid, {"running": False, "summary": None, "states": {}, "error": None})

    @app.get("/api/projects/{pid}/history")
    def history(pid: int, user=Depends(current_user)):
        project(pid, user)
        return [{"tool": t, "ok": bool(o), "ms": m, "ran": r, "skipped": s, "at": a} for t, o, m, r, s, a in
                q("SELECT tool, ok, ms, ran, skipped, at FROM builds WHERE project_id = ? ORDER BY id DESC LIMIT 20",
                  (pid,))]

    @app.post("/api/projects/{pid}/build", status_code=202)
    def build(pid: int, user=Depends(current_user)):
        p = project(pid, user)
        take_lock()
        st = status.setdefault(pid, {})
        st.update(running=True, summary=None, states={}, error=None)

        def on_event(ev):
            ev = {**ev, "project": pid}
            if ev["type"] == "task":
                st["states"][ev["id"]] = {k: v for k, v in ev.items() if k in ("state", "ms", "output")}
            publish(ev, p["owner"])

        def work():
            try:
                s = engine.build(str(p["root"]), "build", jobs=8, on_event=on_event, runner=runner)
                st["summary"] = s
                record(pid, "ours", s["ok"], s["ms"]["total"], s["ran"], s["skipped"])
            except Exception as ex:                            # report, never leave the lock taken
                st["error"] = str(ex)
                publish({"type": "build_error", "project": pid, "error": str(ex)}, p["owner"])
            finally:
                st["running"] = False
                busy.release()

        threading.Thread(target=work, daemon=True).start()
        return {"started": True}

    @app.post("/api/projects/{pid}/turbo")
    def run_turbo(pid: int, user=Depends(current_user)):
        p = project(pid, user)
        take_lock()
        try:
            s = time.perf_counter()
            rc, out = turbo_runner(str(p["root"]))
            wall = round((time.perf_counter() - s) * 1000, 1)
            m = re.search(r"Cached:\s+(\d+) cached, (\d+) total", out)
            cached, total = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
            record(pid, "turbo", rc == 0, wall, total - cached, cached)
            return {"ok": rc == 0, "wall_ms": wall, "ran": total - cached, "cached": cached, "total": total,
                    "tail": out[-1500:]}
        finally:
            busy.release()

    @app.post("/api/projects/{pid}/clean")
    def clean(pid: int, user=Depends(current_user)):
        """Deletes the outputs and BOTH caches, so the next build of either tool starts from zero."""
        p = project(pid, user)
        take_lock()
        try:
            g = je._Graph(str(p["root"]), "build")
            tops = {o.split("/")[0] for o in g.outputs if o.split("/")[0] and not any(ch in o.split("/")[0] for ch in "*?[")}
            removed = 0
            for rel, _ in g.pkgs.values():
                for d in [*(p["root"] / rel / t for t in tops), p["root"] / rel / ".turbo"]:
                    if d.is_dir():
                        shutil.rmtree(d)
                        removed += 1
            shutil.rmtree(p["root"] / ".turbo", ignore_errors=True)
            for f in p["root"].glob(je.JsEngine.DB_NAME + "*"):
                f.unlink()
            status.pop(pid, None)
            return {"removed_folders": removed}
        finally:
            busy.release()

    @app.get("/api/projects/{pid}/files")
    def files(pid: int, user=Depends(current_user)):
        return source_files(project(pid, user))

    @app.post("/api/projects/{pid}/action")
    def action(pid: int, body: Action, user=Depends(current_user)):
        p = project(pid, user)
        if body.action not in ACTIONS:
            raise HTTPException(400, f"unknown action {body.action!r}")
        if body.file not in source_files(p):                   # allow-list: source files of the project's packages
            raise HTTPException(400, "file not allowed")
        path = (p["root"] / body.file).resolve()
        if p["root"] not in path.parents:
            raise HTTPException(400, "file not allowed")
        key = (pid, body.file)
        if body.action == "touch":
            t = time.time()
            os.utime(path, (t, t))
        elif body.action == "restore":
            if key in originals:
                path.write_bytes(originals.pop(key))
        else:
            data = path.read_bytes()
            originals.setdefault(key, data)
            path.write_bytes(data + CHANGE)
        return {"ok": True, "action": body.action, "file": body.file, "changed": key in originals}

    # ------------------------------------------------------------ live events
    @app.websocket("/api/events")
    async def events(ws: WebSocket):
        u = user_from_token(ws.cookies.get("session"))
        if not u:
            await ws.close(code=1008)                          # policy violation: not logged in
            return
        await ws.accept()
        qu = asyncio.Queue()
        sub = (asyncio.get_running_loop(), qu, u["id"])
        subscribers.add(sub)
        try:
            while True:
                await ws.send_json(await qu.get())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            subscribers.discard(sub)

    @app.exception_handler(je.EngineError)
    def engine_error(_, ex):
        return JSONResponse({"detail": str(ex)}, status_code=400)

    dist = Path(web_dist) if web_dist else HERE / "web" / "dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="page")
    return app


def default_app():
    """For uvicorn --factory: users/sessions in js_web/data, projects = monorepos under TURBO_REPO_WORKING."""
    return create_app(data_dir=HERE / "data", projects_root=HERE.parent)
