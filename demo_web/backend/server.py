"""Web server for the demo page. Our engine runs inside this process (no Python start-up per build).

  python -m uvicorn backend.server:app --port 8000        (from the demo_web folder)
"""
import asyncio, os, shutil, subprocess, threading, time

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .engine import Engine, EngineError
from .projects import ROOT, default_projects

ACTIONS = ("touch", "comment", "code", "restore")
COMMENT = b"\n/* demo: comment added */\n"
CODE = b"\nstatic inline int demo_code_change(void) { return 42; }\n"


class Action(BaseModel):
    action: str
    file: str


def create_app(projects=None):
    projects = projects if projects is not None else default_projects()
    engine = Engine()
    app = FastAPI(title="Team 10 build engine demo")
    busy = threading.Lock()                                  # one build / clean / ninja run at a time (R9)
    status = {n: {"running": False, "summary": None, "states": {}, "error": None} for n in projects}
    originals = {}                                           # (project, file) -> bytes before the first change
    subscribers = set()                                      # (loop, queue) per open websocket

    def project(name):
        if name not in projects:
            raise HTTPException(404, f"unknown project {name!r}")
        return projects[name]

    def publish(ev):
        for loop, q in list(subscribers):
            loop.call_soon_threadsafe(q.put_nowait, ev)

    def take_lock():
        if not busy.acquire(blocking=False):
            raise HTTPException(409, "busy: a build is running")

    @app.get("/api/projects")
    def list_projects():
        return [{"name": p.name, "ready": p.ready(), "has_ninja": p.ninja is not None} for p in projects.values()]

    @app.get("/api/graph/{name}")
    def graph(name: str):
        p = project(name)
        try:
            return engine.load_graph(p.ours)
        except EngineError as ex:
            raise HTTPException(400, str(ex))

    @app.get("/api/status/{name}")
    def get_status(name: str):
        project(name)
        return status[name]

    @app.post("/api/build/{name}", status_code=202)
    def build(name: str):
        p = project(name)
        take_lock()
        st = status[name]
        st.update(running=True, summary=None, states={}, error=None)

        def on_event(ev):
            ev = {**ev, "project": name}
            if ev["type"] == "task":
                st["states"][ev["id"]] = {k: v for k, v in ev.items() if k in ("state", "ms", "output")}
            publish(ev)

        def work():
            try:
                st["summary"] = engine.build(p.ours, jobs=8, on_event=on_event)
            except Exception as ex:                          # report, never leave the lock taken
                st["error"] = str(ex)
                publish({"type": "build_error", "project": name, "error": str(ex)})
            finally:
                st["running"] = False
                busy.release()

        threading.Thread(target=work, daemon=True).start()
        return {"started": True}

    @app.post("/api/clean/{name}")
    def clean(name: str):
        p = project(name)
        take_lock()
        try:
            removed = engine.clean(p.ours)
            removed_ninja = None
            if p.ninja:
                r = subprocess.run([shutil.which("ninja"), "-t", "clean"], cwd=p.ninja, capture_output=True, text=True)
                removed_ninja = _ninja_clean_count(r.stdout)
            status[name].update(summary=None, states={}, error=None)
            return {"removed": removed, "removed_ninja": removed_ninja}
        finally:
            busy.release()

    @app.post("/api/ninja/{name}")
    def run_ninja(name: str):
        p = project(name)
        if not p.ninja:
            raise HTTPException(400, "no Ninja folder for this project")
        take_lock()
        try:
            s = time.perf_counter()
            r = subprocess.run([shutil.which("ninja"), "-j", "8"], cwd=p.ninja, capture_output=True, text=True,
                               errors="replace")
            wall = round((time.perf_counter() - s) * 1000, 1)
            ran = sum(1 for line in r.stdout.splitlines() if line.startswith("["))
            return {"ok": r.returncode == 0, "wall_ms": wall, "ran": ran, "tail": (r.stdout + r.stderr)[-1500:]}
        finally:
            busy.release()

    @app.get("/api/files/{name}")
    def files(name: str):
        return project(name).edit_files

    @app.post("/api/action/{name}")
    def action(name: str, body: Action):
        p = project(name)
        if body.action not in ACTIONS:
            raise HTTPException(400, f"unknown action {body.action!r}")
        if body.file not in p.edit_files:
            raise HTTPException(400, "file not allowed")
        path = os.path.realpath(os.path.join(p.src, body.file))
        if not path.startswith(os.path.realpath(p.src) + os.sep):
            raise HTTPException(400, "file not allowed")
        key = (name, body.file)
        if body.action == "touch":
            t = time.time()
            os.utime(path, (t, t))
        elif body.action == "restore":
            if key in originals:
                with open(path, "wb") as f:
                    f.write(originals.pop(key))
        else:
            data = open(path, "rb").read()
            originals.setdefault(key, data)
            with open(path, "wb") as f:
                f.write(data + (COMMENT if body.action == "comment" else CODE))
        return {"ok": True, "action": body.action, "file": body.file, "changed": key in originals}

    @app.websocket("/api/events")
    async def events(ws: WebSocket):
        await ws.accept()
        q = asyncio.Queue()
        sub = (asyncio.get_running_loop(), q)
        subscribers.add(sub)
        try:
            while True:
                await ws.send_json(await q.get())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            subscribers.discard(sub)

    @app.exception_handler(EngineError)
    def engine_error(_, ex):
        return JSONResponse({"detail": str(ex)}, status_code=400)

    dist = os.path.join(ROOT, "web", "dist")
    if os.path.isdir(dist):
        app.mount("/", StaticFiles(directory=dist, html=True), name="page")
    return app


def _ninja_clean_count(stdout):
    # "Cleaning... 6 files."
    for word in reversed(stdout.replace(".", " ").split()):
        if word.isdigit():
            return int(word)
    return None


app = create_app()
