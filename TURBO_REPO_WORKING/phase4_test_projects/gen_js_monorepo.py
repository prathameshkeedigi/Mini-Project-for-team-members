"""Generates a synthetic JS monorepo (npm workspaces + Turborepo + Vite) of a chosen size and shape.

Usage:  python gen_js_monorepo.py <n_packages> <out_folder> [--shape chain|wide|uneven|layered] [--files F] [--seed S]

Same idea as timing_study/inputs/gen_synthetic.py (the Ninja RCA): size under our control, real-project
features, and a final program that prints a checksum so we can prove two build tools built the same thing.

  package.json              npm workspace "packages/*", packageManager npm@10.9.3, turbo + vite pinned
  turbo.json                build: dependsOn ["^build"], outputs ["dist/**"]
  packages/pNNN/src/fJ.js   F small modules:  export function fJ(x) { return (x * K + C) % M; }
  packages/pNNN/src/index.js  imports its modules and its dependency packages; exports V (a number)
  packages/app              depends on every package nobody else uses; prints "checksum=<V>"
  expected_checksum.txt     the same checksum computed here in Python (independent of any build tool)
  layers.json               (layered shape only) which packages are in which layer

A package may depend only on EARLIER packages, so the graph is always a DAG.
"""
import argparse, json, os, random

M = 1000003
X = 7
SHAPES = ("chain", "wide", "uneven", "layered")


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def shape_deps(n, shape, rng):
    """Returns ({name: [dependency names]}, layers or None) for packages p000..p(n-1)."""
    names = [f"p{i:03d}" for i in range(n)]
    deps = {p: [] for p in names}
    layers = None
    if shape == "chain":
        for i in range(1, n):
            deps[names[i]] = [names[i - 1]]
    elif shape == "uneven":                     # one chain of n//2, the rest independent
        for i in range(1, n // 2):
            deps[names[i]] = [names[i - 1]]
    elif shape == "layered":
        n_layers = max(2, round(n ** 0.5))
        size = [n // n_layers + (1 if k < n % n_layers else 0) for k in range(n_layers)]
        layers, i = [], 0
        for s in size:
            layers.append(names[i:i + s])
            i += s
        layers = [l for l in layers if l]
        for k in range(1, len(layers)):
            for p in layers[k]:
                count = min(rng.choice((1, 2)), len(layers[k - 1]))
                deps[p] = sorted(rng.sample(layers[k - 1], count))
    elif shape != "wide":
        raise ValueError(f"unknown shape {shape!r}, use one of {SHAPES}")
    return deps, layers


def generate(n, out, shape="layered", files=5, seed=1):
    if n < 1 or files < 1:
        raise ValueError("n_packages and files must be >= 1")
    out = os.path.abspath(out)
    rng = random.Random(seed)
    deps, layers = shape_deps(n, shape, rng)
    used = {d for ds in deps.values() for d in ds}
    deps["app"] = sorted(p for p in deps if p not in used)

    write(f"{out}/package.json", json.dumps({
        "name": "synthetic-js-monorepo", "private": True, "workspaces": ["packages/*"],
        "packageManager": "npm@10.9.3",
        "devDependencies": {"turbo": "2.11.13", "vite": "8.4.0"}}, indent=2) + "\n")
    write(f"{out}/turbo.json", json.dumps({
        "$schema": "https://turborepo.dev/schema.json",
        "tasks": {"build": {"dependsOn": ["^build"], "outputs": ["dist/**"]}}}, indent=2) + "\n")
    write(f"{out}/.gitignore", "node_modules\ndist\n.turbo\n")
    if layers is not None:
        write(f"{out}/layers.json", json.dumps(layers) + "\n")

    value = {}
    for p in list(deps):                        # p000.. in order, then app: dependencies are always done first
        d = f"{out}/packages/{p}"
        pj = {"name": p, "version": "1.0.0", "type": "module", "main": "dist/index.js",
              "scripts": {"build": "vite build"}}
        if deps[p]:
            pj["dependencies"] = {q: "1.0.0" for q in deps[p]}
        write(f"{d}/package.json", json.dumps(pj, indent=2) + "\n")
        write(f"{d}/vite.config.js",
              "export default { build: { lib: { entry: 'src/index.js', formats: ['es'], fileName: 'index' } } };\n")
        total, lines = 0, []
        for j in range(files):
            k, c = rng.randint(2, 997), rng.randint(0, 999)
            write(f"{d}/src/f{j}.js", f"export function f{j}(x) {{ return (x * {k} + {c}) % {M}; }}\n")
            lines.append(f"import {{ f{j} }} from './f{j}.js';")
            total += (X * k + c) % M
        terms = [f"f{j}({X})" for j in range(files)]
        for q in deps[p]:
            lines.append(f"import {{ V as V_{q} }} from '{q}';")
            terms.append(f"V_{q}")
            total += value[q]
        value[p] = total % M
        lines.append(f"export const V = ({' + '.join(terms)}) % {M};")
        if p == "app":
            lines.append("console.log('checksum=' + V);")
        write(f"{d}/src/index.js", "\n".join(lines) + "\n")

    write(f"{out}/expected_checksum.txt", f"checksum={value['app']}\n")
    return value["app"]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("n_packages", type=int)
    ap.add_argument("out")
    ap.add_argument("--shape", choices=SHAPES, default="layered")
    ap.add_argument("--files", type=int, default=5)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    cs = generate(a.n_packages, a.out, a.shape, a.files, a.seed)
    print(f"generated {a.n_packages} packages + app ({a.shape}, {a.files} files each) in {os.path.abspath(a.out)}; "
          f"checksum={cs}")


if __name__ == "__main__":
    main()
