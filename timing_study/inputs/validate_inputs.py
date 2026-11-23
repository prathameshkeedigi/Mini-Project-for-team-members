"""Checks the new test inputs before they are used for timing.
For each input: CMake configures two fresh folders (ninja / ours), then
  A. our parser's expanded commands == `ninja -t commands` (text and order)
  B. full build with Ninja and with our engine prototype (proto_engine.py)
  C. the built programs print the same output (zstd: also a compress/decompress round trip)
  D. second run: Ninja says "no work to do", our engine runs 0 tasks
Usage: python validate_inputs.py   -> results/inputs_validation.json
"""
import filecmp, json, os, shutil, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))                                  # timing_study (bench.py)
sys.path.insert(0, os.path.join(HERE, "..", "..", "Build_ninja_proof", "tools"))
import bench                                                               # noqa: E402
from ninja_parse import load                                               # noqa: E402
from run_proof import our_commands                                         # noqa: E402

SCR = os.environ["INPUTS_SCRATCH"]                                         # synthetic sources + build folders
ZSTD = os.path.join(HERE, "real", "src", "zstd-1.5.7")
INPUTS = [("synthetic_100", os.path.join(SCR, "s100"), ["app.exe"]),
          ("synthetic_1000", os.path.join(SCR, "s1000"), ["app.exe"]),
          ("synthetic_10000", os.path.join(SCR, "s10000"), ["app.exe"]),
          ("zstd_1.5.7", os.path.join(ZSTD, "build", "cmake"), ["programs/zstd.exe -V"])]


def roundtrip(bdir, tag):
    exe, src = os.path.join(bdir, "programs", "zstd.exe"), os.path.join(ZSTD, "lib", "zstd.h")
    z, back = os.path.join(bdir, f"rt_{tag}.zst"), os.path.join(bdir, f"rt_{tag}.out")
    bench.run([exe, "-q", "-19", "-f", src, "-o", z])
    bench.run([exe, "-q", "-d", "-f", z, "-o", back])
    return z, filecmp.cmp(src, back, shallow=False)


def validate(name, src, programs):
    row = {"input": name}
    dirs = {t: os.path.join(SCR, "validate", name, t) for t in ("ninja", "ours")}
    for t, b in dirs.items():
        shutil.rmtree(b, ignore_errors=True)
        s = time.perf_counter()
        r, _ = bench.run([bench.CMAKE, "-G", "Ninja", "-S", src, "-B", b, "-DCMAKE_MAKE_PROGRAM=" + bench.NINJA])
        row[f"configure_s_{t}"] = round(time.perf_counter() - s, 1)
        if r.returncode:
            row["error"] = "configure failed"
            return row
    bn, bo = dirs["ninja"], dirs["ours"]
    p, g = load(os.path.join(bo, "build.ninja"))
    row["build_statements"] = len(p.edges)
    row["build_ninja_bytes"] = os.path.getsize(os.path.join(bo, "build.ninja"))
    ours_cmds = our_commands(p, g, g["targets"])
    r, _ = bench.run([bench.NINJA, "-t", "commands"] + g["targets"], cwd=bo)
    row["A_commands_equal"] = r.stdout.splitlines() == ours_cmds
    row["commands"] = len(ours_cmds)
    n1, o1 = bench.ninja_build(bn), bench.ours_build(bo)
    row["B_ninja_ok"], row["B_ours_ok"] = n1["ok"], o1.get("ok")
    row["tasks_run_ninja"], row["tasks_run_ours"] = n1["ran"], o1.get("ran")
    row["first_build_ms_ninja"], row["first_build_ms_ours"] = n1["wall_ms"], o1["wall_ms"]
    if not (n1["ok"] and o1.get("ok")):
        row["error"] = f"build failed: {o1.get('failed') or n1['tail']}"
        return row
    a, b = bench.programs_output(bn, programs), bench.programs_output(bo, programs)
    row["C_same_program_output"], row["program_output"] = (a == b and "(exit 0)" in a), a
    if name.startswith("zstd"):
        za, oka = roundtrip(bn, "ninja")
        zb, okb = roundtrip(bo, "ours")
        row["C_roundtrip_ok"] = oka and okb
        row["C_compressed_bytes_identical"] = filecmp.cmp(za, zb, shallow=False)
    n2, o2 = bench.ninja_build(bn), bench.ours_build(bo)
    row["D_ninja_second_noop"], row["D_ours_second_ran"] = n2["noop"], o2.get("ran")
    return row


def main():
    rows = []
    for name, src, progs in INPUTS:
        t = time.time()
        row = validate(name, src, progs)
        rows.append(row)
        print(json.dumps({k: v for k, v in row.items() if k != "program_output"}), f"({time.time() - t:.0f}s)", flush=True)
    os.makedirs(os.path.join(HERE, "..", "results"), exist_ok=True)
    json.dump(rows, open(os.path.join(HERE, "..", "results", "inputs_validation.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
