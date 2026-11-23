"""Generates a synthetic C project of a chosen size, built with CMake (so build.ninja is real CMake output).
Usage:  python gen_synthetic.py <n_source_files> <output folder> [n_libs=10]

Shape (same features as a real project, size under our control):
  gen/gen.c            a small program run DURING the build; writes gen_config.h (a generated header)
  include/common.h     shared header included by every source file
  include/libK.h       one header per library (declares its functions)
  src/libK/fK_J.c      the source files, split evenly over n_libs static libraries
  src/libK/entryK.c    calls every function of library K, then library K-1  -> libK links libK-1 (a chain)
  src/main.c           app.exe calls the last library and prints one number (used to compare outputs)
Library 0's files also include the generated header, so they must wait for it (order-only, as in SQLite).
"""
import json, os, sys


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def main():
    n, out = int(sys.argv[1]), os.path.abspath(sys.argv[2])
    libs = int(sys.argv[3]) if len(sys.argv) > 3 else 10
    per = [n // libs + (1 if k < n % libs else 0) for k in range(libs)]

    write(f"{out}/gen/gen.c", '#include <stdio.h>\n'
          'int main(int argc, char **argv) {\n'
          '    FILE *f = fopen(argv[1], "w");\n    if (!f) return 1;\n'
          '    fprintf(f, "#define GEN_SCALE 3\\n");\n    return fclose(f);\n}\n')
    write(f"{out}/include/common.h", "#pragma once\n#define COMMON_OFFSET 7\n"
          "static inline int common_mix(int x) { return (x * 31 + COMMON_OFFSET) % 1000003; }\n")
    cm = ["cmake_minimum_required(VERSION 3.20)", "project(synthetic C)",
          "add_executable(gen gen/gen.c)",
          "add_custom_command(OUTPUT ${CMAKE_BINARY_DIR}/gen_config.h",
          "                   COMMAND gen ${CMAKE_BINARY_DIR}/gen_config.h DEPENDS gen)",
          "include_directories(include ${CMAKE_BINARY_DIR})"]
    for k in range(libs):
        decls = "".join(f"int f{k}_{j}(int x);\n" for j in range(per[k]))
        write(f"{out}/include/lib{k}.h", f"#pragma once\n{decls}int entry{k}(int x);\n")
        files = []
        for j in range(per[k]):
            gen_inc = '#include "gen_config.h"\n' if k == 0 else "#define GEN_SCALE 1\n"
            write(f"{out}/src/lib{k}/f{k}_{j}.c",
                  f'#include "lib{k}.h"\n#include "common.h"\n{gen_inc}'
                  f"int f{k}_{j}(int x) {{ return common_mix(x + {j}) * GEN_SCALE % 1000003; }}\n")
            files.append(f"src/lib{k}/f{k}_{j}.c")
        prev = f"#include \"lib{k - 1}.h\"\n" if k else ""
        body = "".join(f"    s = (s + f{k}_{j}(x)) % 1000003;\n" for j in range(per[k]))
        tail = f"    s = (s + entry{k - 1}(x)) % 1000003;\n" if k else ""
        write(f"{out}/src/lib{k}/entry{k}.c",
              f'#include "lib{k}.h"\n{prev}int entry{k}(int x) {{\n    int s = 0;\n{body}{tail}    return s;\n}}\n')
        files.append(f"src/lib{k}/entry{k}.c")
        extra = " ${CMAKE_BINARY_DIR}/gen_config.h" if k == 0 else ""
        cm.append(f"add_library(lib{k} STATIC\n    " + "\n    ".join(files) + extra + ")")
        if k:
            cm.append(f"target_link_libraries(lib{k} PUBLIC lib{k - 1})")
    write(f"{out}/src/main.c", f'#include <stdio.h>\n#include "lib{libs - 1}.h"\n'
          f'int main(void) {{ printf("checksum=%d\\n", entry{libs - 1}(1)); return 0; }}\n')
    cm += ["add_executable(app src/main.c)", f"target_link_libraries(app PRIVATE lib{libs - 1})"]
    write(f"{out}/CMakeLists.txt", "\n".join(cm) + "\n")
    write(f"{out}/proof.json", json.dumps({"tests": f"synthetic: {n} source files, {libs} chained static libraries, "
                                           "1 generated header", "run": ["app.exe"], "cmake_args": []}, indent=2))
    print(f"generated {n} source files in {libs} libraries -> {out}")


if __name__ == "__main__":
    main()
