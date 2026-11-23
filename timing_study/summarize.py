"""Reads results/raw/*.json and writes results/SUMMARY.md. All numbers are medians of the REPS runs (ms)."""
import json, os, statistics as st

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "results", "raw")
med = lambda xs: st.median(xs) if xs else 0.0
f1 = lambda x: f"{x:,.1f}"

rows = [json.load(open(os.path.join(RAW, f))) for f in sorted(os.listdir(RAW)) if not f.startswith("_")]
py = json.load(open(os.path.join(RAW, "_python_startup.json")))


def ours_parts(runs):
    keys = ["imports", "parse", "dag_build", "dag_missing_input_check", "dag_graphlib_prepare",
            "expand_commands", "db_open_load", "check_main_thread", "record_main_thread", "schedule_and_run_wall",
            "total_internal"]
    m = {k: med([r["ms"][k] for r in runs]) for k in keys}
    m["wall"] = med([r["wall_ms"] for r in runs])
    m["startup_exit"] = med([r["wall_ms"] - r["ms"]["total_internal"] for r in runs])
    m["dag"] = m["dag_build"] + m["dag_missing_input_check"] + m["dag_graphlib_prepare"]
    m["waiting_for_commands"] = med([r["ms"]["schedule_and_run_wall"] - r["ms"]["check_main_thread"]
                                     - r["ms"]["record_main_thread"] for r in runs])
    m["hash_files"] = med([r.get("hash_files", 0) for r in runs])
    m["hash_kb"] = med([r.get("hash_bytes", 0) for r in runs]) / 1024
    m["ran"] = med([r["ran"] for r in runs])
    m["skipped"] = med([r["skipped"] for r in runs])
    return m


NINJA_KEYS = [".ninja parse", ".ninja_log load", ".ninja_deps load", "node stat", "StartEdge", "FinishCommand"]


def ninja_parts(runs):
    m = {k: med([r["stats"].get(k, {}).get("total_ms", 0.0) for r in runs]) for k in NINJA_KEYS}
    m["wall"] = med([r["wall_ms"] for r in runs])
    m["ran"] = med([r["ran"] for r in runs])
    m["rest"] = med([r["wall_ms"] - sum(r["stats"].get(k, {}).get("total_ms", 0.0) for k in NINJA_KEYS) for r in runs])
    return m


out = ["# Timing study: Ninja vs our engine prototype", "",
       f"Machine: this laptop (16 logical CPUs, Windows 11), GCC 13.2 (MSYS2), CMake 4.4.4, Ninja 1.13.2, Python 3.13.5. "
       f"Both tools: {rows[0]['jobs']} parallel jobs. Every number = median of {rows[0]['reps']} runs, in milliseconds (ms).", "",
       f"Python start-up alone (10 runs, median): empty interpreter {f1(med(py['python_empty']))} ms; "
       f"with our imports {f1(med(py['python_with_our_imports']))} ms.", ""]

# ---- correctness
out += ["## 1. Correctness check (before any timing)", "",
        "| Project | Tasks in graph | Tasks run (Ninja / ours) | Same program output | Second run: Ninja no-op / ours ran |",
        "|---|---|---|---|---|"]
for r in rows:
    if "error" in r:
        out.append(f"| {r['project']} | ERROR: {r['error']} | | | |")
        continue
    c = r["correctness"]
    out.append(f"| {r['project']} | {c['ours_tasks_in_graph']} | {c['ninja_ran_first']} / {c['ours_ran_first']} | "
               f"{'yes' if c['same_program_output'] else 'NO'} | {c['ninja_second_run_noop']} / {c['ours_second_run_ran']} |")

# ---- headline
out += ["", "## 2. Total time (wall clock, measured from outside the tool)", "",
        "| Project | Tasks run | Clean build: Ninja | Clean: ours | Ours − Ninja | No-op: Ninja | No-op: ours | Ours − Ninja |",
        "|---|---|---|---|---|---|---|---|"]
tot = dict(cn=0, co=0, nn=0, no=0)
good = [r for r in rows if "error" not in r and r.get("all_runs_ok")]
for r in good:
    cn, co = ninja_parts(r["clean"]["ninja"]), ours_parts(r["clean"]["ours"])
    nn, no = ninja_parts(r["noop"]["ninja"]), ours_parts(r["noop"]["ours"])
    tot["cn"] += cn["wall"]; tot["co"] += co["wall"]; tot["nn"] += nn["wall"]; tot["no"] += no["wall"]
    out.append(f"| {r['project']} | {int(co['ran'])} | {f1(cn['wall'])} | {f1(co['wall'])} | +{f1(co['wall'] - cn['wall'])} | "
               f"{f1(nn['wall'])} | {f1(no['wall'])} | +{f1(no['wall'] - nn['wall'])} |")
out.append(f"| **All {len(good)} projects** | | **{f1(tot['cn'])}** | **{f1(tot['co'])}** | **+{f1(tot['co'] - tot['cn'])}** | "
           f"**{f1(tot['nn'])}** | **{f1(tot['no'])}** | **+{f1(tot['no'] - tot['nn'])}** |")


def breakdown(kind):
    o = ["| Project | Wall | Python start+exit | Imports | Parse | DAG | Expand cmds | DB open+load | Check (hash) | Record (save) | Waiting for commands | Files hashed |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in good:
        m = ours_parts(r[kind]["ours"])
        o.append(f"| {r['project']} | {f1(m['wall'])} | {f1(m['startup_exit'])} | {f1(m['imports'])} | {f1(m['parse'])} | "
                 f"{f1(m['dag'])} | {f1(m['expand_commands'])} | {f1(m['db_open_load'])} | {f1(m['check_main_thread'])} | "
                 f"{f1(m['record_main_thread'])} | {f1(m['waiting_for_commands'])} | {int(m['hash_files'])} ({m['hash_kb']:.0f} KB) |")
    return o


def nbreak(kind):
    o = ["| Project | Wall | .ninja parse | .ninja_log load | .ninja_deps load | node stat | StartEdge | FinishCommand | Rest (start-up + waiting for commands) |",
         "|---|---|---|---|---|---|---|---|---|"]
    for r in good:
        m = ninja_parts(r[kind]["ninja"])
        o.append(f"| {r['project']} | {f1(m['wall'])} | " + " | ".join(f1(m[k]) for k in NINJA_KEYS) + f" | {f1(m['rest'])} |")
    return o


out += ["", "## 3. Our engine, phase by phase — CLEAN build", ""] + breakdown("clean")
out += ["", "## 4. Our engine, phase by phase — NO-OP build (nothing changed)", ""] + breakdown("noop")
out += ["", "## 5. Ninja, phase by phase (its own `-d stats`) — CLEAN build", ""] + nbreak("clean")
out += ["", "## 6. Ninja, phase by phase — NO-OP build", ""] + nbreak("noop")
out += ["", "Notes: 'DAG' = producer table + reachable tasks + missing-input check + graphlib prepare (cycle check). "
        "'Check' and 'Record' run in the main thread inside the scheduling loop. 'Waiting for commands' = scheduling-loop "
        "time minus Check and Record (mostly gcc running). Ninja's 'Rest' = wall − its listed metrics."]
open(os.path.join(HERE, "results", "SUMMARY.md"), "w", encoding="utf-8").write("\n".join(out) + "\n")
print("\n".join(out))
