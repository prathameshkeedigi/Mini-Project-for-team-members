# Demo website: our build engine vs Ninja

Requirements and design: `docs/REQUIREMENTS_AND_DESIGN.md`.

## One-time setup

```
cd demo_web
python -m backend.projects setup        (copies zlib + zstd sources, configures both build folders, ~1 min)
cd web
npm install
npm run build                            (makes web/dist, which the server serves)
```

## Run the demo

```
cd demo_web
python -m uvicorn backend.server:app --port 8000
```
Open http://127.0.0.1:8000. Keep the laptop on the charger (battery mode slows builds).

Demo story (zstd): Clean → Build (all run) → Build again (all skipped) → Touch a file (ours: skipped, Run Ninja: reruns)
→ Add a comment (only its chain reruns) → Restore.

## Tests

```
cd demo_web
python -m pytest tests -q                                  engine + API (fast)
set RUN_REAL=1 && python -m pytest tests/test_real_projects.py -q    zlib + zstd vs Ninja (~1 min)
cd web && npm test                                         page logic (state, layout)
```
