"""Re-run of the step 5 Part A runs that the laptop's standby spoiled (18 Nov 07:53-07:56 and 08:04-08:11):
zstd Ninja (1 run) and synthetic_1000 fifo / critical / Ninja (1 run each). Same method as exp5_scheduler.part_a."""
import os
from exp_common import *                                           # noqa: F401,F403
from exp5_scheduler import ninja_bounds, ours_bounds

out = {}
for name, modes in (("zstd", ["ninja"]), ("synthetic_1000", ["fifo", "critical", "ninja"])):
    bo, bn = os.path.join(SCR, "exp5", name, "ours"), os.path.join(SCR, "exp5", name, "ninja")
    out[name] = {}
    for k in modes:
        if k == "ninja":
            run([NINJA, "-t", "clean"], cwd=bn)
            log = os.path.join(bn, ".ninja_log")
            if os.path.exists(log):
                os.remove(log)
            r = ninja(bn)
            out[name][k] = {"ok": r["ok"], "wall_ms": r["wall_ms"], **ninja_bounds(bn, r["wall_ms"], 8)}
        else:
            clean(bo)
            df = os.path.join(SCR, "exp5", name, f"dur_{k}_rerun.json")
            r = ours(bo, 8, "--commit", "end", "--priority", k, "--durations", df)
            out[name][k] = {"ok": r["ok"], "wall_ms": r["wall_ms"], **ours_bounds(df)}
        print(name, k, out[name][k], flush=True)
print("saved", save("exp5_rerun", out))
