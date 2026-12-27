"""Proven durations (`within`): both compilers must find the same number of steps, and execution must never exceed it.
Usage: durations.py bridge [programs] [seed]"""

import os
import random
import subprocess
import sys
import tempfile

H = os.path.dirname(os.path.abspath(__file__))
exe = sys.argv[1]
N = int(sys.argv[2]) if len(sys.argv) > 2 else 60
S = int(sys.argv[3]) if len(sys.argv) > 3 else 1
B = H + "/../borne"
T = tempfile.mkdtemp()
bad = 0
seen = 0


def gen(R):
    """Each function also counts its real steps in the global n: a call or a turn = 1."""
    fns = []
    out = ["var n: u64 = 0", "var t: [40]u32 = zero"]

    def block(d, ind, names, depth_calls):
        L = []
        p = "    " * ind
        for _ in range(R.randint(1, 3)):
            k = R.random()
            if k < 0.45 and d:
                v = f"v{ind}_{R.randint(0, 999)}"
                form = R.randint(0, 5)
                a = R.randint(0, 6)
                b = a + R.randint(0, 9)
                hd = [
                    f"for {v} in {a}..{b}",
                    f"for {v} in {a}..={b}",
                    f"for {v} in reversed {a}..{b}",
                    f"for {v} in {a}..{b + 1} step {R.randint(1, 4)}",
                    f"for {v} in t[{a}..{b}]",
                    f"for {v} in 0..k",
                ][form]
                L += [p + hd + " {", p + "    n = clamp(n + 1)"] + block(d - 1, ind + 1, names, depth_calls)
                if R.random() < 0.25:
                    L += [p + f"    if n % {R.randint(2, 9)} == 0 {{ {R.choice(['break', 'continue'])} }}"]
                L += [p + "}"]
            elif k < 0.6 and d:
                L += (
                    [p + f"if t[{R.randint(0, 39)}] % 2 == {R.randint(0, 1)} {{"]
                    + block(d - 1, ind + 1, names, depth_calls)
                    + [p + "}"]
                )
            elif k < 0.8 and names:
                L += [
                    p + "n = clamp(n + 1)",
                    p + f"{R.choice(names)}({R.choice(['k', str(R.randint(0, 7)), 'min(k, 3)'])})",
                ]
            else:
                L += [p + f"t[{R.randint(0, 39)}] = wrap(t[{R.randint(0, 39)}] * 7 + {R.randint(0, 99)})"]
        return L

    for f in range(R.randint(1, 5)):
        out += [f"fn f{f}(k: 0..=7) {{"] + block(3, 1, list(fns), 0) + ["}"]
        fns.append(f"f{f}")
    out += ["fn main() {"] + [x for f in fns for x in ("    n = 0", f"    {f}(7)", f'    print("{f} {{n}}")')] + ["}"]
    return "\n".join(out) + "\n", fns


for q in range(N):
    src, fns = gen(random.Random(S * 1000 + q))
    p = T + "/p.bn"
    # the exact limit must be accepted, one step less must be refused
    mine = dict(
        l.split()
        for l in subprocess.run([exe], input=b"d" + src.encode(), capture_output=True, text=False)
        .stdout.decode()
        .split("\n")
        if len(l.split()) == 2 and l.split()[1].isdigit()
    )
    ref = {}
    for f in fns:
        s = int(mine.get(f, -1))
        for lim, want in ((s, 0), (s - 1, 1)):
            if lim < 0:
                continue
            open(p, "w").write(src.replace(f"fn {f}(k: 0..=7) {{", f"fn {f}(k: 0..=7) within {lim} {{"))
            r = subprocess.run([B, "check", p], capture_output=True, text=True)
            seen += 1
            if (r.returncode != 0) != bool(want):
                bad += 1
                print("DISAGREEMENT", q, f, lim, (r.stdout + r.stderr)[:300])
    open(p, "w").write(src)
    r = subprocess.run([B, "run", p], capture_output=True, text=True)
    for l in r.stdout.split("\n"):
        w = l.split()
        if len(w) == 2 and int(w[1]) > int(mine[w[0]]):
            bad += 1
            print("WRONG DURATION", q, l, mine[w[0]])
    if r.returncode:
        bad += 1
        print("program refused", q, r.stderr[:300])
print(f"{N} programs, {seen} limits tried in both compilers, {bad} problem(s)")
sys.exit(bad > 0)
