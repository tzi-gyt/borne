"""BorneOS's studio (check, translate to machine code, run) against other tools that also start from source code.
Total time, from source to result. Results: studio.json. Usage: studio.py bridge [passes]"""

import json
import os
import subprocess
import sys
import tempfile
import time

os.chdir(os.path.dirname(os.path.abspath(__file__)) + "/studio")
exe = sys.argv[1]
R = int(sys.argv[2]) if len(sys.argv) > 2 else 5
T = tempfile.mkdtemp()


def pipe(mode, n):
    d = mode + open(n + ".bn", "rb").read()
    return lambda: subprocess.run([exe], input=d, capture_output=True).stdout


def sh(c):
    return lambda: subprocess.run(c, shell=True, capture_output=True, check=True).stdout


res = {}
for n in ("sieve", "matrices", "sort", "fib"):
    L = {
        "Studio (machine code)": pipe(b"j", n),
        "Studio (interpreter)": pipe(b"r", n),
        "borne build": sh(f"../../borne build {n}.bn -o {T}/b && {T}/b"),
        "gcc -O2": sh(f"gcc -O2 {n}.c -o {T}/g && {T}/g"),
        "tcc -run": sh(f"tcc -run {n}.c"),
        "Node.js": sh(f"node {n}.js"),
        "LuaJIT": sh(f"luajit {n}.lua"),
        "Python 3": sh(f"python3 {n}.py"),
    }
    out = {}
    res[n] = {}
    for k, f in L.items():
        best = 1e9
        for _ in range(R if k != "Python 3" else 1):
            t = time.perf_counter()
            o = f()
            best = min(best, time.perf_counter() - t)
        res[n][k] = best * 1000
        out[k] = o.strip()[:12]
    print(n, out)
ks = list(next(iter(res.values())))
print(f"{'ms, from source to result':28}" + "".join(f"{n:>10}" for n in res))
for k in ks:
    print(f"{k:28}" + "".join(f"{res[n][k]:10.1f}" for n in res))
json.dump(res, open("../studio.json", "w"), indent=1, ensure_ascii=False)
