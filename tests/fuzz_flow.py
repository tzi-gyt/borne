"""Random programs (loops, conditions, arrays, mut calls). Refused lines are removed;
everything Borne accepts runs with --verify: a false proof triggers a stop (ud2)."""

import json
import os
import random
import subprocess
import sys

seed = int(sys.argv[1])
R = random.Random(seed)
here = os.path.dirname(os.path.abspath(__file__))
borne = os.path.join(here, "..", "borne")
NF = int(sys.argv[2]) if len(sys.argv) > 2 else 40


class G:
    def __init__(s):
        s.n = 0
        s.lines = []
        s.ints = []
        s.mut = []
        s.arrs = []
        s.ind = 1

    def new(s, p):
        s.n += 1
        return f"{p}{s.n}"

    def at(s, d=1):
        k = R.random()
        if k < 0.5 and s.ints:
            return R.choice(s.ints)
        if k < 0.6:
            return R.choice(s.arrs) + ".len"
        if k < 0.7:
            return R.choice(["st.a", "st.b", "gi", "gj"])
        if k < 0.8:
            return f"{R.choice(s.arrs)}[{s.ix()}]"
        return str(R.choice([0, 1, 2, 3, 5, 7, 8, 9, 15, 16, 100, 255]))

    def ix(s):
        k = R.random()
        v = R.choice(s.ints) if s.ints else "0"
        return (
            v
            if k < 0.6
            else (
                f"{v} + {R.randint(1,2)}"
                if k < 0.75
                else f"{v} - 1" if k < 0.9 else f"({v} + {R.choice(s.ints or ['1'])}) / 2"
            )
        )

    def ex(s, d=2):
        k = R.random()
        if d == 0 or k < 0.4:
            return s.at()
        if k < 0.75:
            return f"{s.ex(d-1)} {R.choice('+-+-*')} {s.at()}"
        if k < 0.82:
            return (
                f"({s.ex(d-1)}) / {R.choice([2, 2, 3])}"
                if R.random() < 0.8
                else f"({s.ex(d-1)}) >> {R.choice([0, 1, 2])}"
            )
        if k < 0.87:
            return f"({s.ex(d-1)}) % {R.choice([str(R.randint(1, 9)), R.choice(s.arrs) + '.len'])}"
        if k < 0.93:
            return f"{R.choice(['min', 'max'])}({s.ex(d-1)}, {s.at()})"
        return f"(if {s.co()} {{ {s.at()} }} else {{ {s.at()} }})"

    def co(s):
        c = f"{s.at()} {R.choice(['<', '<', '<=', '>', '>=', '==', '!='])} {s.at()}"
        k = R.random()
        if k < 0.25:
            c += f" {R.choice(['and', 'or'])} {s.at()} < {s.at()}"
        elif k < 0.3:
            c = f"not ({c})"
        return c

    def w(s, t):
        s.lines.append("  " * s.ind + t)

    def lv(s):
        k = R.random()
        if k < 0.55 and s.mut:
            return R.choice(s.mut)
        if k < 0.75:
            return f"{R.choice(['t', 'gt', 'u'])}[{s.ix()}]"
        return R.choice(["st.a", "st.b", "gi", "gj"])

    def blk(s, d, body=None):
        a, m = list(s.ints), list(s.mut)
        s.ind += 1
        if body:
            s.w(body)
        for _ in range(R.randint(1, 4)):
            s.st(d - 1)
        s.ind -= 1
        s.ints, s.mut = a, m

    def st(s, d):
        k = R.random()
        if k < 0.16:
            e = s.ex()
            v = s.new("x")
            s.w(f"let {v} = {e}")
            s.ints.append(v)
        elif k < 0.27:
            e = s.ex(1)
            v = s.new("m")
            s.w(f"var {v}: {R.choice(['nat', 'nat', 'u8', 'i32', '0..=16', '0..=8'])} = {e}")
            s.ints.append(v)
            s.mut.append(v)
        elif k < 0.42:
            l = s.lv()
            s.w(f"{l} = {s.ex()}")
        elif k < 0.55 and s.mut:
            v = R.choice(s.mut)
            s.w(f"{v} {R.choice(['+=', '-=', '+='])} {R.choice(['1', '1', '2', s.at()])}")
        elif k < 0.60:
            s.w(
                R.choice(
                    [
                        f"bump(mut {s.lv()})",
                        "poke()",
                        f"sets(mut st, {s.at()})",
                        f"fil(mut t, {s.at()})",
                        f"swap(t[{s.ix()}], u[{s.ix()}])",
                    ]
                )
            )
        elif d <= 0:
            s.w(f"mix({s.at()})")
        elif k < 0.75:
            s.w(f"if {s.co()} {{")
            s.blk(d)
            if R.random() < 0.4:
                s.w("} else {")
                s.blk(d)
            s.w("}")
        elif k < 0.9:
            v = s.new("i")
            a = R.choice(["0", "0", "1", s.at()])
            b = R.choice([R.choice(s.arrs) + ".len", s.at(), R.choice(s.arrs) + ".len - 1"])
            s.w(f"for {v} in {R.choice(['', '', 'reversed '])}{a}..{b} {{")
            i0 = list(s.ints)
            s.ints.append(v)
            s.blk(d, "if fuel() { break }")
            s.ints = i0
            s.w("}")
        else:
            s.w(f"while {s.co()} {{")
            s.blk(d, "if fuel() { break }")
            if R.random() < 0.3:
                s.w("  if gj > 3 { continue }")
            s.w("}")


HEAD = """struct S { a: nat, b: 0..=16 }
var gi: 0..=16 = 3
var gj: nat = 2
var gt: [8]0..=16 = zero
var acc: u64 = 1
var fu: u32 = 0
fn mix(x: i64) { acc = wrap(acc * 31 + x) }
fn fuel() -> bool {
  fu = clamp(fu + 1)
  return fu > 3000 }
fn bump(mut x: nat) { x = clamp(x + 9) }
fn poke() {
  gi = (gi + 5) % 17
  gj = 900 }
fn sets(mut s: S, v: nat) {
  s.a = v
  s.b = 16 }
fn fil(mut t: []0..=16, v: 0..=16) { for i in 0..t.len { t[i] = v } }
"""
fs = []
src = HEAD
for f in range(NF):
    g = G()
    g.arrs = ["t", "gt", "u"]
    g.w("fu = 0")
    g.w("var st = S(a: 4, b: 5)")
    for _ in range(R.randint(4, 9)):
        g.st(3)
    for v in g.ints:
        g.w(f"mix(clamp({v}))")
    for a in g.arrs:
        g.w(f"for e{a} in {a} {{ mix(e{a}) }}")
    g.w("mix(st.b)")
    fs.append(g)
    src += f"fn q{f}(mut t: []0..=16, mut u: [16]0..=16) {{\n" + "\n".join(g.lines) + "\n}\n"
main = "fn main() {\n var a: [40]0..=16 = zero\n var b: [16]0..=16 = zero\n for i in 0..40 { a[i] = i * 7 % 17 }\n"
for f in range(NF):
    for l in (0, 1, 5, 8, 40):
        main += f" q{f}(mut a[0..{l}], mut b)\n"
    main += f' print("{f} {{acc}}")\n'
src += main + "}\n"
p = f"/tmp/flow{os.getpid()}.bn"
lines = src.split("\n")
n0 = len([l for l in lines if l.strip()])
for it in range(30):
    open(p, "w").write("\n".join(lines))
    r = subprocess.run([borne, "check", p, "--json"], capture_output=True, text=True)
    if r.returncode == 0:
        break
    try:
        es = json.loads(r.stdout)
    except Exception:
        print("CRASH", seed, r.stderr[-1500:], p)
        sys.exit(1)
    for l in {e["line"] - 1 for e in es}:
        s = lines[l]
        t = s.strip()
        if t.startswith("if fuel"):
            lines[l] = ""
            continue
        if t.startswith(("}", "fn")) or l < HEAD.count("\n"):
            if t.startswith("} else"):
                lines[l] = "} else {"
            continue
        if t.endswith("{"):
            lines[l] = "  if gj > 1 {" if not t.startswith(("while", "for")) else f"  for z{l} in 0..3 {{"
        else:
            lines[l] = ""
else:
    print("did not converge", seed, es[:3])
    sys.exit(1)
n1 = len([l for l in lines if l.strip()])
outs = []
for mode in ([], ["--verify"]):
    r = subprocess.run([borne, "run", p] + mode, capture_output=True, text=True)
    outs.append(r.stdout)
    if r.returncode:
        print("FALSE PROOF or crash", seed, mode, r.returncode, r.stderr[-400:], r.stdout[-60:], p)
        sys.exit(1)
if outs[0] != outs[1]:
    print("DIVERGENCE", seed, p)
    sys.exit(1)
if "FUZZ_SAVE" in os.environ:  # bridge.py collects programs this way
    os.replace(p, os.environ["FUZZ_SAVE"])
else:
    os.remove(p)
print(f"seed {seed}: {n1}/{n0} lines accepted, no false proof")
