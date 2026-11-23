# Timing study: Ninja vs our engine prototype

Machine: this laptop (16 logical CPUs, Windows 11), GCC 13.2 (MSYS2), CMake 4.4.4, Ninja 1.13.2, Python 3.13.5. Both tools: 8 parallel jobs. Every number = median of 5 runs, in milliseconds (ms).

Python start-up alone (10 runs, median): empty interpreter 70.0 ms; with our imports 158.7 ms.

## 1. Correctness check (before any timing)

| Project | Tasks in graph | Tasks run (Ninja / ours) | Same program output | Second run: Ninja no-op / ours ran |
|---|---|---|---|---|
| 01_basic_exe | 7 | 5 / 5 | yes | True / 0 |
| 02_static_lib | 8 | 5 / 5 | yes | True / 0 |
| 03_shared_lib | 9 | 6 / 6 | yes | True / 0 |
| 04_lib_chain | 11 | 7 / 7 | yes | True / 0 |
| 05_generated_header | 9 | 6 / 6 | yes | True / 0 |
| 06_generated_source | 10 | 7 / 7 | yes | True / 0 |
| 07_compile_definitions | 6 | 4 / 4 | yes | True / 0 |
| 08_include_dirs | 6 | 4 / 4 | yes | True / 0 |
| 09_subdirectories | 11 | 6 / 6 | yes | True / 0 |
| 10_object_library | 11 | 6 / 6 | yes | True / 0 |
| 11_custom_target_postbuild | 8 | 5 / 5 | yes | False / 1 |
| 12_configure_file | 6 | 4 / 4 | yes | True / 0 |
| 13_multiple_executables | 13 | 8 / 8 | yes | True / 0 |
| 14_interface_lib | 6 | 4 / 4 | yes | True / 0 |
| 15_response_files | 9 | 6 / 6 | yes | True / 0 |
| 16_spaces_in_paths | 6 | 4 / 4 | yes | True / 0 |
| 17_ctest | 10 | 6 / 6 | yes | True / 0 |
| 18_install_rules | 6 | 4 / 4 | yes | True / 0 |
| 19_precompiled_header | 7 | 5 / 5 | yes | True / 0 |
| 20_zlib | 48 | 41 / 41 | yes | True / 0 |

## 2. Total time (wall clock, measured from outside the tool)

| Project | Tasks run | Clean build: Ninja | Clean: ours | Ours − Ninja | No-op: Ninja | No-op: ours | Ours − Ninja |
|---|---|---|---|---|---|---|---|
| 01_basic_exe | 5 | 537.5 | 777.7 | +240.1 | 50.8 | 204.5 | +153.7 |
| 02_static_lib | 5 | 697.5 | 934.9 | +237.3 | 48.7 | 198.6 | +149.8 |
| 03_shared_lib | 6 | 773.3 | 1,067.2 | +293.9 | 48.8 | 202.0 | +153.2 |
| 04_lib_chain | 7 | 914.4 | 1,124.3 | +210.0 | 52.2 | 202.3 | +150.1 |
| 05_generated_header | 6 | 1,023.9 | 1,236.4 | +212.5 | 50.2 | 203.2 | +153.0 |
| 06_generated_source | 7 | 1,080.0 | 1,400.8 | +320.9 | 54.1 | 205.8 | +151.7 |
| 07_compile_definitions | 4 | 479.7 | 710.6 | +231.0 | 49.1 | 203.8 | +154.7 |
| 08_include_dirs | 4 | 502.8 | 688.5 | +185.7 | 49.5 | 195.7 | +146.2 |
| 09_subdirectories | 6 | 706.6 | 932.9 | +226.3 | 54.1 | 200.7 | +146.6 |
| 10_object_library | 6 | 546.7 | 903.8 | +357.1 | 52.3 | 189.0 | +136.7 |
| 11_custom_target_postbuild | 5 | 668.1 | 923.4 | +255.3 | 145.1 | 297.7 | +152.7 |
| 12_configure_file | 4 | 518.2 | 698.9 | +180.7 | 64.3 | 196.1 | +131.7 |
| 13_multiple_executables | 8 | 797.0 | 979.8 | +182.8 | 52.1 | 191.9 | +139.8 |
| 14_interface_lib | 4 | 496.5 | 699.7 | +203.2 | 53.4 | 188.6 | +135.2 |
| 15_response_files | 6 | 728.6 | 946.0 | +217.4 | 51.5 | 194.8 | +143.2 |
| 16_spaces_in_paths | 4 | 492.5 | 689.8 | +197.2 | 48.5 | 192.4 | +144.0 |
| 17_ctest | 6 | 708.2 | 920.9 | +212.6 | 53.1 | 195.2 | +142.0 |
| 18_install_rules | 4 | 500.3 | 682.0 | +181.6 | 49.0 | 197.8 | +148.8 |
| 19_precompiled_header | 5 | 670.8 | 916.9 | +246.1 | 57.9 | 213.2 | +155.3 |
| 20_zlib | 41 | 2,059.4 | 2,745.9 | +686.6 | 61.5 | 264.1 | +202.6 |
| **All 20 projects** | | **14,901.9** | **19,980.3** | **+5,078.4** | **1,146.2** | **4,137.2** | **+2,990.9** |

## 3. Our engine, phase by phase — CLEAN build

| Project | Wall | Python start+exit | Imports | Parse | DAG | Expand cmds | DB open+load | Check (hash) | Record (save) | Waiting for commands | Files hashed |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 01_basic_exe | 777.7 | 87.3 | 96.4 | 16.3 | 1.6 | 0.1 | 11.6 | 0.0 | 52.2 | 496.9 | 20 (169 KB) |
| 02_static_lib | 934.9 | 81.8 | 96.3 | 14.4 | 1.5 | 0.1 | 11.7 | 0.0 | 65.2 | 661.9 | 19 (170 KB) |
| 03_shared_lib | 1,067.2 | 80.0 | 87.5 | 16.2 | 1.6 | 0.1 | 34.7 | 0.1 | 95.2 | 713.4 | 21 (171 KB) |
| 04_lib_chain | 1,124.3 | 80.5 | 92.8 | 16.9 | 1.9 | 0.1 | 11.4 | 0.1 | 65.1 | 869.2 | 22 (171 KB) |
| 05_generated_header | 1,236.4 | 77.8 | 88.9 | 14.9 | 1.5 | 0.1 | 11.6 | 0.0 | 50.7 | 981.7 | 19 (299 KB) |
| 06_generated_source | 1,400.8 | 80.3 | 86.7 | 15.7 | 1.5 | 0.1 | 11.0 | 0.1 | 145.2 | 1,061.5 | 21 (301 KB) |
| 07_compile_definitions | 710.6 | 81.5 | 89.0 | 14.6 | 1.7 | 0.1 | 9.7 | 0.0 | 40.3 | 463.6 | 17 (168 KB) |
| 08_include_dirs | 688.5 | 78.7 | 84.4 | 16.1 | 1.4 | 0.1 | 14.7 | 0.0 | 39.3 | 456.8 | 19 (168 KB) |
| 09_subdirectories | 932.9 | 81.3 | 86.4 | 18.2 | 1.6 | 0.1 | 11.3 | 0.1 | 54.1 | 669.1 | 21 (171 KB) |
| 10_object_library | 903.8 | 78.7 | 90.9 | 15.6 | 1.6 | 0.1 | 16.3 | 0.0 | 49.3 | 622.8 | 20 (169 KB) |
| 11_custom_target_postbuild | 923.4 | 77.6 | 92.0 | 14.5 | 1.5 | 0.1 | 10.9 | 0.0 | 47.6 | 676.7 | 17 (168 KB) |
| 12_configure_file | 698.9 | 84.9 | 87.4 | 14.2 | 1.5 | 0.1 | 12.2 | 0.0 | 33.1 | 453.4 | 18 (168 KB) |
| 13_multiple_executables | 979.8 | 82.9 | 88.2 | 16.3 | 1.7 | 0.1 | 13.8 | 0.1 | 64.2 | 720.0 | 21 (170 KB) |
| 14_interface_lib | 699.7 | 80.0 | 96.3 | 16.5 | 1.6 | 0.1 | 10.5 | 0.0 | 36.1 | 458.1 | 18 (168 KB) |
| 15_response_files | 946.0 | 79.9 | 87.6 | 14.7 | 1.5 | 0.1 | 12.5 | 0.0 | 57.2 | 680.6 | 21 (171 KB) |
| 16_spaces_in_paths | 689.8 | 78.3 | 92.9 | 14.3 | 1.7 | 0.1 | 11.7 | 0.0 | 33.9 | 449.0 | 18 (168 KB) |
| 17_ctest | 920.9 | 83.1 | 88.4 | 15.7 | 1.5 | 0.1 | 12.2 | 0.0 | 45.4 | 661.8 | 19 (169 KB) |
| 18_install_rules | 682.0 | 79.7 | 86.8 | 14.6 | 1.5 | 0.1 | 11.6 | 0.0 | 34.8 | 453.5 | 17 (168 KB) |
| 19_precompiled_header | 916.9 | 85.8 | 91.0 | 16.1 | 2.1 | 0.1 | 9.8 | 0.0 | 48.8 | 655.9 | 25 (3681 KB) |
| 20_zlib | 2,745.9 | 87.0 | 101.7 | 29.5 | 4.2 | 0.5 | 10.0 | 0.5 | 424.4 | 2,111.6 | 100 (1804 KB) |

## 4. Our engine, phase by phase — NO-OP build (nothing changed)

| Project | Wall | Python start+exit | Imports | Parse | DAG | Expand cmds | DB open+load | Check (hash) | Record (save) | Waiting for commands | Files hashed |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 01_basic_exe | 204.5 | 80.5 | 90.6 | 15.1 | 1.7 | 0.1 | 3.2 | 5.8 | 0.0 | 0.1 | 20 (169 KB) |
| 02_static_lib | 198.6 | 81.6 | 92.0 | 15.3 | 1.4 | 0.1 | 3.2 | 5.2 | 0.0 | 0.1 | 19 (170 KB) |
| 03_shared_lib | 202.0 | 76.7 | 94.9 | 15.0 | 1.6 | 0.1 | 3.2 | 5.8 | 0.0 | 0.1 | 21 (171 KB) |
| 04_lib_chain | 202.3 | 79.0 | 94.2 | 15.6 | 1.5 | 0.1 | 3.1 | 6.4 | 0.0 | 0.2 | 22 (171 KB) |
| 05_generated_header | 203.2 | 76.0 | 93.6 | 15.9 | 1.4 | 0.1 | 3.2 | 5.9 | 0.0 | 0.1 | 19 (299 KB) |
| 06_generated_source | 205.8 | 84.0 | 90.9 | 16.0 | 1.5 | 0.1 | 3.2 | 6.8 | 0.0 | 0.2 | 21 (301 KB) |
| 07_compile_definitions | 203.8 | 80.6 | 96.6 | 14.0 | 1.4 | 0.1 | 3.0 | 4.5 | 0.0 | 0.1 | 17 (168 KB) |
| 08_include_dirs | 195.7 | 77.8 | 91.8 | 15.8 | 1.4 | 0.1 | 3.2 | 5.3 | 0.0 | 0.1 | 19 (168 KB) |
| 09_subdirectories | 200.7 | 79.3 | 89.6 | 16.6 | 1.5 | 0.1 | 3.2 | 5.5 | 0.0 | 0.1 | 21 (171 KB) |
| 10_object_library | 189.0 | 73.0 | 89.6 | 15.6 | 1.5 | 0.1 | 3.2 | 5.6 | 0.0 | 0.2 | 20 (169 KB) |
| 11_custom_target_postbuild | 297.7 | 79.1 | 91.1 | 15.7 | 1.4 | 0.1 | 3.2 | 4.9 | 6.8 | 90.3 | 17 (168 KB) |
| 12_configure_file | 196.1 | 81.8 | 88.4 | 16.6 | 1.5 | 0.1 | 3.0 | 4.5 | 0.0 | 0.1 | 18 (168 KB) |
| 13_multiple_executables | 191.9 | 75.2 | 87.2 | 17.0 | 1.7 | 0.1 | 3.0 | 5.9 | 0.0 | 0.2 | 21 (170 KB) |
| 14_interface_lib | 188.6 | 77.0 | 90.9 | 14.1 | 1.3 | 0.1 | 3.1 | 4.9 | 0.0 | 0.1 | 18 (168 KB) |
| 15_response_files | 194.8 | 79.5 | 89.2 | 15.2 | 1.5 | 0.1 | 3.2 | 5.8 | 0.0 | 0.2 | 21 (171 KB) |
| 16_spaces_in_paths | 192.4 | 77.2 | 90.2 | 13.9 | 1.4 | 0.1 | 3.0 | 4.6 | 0.0 | 0.1 | 18 (168 KB) |
| 17_ctest | 195.2 | 79.8 | 87.9 | 16.4 | 1.5 | 0.1 | 3.3 | 5.5 | 0.0 | 0.2 | 19 (169 KB) |
| 18_install_rules | 197.8 | 78.8 | 87.4 | 17.1 | 1.5 | 0.1 | 3.2 | 4.5 | 0.0 | 0.1 | 17 (168 KB) |
| 19_precompiled_header | 213.2 | 83.9 | 95.9 | 16.7 | 1.9 | 0.1 | 3.5 | 11.8 | 0.0 | 0.2 | 25 (3681 KB) |
| 20_zlib | 264.1 | 80.7 | 118.5 | 30.4 | 4.6 | 0.5 | 4.6 | 37.0 | 0.0 | 0.4 | 100 (1804 KB) |

## 5. Ninja, phase by phase (its own `-d stats`) — CLEAN build

| Project | Wall | .ninja parse | .ninja_log load | .ninja_deps load | node stat | StartEdge | FinishCommand | Rest (start-up + waiting for commands) |
|---|---|---|---|---|---|---|---|---|
| 01_basic_exe | 537.5 | 1.0 | 0.3 | 0.3 | 13.7 | 74.0 | 4.4 | 443.3 |
| 02_static_lib | 697.5 | 0.9 | 0.2 | 0.2 | 14.7 | 80.8 | 4.4 | 596.5 |
| 03_shared_lib | 773.3 | 1.2 | 0.3 | 0.3 | 14.8 | 95.1 | 5.5 | 652.7 |
| 04_lib_chain | 914.4 | 1.3 | 0.3 | 0.2 | 14.6 | 114.9 | 4.9 | 775.4 |
| 05_generated_header | 1,023.9 | 1.1 | 0.2 | 0.2 | 14.2 | 96.0 | 4.7 | 906.4 |
| 06_generated_source | 1,080.0 | 1.0 | 0.3 | 0.3 | 16.3 | 108.6 | 5.3 | 944.8 |
| 07_compile_definitions | 479.7 | 0.9 | 0.2 | 0.2 | 13.3 | 57.7 | 4.0 | 407.1 |
| 08_include_dirs | 502.8 | 0.9 | 0.3 | 0.2 | 13.3 | 61.0 | 3.8 | 420.9 |
| 09_subdirectories | 706.6 | 1.0 | 0.3 | 0.2 | 15.3 | 94.1 | 5.2 | 589.0 |
| 10_object_library | 546.7 | 1.0 | 0.3 | 0.2 | 15.0 | 97.7 | 4.9 | 426.3 |
| 11_custom_target_postbuild | 668.1 | 0.9 | 12.4 | 0.3 | 14.9 | 89.2 | 3.9 | 543.5 |
| 12_configure_file | 518.2 | 0.9 | 0.3 | 0.2 | 12.8 | 67.1 | 4.0 | 428.7 |
| 13_multiple_executables | 797.0 | 1.0 | 0.3 | 0.2 | 15.2 | 133.3 | 5.7 | 634.4 |
| 14_interface_lib | 496.5 | 0.9 | 0.2 | 0.2 | 13.0 | 60.0 | 3.8 | 420.6 |
| 15_response_files | 728.6 | 1.0 | 0.2 | 0.2 | 12.9 | 99.4 | 7.3 | 601.4 |
| 16_spaces_in_paths | 492.5 | 1.0 | 0.3 | 0.2 | 12.6 | 58.4 | 3.7 | 413.7 |
| 17_ctest | 708.2 | 1.1 | 0.3 | 0.2 | 14.5 | 102.0 | 4.4 | 584.7 |
| 18_install_rules | 500.3 | 1.0 | 0.3 | 0.2 | 12.1 | 57.3 | 3.5 | 426.2 |
| 19_precompiled_header | 670.8 | 1.0 | 0.3 | 0.2 | 14.3 | 68.3 | 4.9 | 583.8 |
| 20_zlib | 2,059.4 | 1.6 | 0.4 | 0.3 | 46.5 | 711.5 | 45.2 | 1,297.1 |

## 6. Ninja, phase by phase — NO-OP build

| Project | Wall | .ninja parse | .ninja_log load | .ninja_deps load | node stat | StartEdge | FinishCommand | Rest (start-up + waiting for commands) |
|---|---|---|---|---|---|---|---|---|
| 01_basic_exe | 50.8 | 0.9 | 13.0 | 11.0 | 10.4 | 0.0 | 0.0 | 15.9 |
| 02_static_lib | 48.7 | 0.9 | 12.7 | 10.1 | 11.2 | 0.0 | 0.0 | 14.8 |
| 03_shared_lib | 48.8 | 1.0 | 11.8 | 11.4 | 10.7 | 0.0 | 0.0 | 14.3 |
| 04_lib_chain | 52.2 | 1.6 | 12.6 | 11.7 | 10.3 | 0.0 | 0.0 | 14.7 |
| 05_generated_header | 50.2 | 1.1 | 11.5 | 11.4 | 10.5 | 0.0 | 0.0 | 15.1 |
| 06_generated_source | 54.1 | 1.1 | 13.6 | 12.4 | 10.8 | 0.0 | 0.0 | 15.1 |
| 07_compile_definitions | 49.1 | 0.9 | 11.1 | 11.6 | 10.3 | 0.0 | 0.0 | 14.4 |
| 08_include_dirs | 49.5 | 0.9 | 11.4 | 12.6 | 10.7 | 0.0 | 0.0 | 14.8 |
| 09_subdirectories | 54.1 | 1.0 | 11.7 | 11.5 | 11.0 | 0.0 | 0.0 | 14.2 |
| 10_object_library | 52.3 | 1.0 | 11.8 | 14.9 | 10.9 | 0.0 | 0.0 | 14.1 |
| 11_custom_target_postbuild | 145.1 | 1.0 | 13.8 | 11.3 | 10.8 | 22.0 | 0.6 | 82.0 |
| 12_configure_file | 64.3 | 0.9 | 13.4 | 11.2 | 10.8 | 0.0 | 0.0 | 15.9 |
| 13_multiple_executables | 52.1 | 1.0 | 13.1 | 11.2 | 10.3 | 0.0 | 0.0 | 16.1 |
| 14_interface_lib | 53.4 | 1.1 | 13.5 | 12.1 | 10.5 | 0.0 | 0.0 | 15.4 |
| 15_response_files | 51.5 | 1.1 | 11.5 | 10.5 | 11.7 | 0.0 | 0.0 | 14.8 |
| 16_spaces_in_paths | 48.5 | 0.9 | 10.7 | 11.3 | 10.0 | 0.0 | 0.0 | 14.5 |
| 17_ctest | 53.1 | 1.0 | 12.3 | 12.9 | 11.3 | 0.0 | 0.0 | 15.3 |
| 18_install_rules | 49.0 | 0.9 | 12.5 | 11.2 | 10.5 | 0.0 | 0.0 | 14.3 |
| 19_precompiled_header | 57.9 | 0.9 | 15.1 | 14.2 | 10.5 | 0.0 | 0.0 | 15.2 |
| 20_zlib | 61.5 | 1.7 | 14.2 | 14.1 | 13.2 | 0.0 | 0.0 | 16.2 |

Notes: 'DAG' = producer table + reachable tasks + missing-input check + graphlib prepare (cycle check). 'Check' and 'Record' run in the main thread inside the scheduling loop. 'Waiting for commands' = scheduling-loop time minus Check and Record (mostly gcc running). Ninja's 'Rest' = wall − its listed metrics.
