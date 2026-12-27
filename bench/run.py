"""Compiles and runs the 12 algorithms in each language; keeps the best of R passes. Results: results.json"""

import json
import os
import subprocess
import sys

os.chdir(os.path.dirname(os.path.abspath(__file__)))
O = "/tmp/bornebench"
os.makedirs(O, exist_ok=True)
R = int(sys.argv[1]) if len(sys.argv) > 1 else 5
sh = lambda c: subprocess.run(c, shell=True, check=True, capture_output=True, text=True).stdout
sh(f"../borne build bench.bn -o {O}/borne")
sh(f"clang -O3 -march=native bench.c -o {O}/clang -lm")
sh(f"gcc -O3 -march=native bench.c -o {O}/gcc -lm")
sh(f"rustc -C opt-level=3 -C target-cpu=native -C codegen-units=1 -C lto=fat bench.rs -o {O}/rust 2>&1")
sh(f"go build -o {O}/go bench.go")
sh(f"javac -d {O} Bench.java 2>&1")
cmds = {
    "Borne": f"{O}/borne",
    "C (clang)": f"{O}/clang",
    "C (gcc)": f"{O}/gcc",
    "Rust": f"{O}/rust",
    "Go": f"{O}/go",
    "Java": f"java -cp {O} Bench 2>/dev/null",
    "JavaScript": "node bench.js",
}
res, chk = {}, {}
for _ in range(R):
    for l, c in cmds.items():
        for line in sh(c).strip().split("\n"):
            n, t, k = line.split(" ")
            res.setdefault(n, {})
            res[n][l] = min(res[n].get(l, 1e18), int(t) / 1e6)
            chk.setdefault(n, {})[l] = k
for n in res:
    vs = set(chk[n].values())
    if len(vs) > 1:
        print("rounding difference (FMA)", n, chk[n])
json.dump(res, open("results.json", "w"), indent=1)
ls = list(cmds)
print(f"{'ms':12}" + "".join(f"{l:>12}" for l in ls))
for n, r in res.items():
    print(f"{n:12}" + "".join(f"{r[l]:12.1f}" for l in ls))
import math

g = {l: math.exp(sum(math.log(r[l] / r["Borne"]) for r in res.values()) / len(res)) for l in ls}
print(f"{'geo. mean':12}" + "".join(f"{g[l]:12.2f}" for l in ls))
