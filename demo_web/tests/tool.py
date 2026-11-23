"""Tiny build command used by the test projects (instead of a compiler).

  tool.py cat  OUT IN...                 OUT = IN files joined
  tool.py catd OUT DEP IN... -- HDR...   like cat, also joins HDR files and writes a gcc-style depfile DEP
  tool.py fail                           exits with code 1
  tool.py slow MS OUT IN...              sleeps MS milliseconds, then like cat
Every run writes "<OUT>" to its own file runlog/<start time ns>_<pid>, so tests can see what ran and in which order.
"""
import os, sys, time


def cat(out, ins):
    data = b"".join(open(p, "rb").read() for p in ins)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "wb") as f:
        f.write(data)


def main(a):
    op = a[0]
    if op == "fail":
        print("tool: failing on purpose")
        return 1
    if op == "slow":
        time.sleep(int(a[1]) / 1000)
        a = ["cat"] + a[2:]
        op = "cat"
    # one file per run (parallel appends to one shared file can lose lines on Windows)
    os.makedirs("runlog", exist_ok=True)
    with open(os.path.join("runlog", f"{time.time_ns():020d}_{os.getpid()}"), "w") as f:
        f.write(a[1])
    if op == "cat":
        cat(a[1], a[2:])
    elif op == "catd":
        out, dep, rest = a[1], a[2], a[3:]
        ins, hdrs = (rest[:rest.index("--")], rest[rest.index("--") + 1:]) if "--" in rest else (rest, [])
        cat(out, ins + hdrs)
        with open(dep, "w") as f:
            f.write(f"{out}: " + " ".join(ins + hdrs) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
