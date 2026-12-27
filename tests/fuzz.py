"""Compares thousands of Borne expressions with Python's exact arithmetic (optimised and --verify)."""

import json
import os
import random
import re
import subprocess
import sys

R = random.Random(int(sys.argv[1]) if len(sys.argv) > 1 else 1)
NB = int(sys.argv[2]) if len(sys.argv) > 2 else 300
T = {f"u{b}": (0, 2**b - 1) for b in (8, 16, 32, 64)} | {
    f"i{b}": (-(2 ** (b - 1)), 2 ** (b - 1) - 1) for b in (8, 16, 32, 64)
}
here = os.path.dirname(os.path.abspath(__file__))
borne = os.path.join(here, "..", "borne")
vs = []
for i in range(40):
    if R.random() < 0.5:
        tn = R.choice(list(T))
        lo, hi = T[tn]
    else:
        lo = R.choice([0, 0, 1, -5, -300, R.randint(-(10**6), 10**6)])
        hi = lo + R.choice([1, 7, 255, 300, 70000, 2**31, 2**40])
        tn = f"{lo}..={hi}"
    vs.append((f"v{i}", tn, R.choice([lo, hi, R.randint(lo, hi), max(lo, min(hi, 0))])))
val = {n: v for n, _, v in vs}


class Bad(Exception):
    pass


def ex(d):
    if d == 0 or R.random() < 0.15:
        if R.random() < 0.7:
            n = R.choice(vs)[0]
            return n, val[n]
        c = R.choice([0, 1, 2, 3, 7, 10, 255, 256, 65535, 2**31, -1, -2, -7, R.randint(-1000, 1000)])
        return (str(c) if c >= 0 else f"({c})"), c
    k = R.random()
    a, x = ex(d - 1)
    if k < 0.55:
        b, y = ex(d - 1)
        op = R.choice("+-*/%&|^+-*")
        if op in "/%":
            if y == 0:
                return f"(({a}) {op} ({b}) else 77)", 77
            r = x // y if op == "/" else x % y
            return f"(({a}) {op} ({b}) else 77)", r
        return f"({a} {op} {b})", eval(f"x {op} y")
    if k < 0.62:
        s = R.randint(0, 20)
        o = R.choice(["<<", ">>"])
        return f"({a} {o} {s})", x << s if o == "<<" else x >> s
    t = R.choice(list(T))
    lo, hi = T[t]
    if k < 0.74:
        return f"wrap({a}, {t})", (x - lo) % (hi - lo + 1) + lo
    if k < 0.86:
        return f"clamp({a}, {t})", max(lo, min(hi, x))
    if k < 0.90:
        return f"(fit({a}, {t}) else 5)", x if lo <= x <= hi else 5
    b, y = ex(d - 1)
    if k < 0.94:
        return f"min({a}, {b})", min(x, y)
    if k < 0.97:
        return f"max({a}, {b})", max(x, y)
    c, z = ex(d - 1)
    return f"(if {a} < {b} {{ {c} }} else {{ {a} }})", z if x < y else x


exps = [ex(R.randint(1, 5)) for _ in range(NB)]


def build(ids):
    s = "".join(f"var {n}: {t} = {v}\n" for n, t, v in vs)
    lines = {}
    for i in ids:
        s += f'fn q{i}() {{ print("{i} ", {exps[i][0]}) }}\n'
        lines[s.count(chr(10))] = i
    s += "fn main() {\n" + "".join(f"  q{i}()\n" for i in ids) + "}\n"
    return s, lines


ids = list(range(NB))
p = f"/tmp/fuzz{os.getpid()}.bn"
for _ in range(6):
    s, lines = build(ids)
    open(p, "w").write(s)
    r = subprocess.run([borne, "check", p, "--json"], capture_output=True, text=True)
    if r.returncode == 0:
        break
    try:
        bad = {lines[e["line"]] for e in json.loads(r.stdout)}
    except Exception:
        print(r.stdout[-500:], r.stderr[-3000:])
        sys.exit(1)
    ids = [i for i in ids if i not in bad]
tot = 0
for mode in ([], ["--verify"]):
    r = subprocess.run([borne, "run", p] + mode, capture_output=True, text=True)
    got = dict(l.split(" ") for l in r.stdout.split("\n") if " " in l)
    ko = [i for i in ids if got.get(str(i)) != str(exps[i][1])]
    for i in ko[:4]:
        print("DIFFERENCE", mode, i, exps[i], "got", got.get(str(i)))
    if ko or r.returncode:
        print(r.stderr[-800:], r.returncode)
        print({n: (t, v) for n, t, v in vs if any(re.search(rf"\b{n}\b", exps[i][0]) for i in ko[:4])})
        sys.exit(1)
if "FUZZ_SAVE" in os.environ:  # bridge.py collects programs this way
    os.replace(p, os.environ["FUZZ_SAVE"])
else:
    os.remove(p)
print(
    f"seed {sys.argv[1] if len(sys.argv)>1 else 1}: {len(ids)}/{NB} expressions accepted, all exact (optimised + verified)"
)
