"""Every trap must be REFUSED with the right code; every sound variant must be accepted."""

import json
import os
import subprocess
import sys

here = os.path.dirname(os.path.abspath(__file__))
borne = os.path.join(here, "..", "borne")
TRAPS = [
    ("E201", "read outside an array", "fn f(a: []u8, i: u32) -> u8 { return a[i] }"),
    ("E201", "off by one", "fn f(a: []u8) -> u8 {\n var s: u8 = 0\n for i in 0..=a.len { s = a[i] }\n return s }"),
    ("E201", "negative index", "fn f(a: [8]u8, i: i32) -> u8 {\n if i < 8 { return a[i] }\n return 0 }"),
    (
        "E201",
        "stale bound after a modification",
        "fn f(a: []u8) -> u8 {\n var i = 0\n if i < a.len {\n i += 5\n return a[i] }\n return 0 }",
    ),
    (
        "E201",
        "bound modified inside the loop",
        "fn f(a: []u8) -> u8 {\n var n = a.len\n var r: u8 = 0\n for i in 0..10 {\n if i < n { r = a[i] }\n n = 50 }\n return r }",
    ),
    (
        "E201",
        "index invalidated by a mut call",
        "fn g(mut i: nat) { i = 99 }\nfn f(a: []u8) -> u8 {\n var i = 0\n if i < a.len {\n g(mut i)\n return a[i] }\n return 0 }",
    ),
    (
        "E201",
        "global index modified by a function",
        "var k: u32 = 0\nvar t: [4]u8 = zero\nfn g() { k = 77 }\nfn f() -> u8 {\n if k < 4 {\n g()\n return t[k] }\n return 0 }",
    ),
    ("E201", "wrong buffer length", "fn f(mut d: []u8, s: []u8) { for i in 0..s.len { d[i] = s[i] } }"),
    ("E203", "reversed slice", "fn g(s: []u8) { }\nfn f(s: []u8, a: nat, b: nat) { if b <= s.len { g(s[a..b]) } }"),
    ("E200", "addition overflow", "fn f(a: u32, b: u32) -> u32 { return a + b }"),
    ("E200", "counter overflow", "fn f(mut c: u8) { c += 1 }"),
    ("E200", "subtraction below zero", "fn f(a: u32, b: u32) -> u32 { return a - b }"),
    ("E200", "silent truncation", "fn f(a: u32) -> u8 { return a }"),
    ("E200", "silent sign change", "fn f(a: i32) -> u32 { return a }"),
    ("E200", "absolute value of the minimum", "fn f(a: i32) -> i32 { return abs(a) }"),
    ("E202", "division by zero", "fn f(a: u32, b: u32) -> u32 { return a / b }"),
    ("E202", "modulo by zero", "fn f(a: u32, n: []u8) -> nat { return a % n.len }"),
    ("E204", "excessive shift", "fn f(a: u32, s: u8) -> u64 { return wrap(a << s) }"),
    (
        "E411",
        "huge copy on the stack",
        "struct B { d: [3000000]u8 }\nvar g: B = zero\nfn f() -> u8 {\n let b = g\n return b.d[0] }",
    ),
    ("E510", "branch on a secret", "fn f(k: secret u8) -> u8 {\n if k == 0 { return 1 }\n return 0 }"),
    ("E510", "table indexed by a secret", "fn f(t: [256]u8, k: secret u8) -> u8 { return t[k] }"),
    ("E510", "division by a secret", "fn f(k: secret u8) -> u8 { return clamp(100 / (k + 1)) }"),
    ("E511", "secret displayed", "fn f(k: secret u8) -> u8 { return k }"),
    ("E511", "secret stored in the clear", "var log: [4]u8 = zero\nfn f(k: secret u8) { log[0] = k }"),
    (
        "E520",
        "isolated code that reaches the network",
        "trusted(net) fn send(c: u8) { }\nfn helper(c: u8) { send(c) }\nfn scan(s: []u8) denies net { if s.len > 0 { helper(s[0]) } }",
    ),
    (
        "E520",
        "total isolation escaped through a detour",
        "trusted(disk) fn store(c: u8) { }\nfn a(c: u8) { store(c) }\nfn b(c: u8) { a(c) }\nfn decode(s: []u8) denies all { b(3) }",
    ),
    ("E521", "permission that does not exist", "fn f() denies coffee { }"),
    ("E300", "mutable alias", "fn g(mut a: []u8, b: []u8) { }\nfn f(mut t: []u8) { g(mut t, t) }"),
    (
        "E300",
        "overlapping mut slices",
        "fn g(mut a: []u8, mut b: []u8) { }\nfn f(mut t: [10]u8) { g(mut t[0..6], mut t[5..10]) }",
    ),
    (
        "E300",
        "elements that may be the same",
        "struct P { x: u8 }\nfn g(mut a: P, mut b: P) { }\nfn f(mut t: [9]P, i: 0..9, j: 0..9) { g(mut t[i], mut t[j]) }",
    ),
    (
        "E302",
        "alias with a global variable",
        "var t: [4]u8 = zero\nfn g(mut a: [4]u8) { t[0] = a[1] }\nfn f() { g(mut t) }",
    ),
    ("E301", "modification of a constant", "fn f() {\n let x = 1\n x = 2 }"),
    ("E301", "hidden modification of a parameter", "fn f(a: [4]u8) { a[0] = 1 }"),
    ("E301", "modification not announced at the call", "fn g(mut x: u8) { x = 1 }\nfn f() {\n var x: u8 = 0\n g(x) }"),
    ("E303", "dangling pointer: returned slice", "fn f() -> []u8 {\n let t: [4]u8 = zero\n return t[0..2] }"),
    ("E303", "reference stored in a structure", "struct S { v: []u8 }"),
    ("E110", "forgotten null", "fn g() -> ?u8 { return none }\nfn f() -> u8 { return g() }"),
    ("E110", "null compared as a value", "fn g() -> ?u8 { return none }\nfn f() -> bool { return g() < 3 }"),
    ("E110", "integer and bool confused", "fn f(x: u8) -> u8 {\n if x { return 1 }\n return 0 }"),
    ("E110", "integer and float mixed", "fn f(x: u8) -> f64 { return x * 1.5 }"),
    ("E010", "uninitialised variable", "fn f() {\n var x: u8\n }"),
    (
        "E110",
        "zero invalid for the type",
        "fn f() { var x: 1..10 = 1\n var y: [3](1..10) = zero }".replace("(1..10)", "D") + "\ntype D = 1..10",
    ),
    ("E400", "infinite recursion", "fn f(n: u32) -> u32 { return f(n) }"),
    (
        "E400",
        "recursion that does not decrease",
        "fn f(n: 0..100) -> u32 decreases n {\n if n == 0 { return 0 }\n return f(n) }",
    ),
    (
        "E400",
        "mutual recursion that does not decrease",
        "fn a(n: 0..=50) decreases n { if n > 0 { b(n) } }\nfn b(n: 0..=50) decreases n { if n > 0 { a(n) } }",
    ),
    ("E400", "mutual recursion", "fn a(n: u8) { b(n) }\nfn b(n: u8) { a(n) }"),
    (
        "E410",
        "case forgotten in a match",
        "enum C { R, V, B }\nfn f(c: C) -> u8 { return match c {\n C.R => 1\n C.V => 2\n } }",
    ),
    (
        "E410",
        "incomplete interval in a match",
        "fn f(c: 0..10) -> u8 { return match c {\n 0..5 => 1\n 6..10 => 2\n } }",
    ),
    ("E401", "path without return", "fn f(x: u8) -> u8 { if x > 3 { return 1 } }"),
    ("E310", "race with an interrupt", "var t: u32 = 0\nexport interrupt fn irq() { t = 1 }\nfn main() { print(t) }"),
    ("E500", "hardware access outside the trusted zone", "fn f() { mem_store8(1234, 1) }"),
    ("E500", "external call outside the trusted zone", 'extern fn system(s: []u8) -> i32\nfn f() { _ = system("ls") }'),
    ("E120", "ignored error", "fn g() -> ?u8 { return none }\nfn f() { g() }"),
    ("E101", "variable shadowing", "fn f() {\n let x = 1\n if true { let x = 2\n print(x) } }"),
    ("E402", "dead code", "fn f() -> u8 {\n return 1\n print(2) }"),
    ("E210", "false property", "fn f(a: u8) { prove a < 255 }"),
    (
        "E201",
        "overflow through a modified struct",
        "struct S { n: u32 }\nfn g(mut s: S) { s.n = 9 }\nfn f(a: [4]u8, mut s: S) -> u8 {\n if s.n < 4 {\n g(mut s)\n return a[s.n] }\n return 0 }",
    ),
    (
        "E201",
        "stale index of an index",
        "fn f(a: [4]u8, mut ix: [9]u8, j: 0..9, k: 0..9) -> u8 {\n if ix[j] < 4 {\n ix[k] = 200\n return a[ix[j]] }\n return 0 }",
    ),
    (
        "E201",
        "global written through its address",
        "var g: nat = 0\ntrusted fn f(a: [4]u8) -> u8 {\n g = 2\n mem_store64(wrap(addr_of(g)), 9)\n return a[g] }",
    ),
    ("E410", "within: while loop", "fn f(mut n: u8) within 1000 { while n > 0 { n -= 1 } }"),
    (
        "E410",
        "within: slice without a maximum length",
        "fn f(s: []u8) -> u8 within 1000 {\n for c in s { if c == 3 { return c } }\n return 0 }",
    ),
    (
        "E410",
        "within: nested loops",
        "fn f() -> u32 within 9999 {\n var s: u32 = 0\n for i in 0..100 { for j in 0..100 { s = wrap(s + i * j) } }\n return s }",
    ),
    (
        "E410",
        "within: loop hidden in a call",
        "fn g(n: 0..=50) -> u32 {\n var s: u32 = 0\n for i in 0..n { s = wrap(s + i) }\n return s }\nfn f() -> u32 within 60 { return wrap(g(3) + g(4)) }",
    ),
    (
        "E410",
        "within: recursion",
        "fn g(n: 0..100) decreases n { if n > 0 { g(n - 1) } }\nfn f() within 100000 { g(3) }",
    ),
    ("E410", "within: printing", 'fn f() within 10 { print("a") }'),
    ("E410", "within: text comparison", "fn f(a: []u8, b: []u8) -> bool within 1000 { return a == b }"),
    ("E420", "from: dependency hidden by a parameter", "fn f(a: u32, b: u32) -> u32 from a { return b }"),
    (
        "E420",
        "from: dependency through a global, then a call",
        "var g: u32 = 0\nfn w(x: u32) { g = x }\nfn f(a: u32, b: u32) -> u32 from a {\n w(b)\n return g }",
    ),
    (
        "E420",
        "from: dependency through the number of turns",
        "fn f(a: u32, b: 0..=9) -> u32 from a {\n var s: u32 = 0\n for i in 0..b { s = wrap(s + a) }\n return s }",
    ),
    (
        "E405",
        "more than 16 parameters with a lying from",
        "fn f(p0:u32,p1:u32,p2:u32,p3:u32,p4:u32,p5:u32,p6:u32,p7:u32,p8:u32,p9:u32,p10:u32,p11:u32,p12:u32,p13:u32,p14:u32,p15:u32,p16:u32) -> u32 from p15 { return p16 }",
    ),
]
SOUND = [
    (
        "within: counted loops",
        "fn g(t: [16]u8) -> u32 within 16 {\n var s: u32 = 0\n for c in t { s = wrap(s + c) }\n return s }\nfn f(t: [16]u8) -> u32 within 180 {\n var s: u32 = 0\n for i in 0..10 { s = wrap(s + g(t)) }\n return s }",
    ),
    (
        "within: sliding window",
        "fn f(a: 0..1000) -> u32 within 8 {\n var s: u32 = 0\n for i in a..a + 8 { s = wrap(s + i) }\n return s }",
    ),
    (
        "within: guarded length",
        "fn f(s: []u8) -> u8 within 64 {\n if s.len > 64 { return 0 }\n for c in s { if c == 3 { return c } }\n return 0 }",
    ),
    (
        "within: step and reverse order",
        "const N = 100\nfn f() -> u32 within N {\n var s: u32 = 0\n for i in 0..100 step 2 { s = wrap(s + i) }\n for i in reversed 0..50 { s = wrap(s + i) }\n return s }",
    ),
    ("bounded copy", "fn f(mut d: []u8, s: []u8) {\n let n = min(d.len, s.len)\n for i in 0..n { d[i] = s[i] } }"),
    (
        "neighbours",
        "fn f(a: []i32, mut b: []i64) {\n if a.len == b.len and a.len >= 2 { for i in 1..a.len - 1 { b[i] = a[i-1] + a[i] + a[i+1] } } }",
    ),
    ("guarded division", "fn f(a: u32, b: u32) -> u32 {\n if b == 0 { return 0 }\n return a / b }"),
    ("else on an access", "fn f(a: []u8, i: i64) -> u8 { return a[i] else 0 }"),
    ("else on a division and an index", "fn f(a: []u32, i: u64, d: u32) -> u32 { return a[i] / d else 7 }"),
    ("guarded subtraction", "fn f(a: u32, b: u32) -> u32 {\n if a >= b { return a - b }\n return b - a }"),
    (
        "merge of sorted arrays",
        "fn f(a: []u32, b: []u32, mut o: []u32) {\n var i = 0\n var j = 0\n for k in 0..o.len {\n if i < a.len and (j >= b.len or a[i] <= b[j]) {\n o[k] = a[i]\n i += 1\n } else if j < b.len {\n o[k] = b[j]\n j += 1 } } }",
    ),
    ("disjoint slices", "fn g(mut a: []u8, mut b: []u8) { }\nfn f(mut t: [10]u8) { g(mut t[0..5], mut t[5..10]) }"),
    (
        "disjoint fields",
        "struct S { a: [4]u8, b: [4]u8 }\nfn g(mut a: [4]u8, b: [4]u8) { a[0] = b[0] }\nfn f(mut s: S) { g(mut s.a, s.b) }",
    ),
    (
        "chained comparisons",
        "fn f(g: [6][9]u8, x: i32, y: i32) -> u8 {\n if 0 <= x < 9 and 0 <= y < 6 { return g[y][x] }\n return 0 }",
    ),
    ("exhaustive match without else", "fn f(c: 0..10) -> u8 { return match c {\n 0..5 => 1\n 5..10 => 2\n } }"),
    (
        "bounded recursion",
        "fn f(n: 0..100) -> u32 decreases n {\n if n == 0 { return 0 }\n return clamp(f(n - 1) + 2) }",
    ),
    (
        "bounded mutual recursion",
        "fn is_even(n: 0..=200) -> bool decreases n {\n if n == 0 { return true }\n return is_odd(n - 1) }\nfn is_odd(n: 0..=200) -> bool decreases n {\n if n == 0 { return false }\n return is_even(n - 1) }\nfn main() { print(is_even(10)) }",
    ),
    (
        "interrupt with atomic",
        "atomic var t: u32 = 0\nexport interrupt fn irq() { t = wrap(t + 1) }\nfn main() { print(t) }",
    ),
    (
        "generic",
        "fn big[T](a: []T, d: T) -> T {\n var m = d\n for x in a { if x > m { m = x } }\n return m }\nfn main() {\n let a: [3]i32 = [1, 5, 2]\n print(big(a, 0)) }",
    ),
    (
        "enum with data",
        "enum F { Circle(r: f64), Rect(w: f64, h: f64), Empty }\nfn area(f: F) -> f64 { return match f {\n F.Circle(r) => 3.14 * r * r\n F.Rect(w, h) => w * h\n F.Empty => 0.0\n } }\nfn main() { print(area(F.Rect(2.0, 3.0))) }",
    ),
    (
        "indexes bounded by the type",
        "fn f(t: [256]u32, b: []u8) -> u64 {\n var s: u64 = 0\n for c in b { s = wrap(s + t[c]) }\n return s }",
    ),
    ("secret revealed on purpose", "fn f(a: secret u8, b: secret u8) -> bool { return reveal(a ^ b) == 0 }"),
    (
        "isolated code that touches nothing",
        "trusted(net) fn send(c: u8) { }\nfn scan(s: []u8) -> u32 denies net {\n var n: u32 = 0\n for c in s { n = wrap(n + c) }\n return n }\nfn f(s: []u8) { send(clamp(scan(s))) }",
    ),
    (
        "quotient always within bounds",
        "fn f(a: []u8, i: nat) -> u8 {\n if a.len == 0 { return 0 }\n return a[i % a.len] }",
    ),
]


def run(src):
    p = f"/tmp/refusal{os.getpid()}.bn"
    if "fn main" not in src:
        src += "\nfn main() { }"
    open(p, "w").write(src)
    r = subprocess.run([borne, "check", p, "--json"], capture_output=True, text=True)
    os.remove(p)
    return r


def main():
    bad = 0
    for code, name, src in TRAPS:
        r = run(src)
        try:
            es = json.loads(r.stdout)
        except Exception:
            es = [{"code": "CRASH", "message": r.stderr[-300:]}]
        ok = any(e["code"] == code for e in es)
        bad += not ok
        print(f"{'ok  ' if ok else 'BAD '} refused  {code}  {name}" + ("" if ok else f"   <<< {es}"))
    for name, src in SOUND:
        r = run(src)
        ok = r.returncode == 0
        bad += not ok
        print(
            f"{'ok  ' if ok else 'BAD '} accepted       {name}"
            + ("" if ok else f"   <<< {r.stdout[-500:]}{r.stderr[-600:]}")
        )
    print(f"\n{len(TRAPS)} traps, {len(SOUND)} sound programs, {bad} failure(s)")
    sys.exit(bad > 0)


if __name__ == "__main__":
    main()
