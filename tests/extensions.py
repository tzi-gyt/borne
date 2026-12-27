"""Extensions: expected refusals, then random programs. Over 300 events, machine code and interpreter must leave the same memory
and give the same verdict, never exceeding the proven duration. Usage: extensions.py bridge [programs] [seed]   (bridge: extensions_bridge.bn)
"""

import os
import random
import subprocess
import sys

H = os.path.dirname(os.path.abspath(__file__))
exe = sys.argv[1]
N = int(sys.argv[2]) if len(sys.argv) > 2 else 200
S = int(sys.argv[3]) if len(sys.argv) > 3 else 1
bad = 0


def go(m, s):
    r = subprocess.run([exe], input=m + s.encode(), capture_output=True, timeout=120)
    return r.returncode, r.stdout.decode(errors="replace")


I = 'import "extension.bn"\n'
P = "fn on_packet(p: Packet) -> Verdict {\n%s\n return Verdict.Allow }"
KO = [
    ("wrong header", "fn on_connect(c: Packet) -> Verdict { return Verdict.Allow }", "expected header"),
    ("forgotten verdict", "fn on_connect(c: Connection) { }", "expected header"),
    ("no hook", "fn main() { }", "no hook defined"),
    ("endless loop", "fn on_second(second: nat) { while true { } }", "no proven time limit"),
    ("while loop that ends, unproven", P % " var i = 0\n while i < 3 { i += 1 }", "no proven time limit"),
    (
        "recursion",
        'fn f(n: 0..=5) -> u32 decreases n { return if n == 0 { 0 } else { f(n - 1) } }\nfn on_second(second: nat) { show(0, "x", f(3)) }',
        "recursion",
    ),
    ("too long", P % ' var s: u32 = 0\n for i in 0..5000 { s = wrap(s + i) }\n show(0, "s", s)', "limit 20000"),
    (
        "too long by accumulation",
        "fn f() -> u32 {\n var s: u32 = 0\n for i in 0..99 { s = wrap(s + i) }\n return s }\n"
        + P % ' for i in 0..99 { show(0, "s", f()) }',
        "limit 20000",
    ),
    ("too much memory", "var t: [16000]u64 = zero\nfn on_second(second: nat) { t[second % 16000] = 1 }", "memory"),
    ("printing", P % ' print("spy")', "display"),
    ("drawing", "fn on_second(second: nat) { draw_pixel(1, 1, 3) }", "unknown"),
    ("raw memory", "trusted fn on_second(second: nat) { mem_store64(5, 5) }", "reserved"),
    ("system function", "extern fn power_off()\nfn on_second(second: nat) { power_off() }", "reserved"),
    ("system file", "fn on_second(second: nat) { fs_delete(3) }", "unknown"),
    ("redefining a system type", "struct Packet { size: 0..4 }\nfn on_second(second: nat) { }", "already defined"),
    ("redefining a system cell", "var verdict_: u8 = 0\nfn on_second(second: nat) { }", "already defined"),
    ("unproven index", "var t: [8]u8 = zero\nfn on_second(second: nat) { t[second] = 1 }", "E201"),
    ("overflow", "var n: u32 = 0\nfn on_second(second: nat) { n = n + 1 }", "E200"),
    ("division", P % ' show(0, "d", 9 / p.size)', "E202"),
]
# discretion: what is typed, and the names of files, influence nothing the network can see
KEY = "var last: u8 = 0\nvar n: u32 = 0\nfn on_key(k: Keypress) -> Verdict {\n%s\n return Verdict.Allow }\n"
NET = "fn on_connect(c: Connection) -> Verdict {\n%s\n return Verdict.Allow }"
SPY = [
    ("key read by the firewall", KEY % " last = k.code" + NET % " if last == 5 { return Verdict.Block }"),
    ("through a condition", KEY % " if k.code == 5 { n = 1 }" + NET % " if n == 1 { return Verdict.Block }"),
    (
        "through an early exit",
        KEY % " if k.code != 5 { return Verdict.Allow }\n n = 1" + NET % " if n == 1 { return Verdict.Block }",
    ),
    (
        "through a function",
        "fn put(x: u8) { last = x }\nfn get() -> u8 { return last }\n"
        + KEY % " put(k.code)"
        + NET % " if get() == 5 { return Verdict.Block }",
    ),
    (
        "through an index",
        "var t: [256]u8 = zero\n" + KEY % " t[k.code] = 1" + NET % " if t[5] == 1 { return Verdict.Block }",
    ),
    (
        "through the number of turns",
        "var t: [256]u8 = zero\n" + KEY % " for i in 0..k.code { n = i }" + NET % " if n == 4 { return Verdict.Block }",
    ),
    ("through the duration alone", KEY % " last = k.code" + NET % ' for i in 0..last { show(0, "x", i) }'),
    (
        "through the clock",
        KEY % " last = k.code"
        + "var m: u8 = 0\nfn on_second(second: nat) { m = last }\n"
        + NET % " if m == 5 { return Verdict.Block }",
    ),
    (
        "through the clock and a condition",
        KEY % " last = k.code"
        + "var m: u8 = 0\nfn on_second(second: nat) { if last == 5 { m = 1 } }\n"
        + NET % " if m == 1 { return Verdict.Block }",
    ),
    (
        "through the clock and an exit",
        KEY % " last = k.code"
        + "var m: u8 = 0\nfn on_second(second: nat) {\n m = 0\n if last != 5 { return }\n m = 1 }\n"
        + NET % " if m == 1 { return Verdict.Block }",
    ),
    (
        "through the clock and a loop",
        KEY % " last = k.code"
        + "var m: u8 = 0\nfn on_second(second: nat) {\n for i in 0..9 {\n m = i\n if last == i { break } } }\n"
        + NET % " if m == 1 { return Verdict.Block }",
    ),
    (
        "through the clock and a call",
        KEY % " last = k.code"
        + "var m: u8 = 0\nvar w: u8 = 0\nfn get() -> u8 { return w }\nfn on_second(second: nat) {\n w = last\n m = get() }\n"
        + NET % " if m == 1 { return Verdict.Block }",
    ),
    (
        "through the place of windows",
        KEY % " last = k.code" + "fn on_window(w: Window) -> Place { return Place(x: last, y: 0, w: 500, h: 400) }",
    ),
    ("through packets", KEY % " last = k.code" + P % " if last == 5 { return Verdict.Block }"),
    (
        "the event itself",
        "fn on_key(k: Keypress) -> Verdict { return Verdict.Allow }\n"
        + NET % " if ev_key_.code == 5 { return Verdict.Block }",
    ),
    (
        "the display read back",
        KEY % ' show(0, "x", k.code)' + NET % " if board_[0].value == 5 { return Verdict.Block }",
    ),
]
SPY = [(n, s, "your keystrokes") for n, s in SPY] + [
    (
        "file name",
        "var x: nat = 0\nfn on_file(a: FileAction) -> Verdict { x = a.name.len\n return Verdict.Allow }\n"
        + NET % " if x == 5 { return Verdict.Block }",
        "your file names",
    ),
    (
        "key kept on the disk",
        "keep var last: u8 = 0\nfn on_key(k: Keypress) -> Verdict { last = k.code\n return Verdict.Allow }",
        "on disk",
    ),
    (
        "key counter kept",
        "keep var n: u64 = 0\nfn on_key(k: Keypress) -> Verdict { n = clamp(n + 1)\n return Verdict.Allow }",
        "on disk",
    ),
]
for name, s, want in SPY:
    KO.append(("leak " + name, s, want))
for name, s, want in KO:
    c, o = go(b"c", I + s)
    ok = c == 0 and want in o and not o.startswith("OK")
    bad += not ok
    print(("ok   refused: " if ok else "BAD  ") + name + ("" if ok else "   " + o[:200]))
for f in ("firewall", "traffic", "vault", "rhythm", "tiling", "smoothness"):
    c, o = go(b"r", open(f"{H}/../programs/{f}.bn").read())
    ok = "same memory" in o
    bad += not ok
    print(("ok   " if ok else "BAD  ") + f + ("" if ok else "   " + o[:300]))


def gen(R):
    """Two sets of variables: public (g) and private (p). One extension in three mixes them, and must be refused if the network can see any of it."""
    mixed = R.random() < 0.3
    c = [0]
    o = [
        "var tg: [16]u32 = zero",
        "var g0: u32 = 3",
        "var g1: u32 = 5",
        "var tp: [16]u32 = zero",
        "var p0: u32 = 3",
        "var p1: u32 = 5",
    ]
    funs = {"g": [], "p": []}
    for w in ("g", "p"):
        V = ["a", "b", f"{w}0", f"{w}1", f"t{w}[k & 15]"] + (["p0", "g1"] if mixed and R.random() < 0.4 else [])
        T = [f"{w}0", f"{w}1", f"t{w}[{R.randint(0, 15)}]", f"t{w}[k & 15]"]
        A = lambda: R.choice(V + [str(R.randint(0, 99)), "k"])

        def ex(d=2):
            if not d or R.random() < 0.3:
                return A()
            k = R.randint(0, 9)
            x, y = ex(d - 1), ex(d - 1)
            return [
                f"({x} & {y})",
                f"({x} ^ {y})",
                f"({x} | {y})",
                f"wrap({x} + {y}, u32)",
                f"wrap({x} * {y}, u32)",
                f"({x} >> {R.randint(0, 31)})",
                f"({x} / {R.randint(1, 50)})",
                f"({x} % {R.randint(1, 50)})",
                f"min({x}, {y})",
                f"max({x}, {y})",
            ][k]

        def block(d, ind):
            L = []
            p = "    " * ind
            for _ in range(R.randint(1, 3)):
                k = R.random()
                c[0] += 1
                v = f"q{c[0]}"
                if d and k < 0.3:
                    L += (
                        [
                            p
                            + (
                                f"for {v} in 0..{R.randint(0, 9)} {{"
                                if R.random() < 0.6
                                else f"for {v} in t{w}[{R.randint(0, 5)}..{R.randint(5, 16)}] {{"
                            ),
                            p + f"    a = wrap(a + {v})",
                        ]
                        + block(d - 1, ind + 1)
                        + (
                            [p + f"    if a % 5 == {R.randint(0, 4)} {{ {R.choice(['break', 'continue'])} }}"]
                            if R.random() < 0.3
                            else []
                        )
                        + [p + "}"]
                    )
                elif d and k < 0.5:
                    L += (
                        [p + f"if {ex()} {R.choice(['<', '>', '==', '!='])} {ex()} {{"]
                        + block(d - 1, ind + 1)
                        + ([p + "} else {"] + block(d - 1, ind + 1) if R.random() < 0.4 else [])
                        + [p + "}"]
                    )
                elif k < 0.56:
                    L += [p + f"if {ex()} % 3 == {R.randint(0, 2)} {{ return {ex(1)} }}"]
                else:
                    L.append(p + f"{R.choice(['a', 'b'] + T)} = wrap({ex(3)})")
            return L

        for i in range(R.randint(1, 3)):
            n = f"{w}f{i}"
            o += (
                [f"fn {n}(k: u32, x: u32) -> u32 {{", "    var a: u32 = x", "    var b: u32 = k"]
                + block(2, 1)
                + ([f"    b = wrap(b + {R.choice(funs[w])}(a, b))"] if funs[w] else [])
                + ["    return wrap(a ^ b)", "}"]
            )
            funs[w].append(n)
    f = lambda w, *a: f"{R.choice(funs[w])}({', '.join(a)})"
    H_ = {
        "connect": (
            "c: Connection",
            f"let r = {f('g', 'c.site.len', 'g0')}",
            f'r % 2 == 0 or is_site(c.site, "{R.choice(["example.org", "a", "net", "doubleclick.net"])}") or has(c.page, "{R.choice(["ads", "xx", "."])}")',
        ),
        "packet": (
            "p: Packet",
            f"let r = {f('g', 'p.address', 'p.size')}",
            "r % 3 == 0 or p.incoming and p.port == 443",
        ),
        "key": ("k: Keypress", f"let r = {f('p', 'k.code', 'g1' if mixed else 'p1')}", "r % 4 == 0 and not k.ctrl"),
        "file": (
            "a: FileAction",
            f"let r = {f('p', 'a.size', 'a.name.len')}",
            'r % 5 == 0 or same(a.name, "example.org") and a.kind == Action.Delete',
        ),
    }
    for h in R.sample(sorted(H_), R.randint(1, 4)):
        a, l, t = H_[h]
        o += [
            f"fn on_{h}({a}) -> Verdict {{",
            "    " + l,
            f"    if {t} {{",
            f'        show({R.randint(0, 7)}, "r", r)',
            "        return Verdict.Block",
            "    }",
            "    return Verdict.Allow",
            "}",
        ]
    if R.random() < 0.5:
        o += (
            [
                "fn on_second(second: nat) {",
                f"    g0 = {f('g', 'clamp(second)', 'g1')}",
                f"    p0 = {f('p', 'g1', 'p1')}",
            ]
            + (
                [
                    R.choice(
                        [
                            "    if p0 % 2 == 0 { g1 = 9 }",
                            "    g0 = 4\n    if p1 % 2 == 0 { return }\n    g0 = 8",
                            "    for i in 0..9 {\n        g1 = i\n        if p0 % 8 == i { break }\n    }",
                        ]
                    )
                ]
                if mixed and R.random() < 0.3
                else []
            )
            + ["}"]
        )
    if R.random() < 0.3:
        o += [
            "fn on_window(w: Window) -> Place {",
            f"    let r = {f('g', 'w.app', 'w.rank')}",
            "    return if r % 2 == 0 { as_is(w) } else { Place(x: r % 900, y: w.y, w: 600, h: 300) }",
            "}",
        ]
    if R.random() < 0.3:
        o += ['fn on_draw(d: Drawing) { measure("time", d.micros) }']
    return I + "\n".join(o) + "\n"


ran = long = leaks = quiet = 0
for q in range(N):
    s = gen(random.Random(S * 100000 + q))
    c, o = go(b"r", s)
    if "same memory" in o:
        ran += 1
        c, o = go(b"p", s)
        if "nothing changes" in o:
            quiet += 1
        elif bad > 5:
            bad += 1
        else:
            bad += 1
            open(f"/tmp/ext_{S}_{q}.bn", "w").write(s)
            print("MISSED LEAK", q, o[:300])
    elif "a site could guess them" in o:
        leaks += 1
    elif "instructions per event, limit" in o:
        long += 1
    elif bad > 5:
        bad += 1
    else:
        bad += 1
        open(f"/tmp/ext_{S}_{q}.bn", "w").write(s)
        print("PROBLEM", q, c, o[:300])
print(
    f"{len(KO)} expected refusals; {N} random extensions: {ran} ran identically, {long} refused as too long, {leaks} as indiscreet; {quiet} show the network nothing when keys and files change; {bad} problem(s)"
)
sys.exit(bad > 0)
