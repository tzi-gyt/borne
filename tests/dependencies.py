"""Proven dependencies (`from`). Three checks on random programs:
1. both compilers find the same ones; 2. removing a single name from the list gets the program refused;
3. at run time, changing a value that is not in the list never changes the result.
Usage: dependencies.py bridge [programs] [seed]"""

import os
import random
import subprocess
import sys
import tempfile

H = os.path.dirname(os.path.abspath(__file__))
exe = sys.argv[1]
N = int(sys.argv[2]) if len(sys.argv) > 2 else 40
S = int(sys.argv[3]) if len(sys.argv) > 3 else 1
B = H + "/../borne"
T = tempfile.mkdtemp()
bad = seen = runs = clean = 0
GL = ["g0", "g1", "g2"]
HEAD = "enum Form { Empty, One(v: u32), Two(v: u32, w: u32) }\nstruct Duo { x: u32, y: [4]u32 }\nvar g0: u32 = 0\nvar g1: u32 = 0\nvar g2: [4]u32 = zero\n"
SIG = "(a: u32, b: u32, c: u32, mut m: u32) -> u32"


def gen(R):
    out, fns = [HEAD], []

    def ex(v, d=2):
        k = R.random()
        if d == 0 or k < 0.45:
            return R.choice(v + ["g0", "g1", f"g2[{R.randint(0, 3)}]"] + [str(R.randint(0, 9))])
        if k < 0.7:
            return f"({ex(v, d - 1)} {R.choice(['&', '|', '^'])} {ex(v, d - 1)})"
        if k < 0.78:
            return f"wrap({ex(v, d - 1)} * {R.randint(2, 9)} + 1, u32)"
        if k < 0.86:
            return f"g2[{ex(v, d - 1)} % 4]"
        if k < 0.95:
            return f"(if {co(v, d - 1)} {{ {ex(v, d - 1)} }} else {{ {ex(v, d - 1)} }})"
        return f"min({ex(v, d - 1)}, {ex(v, d - 1)})"

    def co(v, d=1):
        c = f"{ex(v, d)} % {R.randint(2, 4)} {R.choice(['==', '!=', '>'])} {R.randint(0, 2)}"
        return c + f" {R.choice(['and', 'or'])} {ex(v, 0)} % 2 == {R.randint(0, 1)}" if R.random() < 0.3 else c

    def block(v, w, d, ind, loop):
        v, w = list(v), list(w)
        L = []
        p = "    " * ind
        for _ in range(R.randint(1, 3)):
            k = R.random()
            n = f"x{R.randint(0, 9999)}"
            if k < 0.2:
                L.append(p + f"var {n}: u32 = {ex(v)}")
                L.append(p + f"{n} = {n} ^ {R.randint(1, 9)}")
                v.append(n)
                w.append(n)
            elif k < 0.45:
                L.append(p + f"{R.choice(w + ['g0', 'g1', f'g2[{ex(v, 1)} % 4]'])} = {ex(v)}")
            elif k < 0.6 and d:
                L += (
                    [p + f"if {co(v)} {{"]
                    + block(v, w, d - 1, ind + 1, loop)
                    + ([p + "} else {"] + block(v, w, d - 1, ind + 1, loop) if R.random() < 0.4 else [])
                    + [p + "}"]
                )
            elif k < 0.72 and d:
                hd = R.choice([f"for {n} in 0..{R.randint(1, 5)}", f"for {n} in 0..{ex(v, 1)} % 4", f"for {n} in g2"])
                L += [p + hd + " {"] + block(v + [n], w, d - 1, ind + 1, True) + [p + "}"]
            elif k < 0.78:
                L.append(p + f"if {co(v)} {{ return {ex(v)} }}")
            elif k < 0.82 and loop:
                L.append(p + f"if {co(v)} {{ {R.choice(['break', 'continue'])} }}")
            elif k < 0.88:
                L += [
                    p + f"let {n} = if {co(v)} {{ Form.One({ex(v, 1)}) }} else {{ Form.Two({ex(v, 1)}, {ex(v, 1)}) }}",
                    p + f"match {n} {{",
                    p + f"    Form.One(q) => {R.choice(w)} = q",
                    p + f"    Form.Two(q, r) => {R.choice(w)} = q ^ r",
                    p + "    else => { }",
                    p + "}",
                ]
            elif k < 0.92:
                L += [
                    p + f"var {n} = Duo(x: {ex(v, 1)}, y: g2)",
                    p + f"{n}.y[{ex(v, 1)} % 4] = {ex(v, 1)}",
                    p + f"{R.choice(w)} = {n}.y[{R.randint(0, 3)}] | {n}.x",
                ]
            elif fns:
                L.append(
                    p
                    + (f"{R.choice(w)} = " if R.random() < 0.5 else "_ = ")
                    + (
                        f"{R.choice(fns)}({ex(v)}, {ex(v)}, {ex(v, 1)}, mut {R.choice(['g0', 'm'])})"
                        if R.random() < 0.7
                        else f"{R.choice(fns)}(b: {ex(v, 1)}, a: {ex(v, 1)}, m: mut m, c: 3)"
                    )
                )
        return L

    for f in range(R.randint(1, 5)):
        # a call never passes g0 as mut to a function that reads it: the compiler would refuse
        out += (
            [f"fn f{f}{SIG} {{"]
            + block(["a", "b", "c", "m"], ["m"], 3, 1, False)
            + [f"    return {ex(['a', 'b', 'c', 'm'])}", "}"]
        )
        fns.append(f"f{f}")
    return "\n".join(out).replace("mut g0)", "mut m)") + "\n", fns


def refer(src):
    p = T + "/p.bn"
    open(p, "w").write(src)
    return subprocess.run([B, "check", p], capture_output=True, text=True)


for q in range(N):
    R = random.Random(S * 1000 + q)
    src, fns = gen(R)
    o = subprocess.run([exe], input=b"f" + (src + "fn main() { }\n").encode(), capture_output=True).stdout.decode()
    dep = {l.split(" :")[0]: l.split(" :")[1].split() for l in o.split("\n") if " :" in l and l.split(" :")[0] in fns}
    if len(dep) != len(fns) and "E402" in o:
        continue  # code never reached: refused before the analysis
    if len(dep) != len(fns):
        bad += 1
        print("REFUSED", q, o[:300], refer(src + "fn main() { }\n").stderr[:300])
        continue
    full = src
    for f in fns:
        if dep[f]:
            full = full.replace(f"fn {f}{SIG} {{", f"fn {f}{SIG} from {', '.join(dep[f])} {{")
    r = refer(full + "fn main() { }\n")
    seen += 1
    if r.returncode:
        bad += 1
        print("DISAGREEMENT", q, r.stderr[:400])
    for f in fns:  # one name less: refused by both
        if len(dep[f]) < 2:
            continue
        gone = R.choice(dep[f])
        less = [x for x in dep[f] if x != gone]
        one = src.replace(f"fn {f}{SIG} {{", f"fn {f}{SIG} from {', '.join(less)} {{") + "fn main() { }\n"
        r = refer(one)
        seen += 1
        m = subprocess.run([exe], input=b"c" + one.encode(), capture_output=True).stdout.decode()
        if "E420" not in r.stderr or f"`{gone}`" not in r.stderr or "420" not in m:
            bad += 1
            print("WRONGLY ACCEPTED", q, f, gone, r.stderr[:200], m[:200])
    # execution: each input varies alone
    names = ["a", "b", "c", "m", "g0", "g1", "g2"]
    main = ["fn main() {", "    var m: u32 = 0", "    var r: u32 = 0"]
    plan = []
    for f in fns:
        for t in range(4):
            base = {x: R.randint(0, 9) for x in names}
            for x in [None] + [y for y in names if y not in dep[f]]:
                for w in range(3 if x else 1):
                    v = dict(base)
                    if x:
                        v[x] = R.choice([0, 1, 2, 3, 4, 5, 7, 11, 2**31])
                    main += [
                        f"    m = {v['m']}",
                        f"    g0 = {v['g0']}",
                        f"    g1 = {v['g1']}",
                        f"    g2 = [{v['g2']}, {v['g2'] + 1}, 5, {v['g2'] * 3 % 2**32}]",
                        f"    r = {f}({v['a']}, {v['b']}, {v['c']}, mut m)",
                        '    print("{r} {m}")',
                    ]
                    plan.append((f, t, x))
    p = T + "/r.bn"
    open(p, "w").write(src + "\n".join(main) + "\n}\n")
    r = subprocess.run([B, "run", p], capture_output=True, text=True)
    L = r.stdout.split("\n")
    if r.returncode:
        bad += 1
        print("RUN", q, r.returncode, r.stderr[:300])
        continue
    ref = None
    for (f, t, x), l in zip(plan, L):
        if x is None:
            ref = l.split()
            continue
        got = l.split()
        runs += 1
        if got[0] != ref[0] or x != "m" and got[1] != ref[1]:
            bad += 1
            print("MISSED DEPENDENCY", q, f, x, ref, got)
    clean += sum(len(names) - len(d) for d in dep.values())
print(
    f"{N} programs, {seen} lists compared, {runs} runs where an unlisted value changes ({clean} independences announced), {bad} problem(s)"
)
sys.exit(bad > 0)
