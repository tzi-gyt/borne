# Borne

**A compiled language where overflows, out-of-bounds accesses and divisions by zero are compile-time errors.**

Borne targets systems code and computation. It has no garbage collector, no exceptions and no hidden checks. The idea fits in one sentence:

> **Everything has a bound, and the compiler knows it.** Integers, indexes, the stack, memory, recursion and, if you ask, time have limits that are proven before the program starts.

```borne
fn search(s: []u32, x: u32) -> ?nat {
    var lo = 0
    var hi = s.len
    while lo < hi {
        let mid = (lo + hi) / 2
        if s[mid] == x { return mid }
        if s[mid] < x { lo = mid + 1 } else { hi = mid }
    }
    return none
}

fn main() {
    let primes: [5]u32 = [2, 3, 5, 7, 11]
    let i = search(primes, 7) else 99
    print("7 is at index {i}")
}
```

Here the compiler works out alone that `mid` stays inside the array, that `lo + hi` does not overflow and that the function always returns a value. No annotation is needed. When it cannot prove something, it refuses and suggests a fix: you add an `if` or an `else`.

| | |
|---|---|
| **Safe** | 70 trap programs all refused, proofs rechecked on random programs ([section 15](#15-safety-guarantees)) |
| **Fast** | best average on 12 computations against C, Rust, Go, Java and JavaScript, without winning everywhere ([section 16](#16-measured-performance)) |
| **Exercised** | [BorneOS](https://github.com/tzi-gyt/borneos.git), a graphical system with a browser and a development environment, is written in Borne |
| **Punctual** | `within 500`: the compiler proves that a function ends in at most 500 steps ([section 11](#11-bounded-recursion-time-and-dependencies)) |
| **Discreet** | `from a, b`: the compiler proves what a result depends on, and refuses a hidden dependency ([section 11](#11-bounded-recursion-time-and-dependencies)) |
| **Young** | version 0.1.0, experimental: no heap, no threads, no packages ([section 23](#23-known-limits)) |

## Contents

1. [Installation](#1-installation)
2. [The language in ten minutes](#2-the-language-in-ten-minutes)
3. [Types](#3-types)
4. [Exact arithmetic](#4-exact-arithmetic)
5. [Variables and scope](#5-variables-and-scope)
6. [Control flow](#6-control-flow)
7. [What can fail: `else`, `?T`, `fit`](#7-what-can-fail-else-t-fit)
8. [Structures, enumerations, `match`](#8-structures-enumerations-match)
9. [Arrays, slices, texts](#9-arrays-slices-texts)
10. [Functions, `mut` and aliases](#10-functions-mut-and-aliases)
11. [Bounded recursion, time and dependencies](#11-bounded-recursion-time-and-dependencies)
12. [Files, constants, durable variables](#12-files-constants-durable-variables)
13. [Hardware, secrets, permissions](#13-hardware-secrets-permissions)
14. [How the compiler proves](#14-how-the-compiler-proves)
15. [Safety guarantees](#15-safety-guarantees)
16. [Measured performance](#16-measured-performance)
17. [Built-in functions and library](#17-built-in-functions-and-library)
18. [Tools](#18-tools)
19. [Cheat sheet for an AI](#19-cheat-sheet-for-an-ai)
20. [Error codes](#20-error-codes)
21. [Grammar](#21-grammar)
22. [The compiler written in Borne](#22-the-compiler-written-in-borne)
23. [Known limits](#23-known-limits)
24. [Where the ideas come from](#24-where-the-ideas-come-from)
25. [License](#25-license)

**In this repository**

| Folder | Content |
|---|---|
| `borne`, `compiler/` | the reference compiler, in Python, which produces LLVM IR |
| `std/` | the library: texts, cryptography, TLS 1.3, certificates, decompression |
| `self/`, `programs/` | the compiler written in Borne and its demonstration programs |
| `examples/` | first examples |
| `tests/`, `bench/` | tests and comparisons |
| `lima/` | Linux environments for macOS |

---

## 1. Installation

Borne needs Python 3.10 or later and clang. If clang is not installed, it uses the one inside the `ziglang` Python package.

```sh
git clone https://github.com/tzi-gyt/borne.git
cd borne
pip install ziglang                 # only without a system clang
./borne run examples/hello.bn
```

To get a `borne` command, install the repository: `pip install .` (the package is not published on PyPI).

| System | State |
|---|---|
| Linux x86-64 | developed and tested here |
| Linux ARM64 and RISC-V | cross-compiled programs run under an emulator, same results |
| Windows and macOS | programs compile (`--target`), but have never been run |

With `ziglang`, Borne compiles for another system: `borne build f.bn --target aarch64-linux-musl`. `lima/` holds a Lima configuration and a Dockerfile for a Linux environment on macOS; they have not been tried on a real Mac.

## 2. The language in ten minutes

```borne
struct Point { x: i32, y: i32 }

enum Shape {
    Circle(center: Point, radius: 1..=1000)
    Box(corner: Point, w: 1..=1000, h: 1..=1000)
    Empty
}

fn area(s: Shape) -> u32 {
    return match s {
        Shape.Circle(_, r) => r * r * 355 / 113
        Shape.Box(_, w, h) => w * h
        Shape.Empty => 0
    }
}

fn biggest[T](items: []T, start: T) -> T {
    var best = start
    for x in items { if x > best { best = x } }
    return best
}

fn swap_ends(mut t: []u8) {
    if t.len >= 2 { swap(t[0], t[t.len - 1]) }
}

fn main() {
    print("area: {area(Shape.Circle(Point(x: 0, y: 0), 10))}")

    let v: [4]i32 = [3, -8, 12, 5]
    print("biggest: {biggest(v, v[0])}")

    var name: [3]u8 = ['A', 'B', 'C']
    swap_ends(mut name)                 // the call announces the modification
    print(name)                         // CBA

    let a: u8 = 250
    let s: u8 = clamp(a + 10)           // 255: saturation
    let w: u8 = wrap(a + 10)            // 4: modulo 256
    let f = fit(a + 10, u8) else 0      // 0: the case is handled
    print("{s} {w} {f} {a + 10}")       // a + 10 really is 260
}
```

To remember:

- No semicolon: one statement per line. A line continues after an operator, a comma, or inside `( )` and `[ ]`.
- `let` is immutable, `var` can be modified.
- Constructors are written like calls: `Point(x: 1, y: 2)`. Argument names are optional, but checked when present.
- `{expression}` inside a text shows its value. `{{` gives a brace.

## 3. Types

| Type | Values |
|---|---|
| `0..100`, `-5..=5` | integers of that interval (`..` excludes the end, `..=` includes it) |
| `u8 u16 u32 u64`, `i8 i16 i32 i64` | shorthands for the usual intervals |
| `u128`, `i128` | 128 bits; no division beyond 64 bits |
| `secret T` | confidential integer ([section 13](#secrets)) |
| `nat` | 0 to 2⁶³ − 1; default type of a non-negative integer `var` |
| `bool` | `true`, `false` |
| `f32`, `f64` | IEEE 754 floats |
| `str` | constant text, UTF-8, can be kept anywhere |
| `[N]T` | array of N elements, by value |
| `[]T` | slice: a view on elements, **as a parameter only** |
| `?T` | a value or `none` |
| `struct`, `enum` | composite types |
| `never` | return type of a function that does not come back |

An integer type **is** an interval. Storage takes the smallest sufficient size: `0..100` takes one byte, `0..70000` four.

```borne
type Percent = 0..=100

struct Sample { level: Percent, minute: 0..60 }

fn describe(s: Sample) -> str {
    return match s.level {
        0..=20 => "low"
        21..=80 => "normal"
        81..=100 => "high"
    }
}

fn main() { print(describe(Sample(level: 85, minute: 3))) }
```

The `match` above needs no `else`: the type guarantees that 0 to 100 covers everything.

There is **no implicit conversion** between integers, floats and booleans. Between two intervals, conversion is automatic when every possible value fits; otherwise it is refused.

## 4. Exact arithmetic

**An integer expression always gives the mathematical result.** `a + b` with two `u8` goes up to 510; the compiler picks a sufficient width, up to 128 bits for intermediate values. Overflow only becomes a question when the result is **stored**.

```borne refused=E200
fn add(a: u32, b: u32) -> u32 {
    return a + b                        // E200: can reach 8589934590
}
fn main() { print(add(1, 2)) }
```

Four possible answers:

| Writing | Meaning |
|---|---|
| `clamp(e)` | saturates at the bounds of the destination type |
| `wrap(e)` | modulo 2ⁿ, for hashes and circular counters |
| `fit(e) else v` | the value if it fits, otherwise `v` |
| a wider type, or an `if` | removes the problem |

The destination comes from the context. It can be spelled out: `clamp(e, u8)`, `wrap(e, u32)`, `fit(e, 0..100) else 0`. Inside `wrap`, the operations `+ - * << & | ^ ~` are modular from end to end, without a wider computation.

Operator rules:

- `/` rounds down and `%` has the sign of the divisor: `-7 / 2 == -4`, `-7 % 3 == 2`. So `i % n` is always a valid index into an array of length `n`.
- `>>` is a division by a power of two, rounded down; `<<` is an exact multiplication.
- Comparisons chain: `0 <= x < width`.
- Precedence, strongest first: unary `- ~`; `* / %`; `+ -`; `<< >>`; `&`; `^`; `|`; comparisons; `not`; `and`; `or`; `else`. Unlike C, `x & 1 == 0` means `(x & 1) == 0`.

Floats: `a * b + c` may be computed with a single rounding (FMA). The result can therefore differ in the last digit from a language that forbids it.

## 5. Variables and scope

```borne
var counter: u32 = 0                    // global: the type is mandatory

fn bump() { counter = clamp(counter + 1) }

fn main() {
    let fixed = 12                      // immutable, inferred type
    var total = 0                       // nat
    var delta: i64 = 0                  // annotate to allow negative values
    var grid: [8][8]u8 = zero           // all zeros
    total += fixed
    delta -= 3
    grid[2][5] = 7
    bump()
    _ = grid[2][5]                      // ignore a result on purpose
    print("{total} {delta} {counter}")
}
```

- Every variable is initialised. `zero` is only accepted if zero is a value of the type.
- Shadowing is forbidden: within a file, a name means one thing at a time.
- An unused result is an error; `_ = f()` ignores it explicitly.
- Compound assignments: `+= -= *= /= %= &= |= ^= <<= >>=`.

## 6. Control flow

```borne
fn main() {
    var n = 27
    var steps: u32 = 0
    while n != 1 and steps < 1000 {
        n = if n % 2 == 0 { n / 2 } else { clamp(3 * n + 1) }
        steps += 1
    }
    print("Collatz: {steps} steps")

    for i in 0..3 { write("{i} ") }
    for i in reversed 0..=3 { write("{i} ") }
    for i in 0..10 step 4 { write("{i} ") }

    let words: [3]str = ["one", "two", "three"]
    for w in words { write("{w} ") }
    for i, w in words { write("{i}:{w} ") }
    print("")
}
```

- `if` and `match` are also expressions; the value of a block is its last expression.
- The bounds of a `for` are evaluated once; the index is immutable.
- `break` and `continue` apply to the closest loop.
- `and` and `or` evaluate their second operand only if needed. When it is pure and proven independently of the first, the compiler may compute both without a branch; the result is the same.
- Code that is never reached is an error.

## 7. What can fail: `else`, `?T`, `fit`

There are no exceptions. An operation the compiler cannot prove must say what to do on failure, with `else`:

```borne
fn pixel(image: []u8, width: u32, x: u32, y: u32) -> u8 {
    return image[y * width + x] else 0
}

fn ratio(a: u32, b: u32) -> u32 { return a / b else 0 }

fn first_digit(s: []u8) -> ?nat {
    for i in 0..s.len { if '0' <= s[i] <= '9' { return i } }
    return none
}

fn main() {
    let image: [6]u8 = [10, 20, 30, 40, 50, 60]
    print("{pixel(image, 3, 1, 1)} {pixel(image, 3, 9, 9)} {ratio(1, 0)}")   // 50 0 0
    print(first_digit("abc4") else 0)                                        // 3
}
```

`else` covers the whole expression on its left: index, slice, division, `fit`, and the unwrapping of a `?T`. Its right side is a value, a block, or an exit (`return`, `break`, `continue`).

```borne
fn main() {
    let text = "port=8080"
    let eq = find_byte(text, '=') else return        // early exit
    if let port = parse_int(text[eq + 1..text.len]) {
        print("port {port}")
    } else {
        print("invalid port")
    }
}
```

This is the **only** place where a run-time check appears, and it is visible in the source. A useless `else` is reported by a warning.

## 8. Structures, enumerations, `match`

```borne
struct Vec { x: f32, y: f32 }
struct Ship { pos: Vec, fuel: 0..=100, alive: bool }

enum Key { Up, Down, Quit }
enum Event { Press(key: Key), Tick(ms: u32), Resize(w: u16, h: u16) }

fn handle(mut s: Ship, e: Event) {
    match e {
        Event.Press(k) => {
            match k {
                Key.Up, Key.Down => s.fuel = clamp(s.fuel - 1)
                Key.Quit => s.alive = false
            }
        }
        Event.Tick(ms) => s.pos.x = s.pos.x + f32(ms) * 0.01
        Event.Resize(_, _) => { }
    }
}

fn main() {
    var s = Ship(pos: Vec(x: 0.0, y: 0.0), fuel: 10, alive: true)
    handle(mut s, Event.Press(Key.Up))
    handle(mut s, Event.Tick(500))
    print("{s.fuel} {s.pos.x}")
}
```

- Structures and arrays are **values**: `b = a` copies.
- `match` accepts enumerations, integers, intervals, booleans and texts (`"yes", "y" => …`). It must cover every case; `else =>` takes the rest.
- `e.index` gives the number of a variant. An enumeration without data compares with `==` and prints as its name.

## 9. Arrays, slices, texts

```borne
fn sum(values: []i32) -> i64 {
    var t: i64 = 0
    for v in values { t = clamp(t + v) }
    return t
}

fn main() {
    var a: [6]i32 = [1, 2, 3, 4, 5, 6]
    let ones: [100]u8 = [1 repeat 100]
    print("{sum(a)} {sum(a[2..5])} {sum(a[..2])} {ones.len}")
    fill(mut a[0..3], 9)
    print(sum(a))
}
```

- A slice `[]T` exists only as a parameter. It can be neither stored nor returned; **a dangling pointer is therefore impossible**, without any lifetime to write.
- `a[i..j]` requires the proof of `i <= j <= a.len`, or an `else`.
- A `str` is always a constant text of the program: it can be stored and returned freely. It is indexed by bytes.
- `'a'` is the integer 97. Escapes: `\n \t \r \0 \\ \" \' \e \b \xHH`.
- `Text` (library) is a modifiable text of 240 bytes; `format(mut t, "x = {x}")` appends to it.

## 10. Functions, `mut` and aliases

A parameter is read-only. To be modifiable, it must be marked `mut` **in the declaration and at the call**. Structures and arrays are passed by reference, without a copy.

A single rule replaces a borrow checker: **during a call, data passed as `mut` can be reached through no other path.**

```borne refused=E300
fn append(mut dst: []u8, src: []u8) { }

fn main() {
    var t: [8]u8 = zero
    append(mut t, t)                    // E300: same memory, one of them mut
}
```

Solutions: pass `copy(t)`, different fields, or disjoint constant slices (`mut t[0..4], t[4..8]`). `swap(a[i], a[j])` exchanges two elements, even if `i == j`. A function that uses a global cannot also receive it as `mut` (E302).

Generic functions: `fn f[T](…)`. `T` is inferred from the arguments, and a specialised version is checked then compiled for each type.

## 11. Bounded recursion, time and dependencies

A recursive function must name an integer parameter that decreases at each call. The depth is then limited by the type of the parameter, and the stack can be computed.

```borne
fn fib(n: 0..=40) -> u32 decreases n {
    if n < 2 { return n }
    return clamp(fib(n - 1) + fib(n - 2))
}

fn main() { print(fib(20)) }
```

Functions may call each other in a circle if each carries a measure and every call of the circle makes it decrease. This is what makes it possible to write a parser, and so a compiler.

```borne
fn even(n: 0..=100) -> bool decreases n {
    if n == 0 { return true }
    return odd(n - 1)
}
fn odd(n: 0..=100) -> bool decreases n {
    if n == 0 { return false }
    return even(n - 1)
}

fn main() { print(even(10)) }
```

Without a measure, or if a call of the circle does not make it decrease, the program is refused (`E400`). `borne audit` shows the maximum stack, circles included.

### Proven time: `within`

`within N` promises that a call never takes more than N steps. The compiler proves it or refuses (`E410`), and gives the true maximum.

```borne
fn sum(t: [16]u8) -> u32 within 16 {
    var s: u32 = 0
    for x in t { s = wrap(s + x) }
    return s
}
fn window(a: 0..1000) -> u32 within 8 {      // a + 8 - a: eight turns, whatever a is
    var s: u32 = 0
    for i in a..a + 8 { s = wrap(s + i) }
    return s
}
fn first_space(s: []u8) -> nat within 64 {
    if s.len > 64 { return 64 }              // without this line there is no limit: refused
    for i, c in s { if c == ' ' { return i } }
    return 64
}

fn main() {
    let t: [16]u8 = [2 repeat 16]
    print("{sum(t)} {window(5)} {first_space("one two")}")
}
```

**A step** is a function call, a loop turn or a byte compared between two texts. The count is for the worst case: it adds up all branches and multiplies nested loops. It does not measure seconds, and counts neither ordinary instructions nor the copy of a fixed-size object, whose cost the program already sets.

A `within` function may contain, even through its calls, no `while`, no recursion, no printing and no traversal of a slice without a maximum length. Typical uses: interrupt handler, driver, computation with a deadline, system extension. `borne audit` lists the proven durations.

### Proven dependencies: `from`

`from a, b` promises that the result of a function depends **only** on `a`, on `b` and on nothing else: no other parameter, no global variable, nothing from the outside world (keyboard, clock, randomness). The compiler proves it or refuses (`E420`).

```borne
fn clear(a: u32, b: u32) -> u32 from a, b {   // depends only on a and b
    return wrap(a * 31 + b, u32)
}

fn main() { print(clear(2, 3)) }
```

```borne refused=E420
fn murky(a: u32, b: u32) -> u32 from a {      // depends on b too
    return wrap(a + b, u32)
}
```

The dependency is tracked through **values** (`x = a + b`) and through **branches** (`if a { ... }`: what is done under a test depends on the test), across calls, down to the number of turns of a loop or the very fact that a function is called. A `mut` parameter is a result too: `from` covers it. The analysis over-approximates: it may count a dependency too many, it must never miss one. It does not track execution time or termination. `from` handles at most 16 parameters (`E405` beyond). BorneOS uses it to prove that an extension cannot leak what you type, and that the browser sends a site only the requested address.

## 12. Files, constants, durable variables

- `import "other.bn"` adds the definitions of that file. The path is looked up next to the current file, then in `std/`, `self/` and the root of Borne.
- `const N = 4 * 1024` is computed at compile time. A constant array declares its type.
- `const LOGO = embed("logo.bin")` includes a file as a `[N]u8`.
- `type Pixel = u32` creates an alias.
- The order of declarations is free.

`keep var total: u64 = 0` declares a **durable** global variable: its value is saved when `main` returns, in `program.keep` in the current directory, and reloaded at the next launch. The allowed types are integers, `bool`, enumerations without data, and arrays or structures of these (`E430` otherwise).

- A reloaded value is never trusted: outside its type, or from a type that has changed since, it is ignored. A damaged file breaks no proof.
- The file is written aside, forced to the disk, then renamed: a crash leaves the old content or the new one.
- If saving fails, the program says so on standard error. `exit(code)` leaves without saving.

## 13. Hardware, secrets, permissions

A `trusted` function may touch raw memory, ports and assembly. It is the only area where a programming mistake can break the guarantees; `borne audit` lists it with its size. An ordinary function may call a `trusted` function, which must therefore be safe for all its arguments.

| Reserved function | Effect |
|---|---|
| `port_in8/16/32(p)`, `port_out8/16/32(p, v)` | x86 ports |
| `mem_load8…64(adr)`, `mem_store8…64(adr, v)` | volatile memory accesses |
| `raw_slice(adr, n)` | slice over an address, as an argument only |
| `addr_of(x)` | address of a variable |
| `asm("…$0…", e)`, `asm_get("…")` | assembly, Intel syntax; `$0` is the output of `asm_get` |

`extern fn` declares a C function, callable from `trusted` only. `export fn` makes a name visible to the linker. `interrupt fn` marks an interrupt entry point.

**Races.** If a global variable is shared between an interrupt and the rest of the program, it must be `atomic`, otherwise compilation fails (E310). Each atomic read or write is indivisible and sequentially consistent; `fetch_add(v, n)` adds and returns the old value.

<a id="secrets"></a>
### Secrets

`secret T` marks a confidential integer: key, password, nonce. Any computation on a secret gives a secret. The compiler refuses whatever could betray it:

- choosing a branch (`if`, `while`, `match`), an index, a slice bound or a divisor from a secret (E510), because execution time or the cache would reveal it;
- storing it in an ordinary variable, printing it or sending it (E511).

`reveal(x)` makes public a result that is allowed to be; `borne audit` counts every use. `wipe(mut x)` erases a variable for good: the optimiser cannot remove the erasure.

```borne
type Mac = [16]secret u8

fn same(a: Mac, b: Mac) -> bool {
    var d: secret u8 = 0
    for i in 0..16 { d = d | (a[i] ^ b[i]) }    // always 16 turns
    return reveal(d) == 0
}

fn main() {
    var key: Mac = zero
    let other: Mac = zero
    key[3] = 7
    print(same(key, other))
    wipe(mut key)
    print(same(key, other))
}
```

**Limit**: the guarantee is about Borne code, not about the choices of the code generator. `tests/constant_time.sh` therefore also checks the binary with Valgrind for X25519, ChaCha20-Poly1305 and HKDF.

### Permissions

A `trusted` function may announce what it touches: `trusted(net)`, `trusted(disk)`, `trusted(screen)`, `trusted(power)`, `trusted(rng)`. An ordinary function may promise never to get there, even through a long chain of calls: `denies net`, `denies net, disk` or `denies all` (no `trusted` code). The promise is checked on the whole call graph; otherwise E520 gives the offending path.

```borne
trusted(net) fn send(c: u8) { }
fn report(s: []u8) { for c in s { send(c) } }

fn count(s: []u8) -> nat denies net {
    var n = 0
    for c in s { if c == ' ' { n = clamp(n + 1) } }
    return n
}

fn main() {
    report("ok")
    print(count("one two three"))
}
```

Calling `report` from `count` would be refused, with the path `count -> report -> send`. This is how the page engine of the BorneOS browser is confined, without a separate process or any run-time cost.

## 14. How the compiler proves

The compiler walks through each function while tracking three kinds of facts:

1. **Intervals**: `x` is between 0 and 41.
2. **Differences**: `i <= s.len - 1`, `lo <= hi`.
3. **Loop invariants**: it assumes every fact known on entry, analyses the body, removes those that no longer hold, and starts again until nothing changes.

A pure expression keeps its name from one place to another: `if i + j < n` is enough to prove `t[i + j]`.

Facts come from types, `if`, `while`, `match`, `for`, assignments, and from `min`, `max`, `%`, `/`, `>>`, `&`. They disappear as soon as the data changes, including through a call.

**What it cannot do**: relate a counter to the number of turns (`n += 1` in a loop), reason about a product of two variables, or see through a function (only the types of the signature count).

| Situation | Writing that passes |
|---|---|
| copy between two slices | `for i in 0..min(a.len, b.len)` |
| counter in a loop | `n = clamp(n + 1)`, or `if n < max { n += 1 }` |
| circular index | `i % t.len` after `if t.len > 0` |
| computed index | `t[y * w + x] else 0`, or a real array `[H][W]T` |
| relation between two lengths | `if a.len == b.len { … }` at the top of the function |
| function result | give a precise type: `-> 0..64` |

`prove condition` checks a fact at compile time, without producing code. It is the best way to explore what the compiler knows.

```borne
fn middle(t: []u8) -> u8 {
    if t.len == 0 { return 0 }
    let m = t.len / 2
    prove m < t.len
    return t[m]
}
fn main() { print(middle("abc")) }
```

## 15. Safety guarantees

Outside `trusted` functions, and assuming the compiler is correct, an accepted program cannot:

| Mistake | Why |
|---|---|
| read or write outside an array | proven index, or `else` |
| overflow an integer, or truncate it silently | exact arithmetic, proven storage |
| divide by zero | divisor proven non-zero, or `else` |
| use a null pointer | there is no null; `?T` must be unwrapped |
| use freed memory | no heap, slices cannot be stored |
| read an uninitialised variable | initialisation is mandatory |
| modify through a hidden alias | `mut` is exclusive and visible at the call |
| overflow the stack without warning | bounded depth, objects over 256 KiB refused, stack computed by `audit` |
| betray a secret through a branch, an index or a display | type `secret` |
| reach the network or the disk from isolated code | `denies` |
| exceed the promised duration | `within` |
| secretly depend on an undeclared input | `from` |
| forget a case or an error | exhaustive `match`, ignored results refused |
| create a race with an interrupt | `atomic` is mandatory |

**Not guaranteed**: functional correctness, termination of `while` loops outside `within` functions, absence of logic flaws, the content of `trusted` areas, and the compiler itself, which is not formally proven. It is tested instead:

| Test | What it checks |
|---|---|
| `tests/refusals.py` | 70 trap programs, all refused with the right code, and 24 sound ones, all accepted |
| `tests/fuzz.py` | random expressions compared with the exact arithmetic of Python |
| `tests/fuzz_flow.py` | random programs with loops, aliases and calls, run with `--verify`, which rechecks every proof |
| `tests/durations.py` | the real steps of random programs never exceed the proven maximum, and both compilers find the same one |
| `tests/dependencies.py` | changing a value that `from` does not name never changes the result |
| `tests/crypto.py` | known attacks from the Wycheproof project, and comparisons with OpenSSL |
| `tests/inflate.py` | valid archives, then damaged ones, which must fail cleanly |
| `tests/doc.py` | every example of this document |

These tests have found real errors in the compiler during its development. Each fix came with its trap in `tests/refusals.py`. More errors are likely: see [SECURITY.md](SECURITY.md).

## 16. Measured performance

Measured during development, before this release; the generated code of these programs has not changed since. Machine: virtualised Xeon, 2 cores, shared with others, so times often vary by 10 to 30 %. Each number is the best of at least 25 runs for the first table, of at least 3 for the other. Times within 3 % of the best are in bold.

### Against other languages

Twelve algorithms written the same way in each language (`bench/`). Versions: clang 18.1, gcc 13.3, Rust 1.97, Go 1.27, Java 21, Node 22. Options: `-O3 -march=native` or equivalent, full LTO for Rust.

| Milliseconds | Borne | C (clang) | C (gcc) | Rust | Go | Java | JavaScript |
|---|---:|---:|---:|---:|---:|---:|---:|
| nbody (gravitation, f64) | **27.9** | 42.1 | 39.3 | 52.4 | 65.0 | 47.4 | 60.0 |
| mandelbrot (f64) | **40.7** | 44.6 | 47.8 | 47.0 | 42.6 | 45.6 | 45.2 |
| matrices 400 × 400 | 7.5 | 12.4 | 7.9 | 8.1 | 22.9 | **6.9** | 73.6 |
| sieve, 5 million | **19.8** | 23.1 | 21.5 | 21.0 | **20.2** | 20.4 | 27.9 |
| heap sort, 1 million | **68.2** | 81.4 | 115.3 | 124.0 | 120.1 | 123.9 | 147.0 |
| game of life, 200 turns | **9.9** | 138.6 | 25.0 | 12.3 | 144.2 | 157.2 | 262.1 |
| pixel blending | **6.3** | 6.9 | 33.5 | 6.7 | 29.5 | 39.5 | 59.7 |
| particles, 9 arrays | 25.1 | 25.0 | **12.8** | 25.4 | 73.9 | 27.7 | 118.7 |
| spectral norm, 500 | 9.8 | 10.2 | 10.9 | **8.7** | 10.2 | 21.0 | 11.5 |
| permutations (fannkuch 9) | 14.3 | 14.9 | 14.3 | **12.1** | 15.0 | 23.1 | 20.1 |
| distance between two texts | **13.7** | 35.6 | 16.0 | 20.6 | **13.8** | **14.1** | 46.4 |
| hash table, 2 million | 19.1 | 20.0 | 19.8 | **18.4** | **18.7** | 25.3 | 41.1 |
| *Relative time (geometric mean)* | 1.00 | 1.54 | 1.33 | 1.17 | 1.94 | 1.86 | 3.17 |

**How to read these numbers.** Borne comes first or within 4 % of the best eight times out of twelve, and has the best average of this series. This is **not** proof that it is faster than every language:

- It is clearly beaten four times: by gcc on "particles" (twice as fast, thanks to a loop interchange LLVM does not apply), by Rust on "permutations" and "spectral norm", by Java on "matrices".
- Borne, clang and Rust share the same code generator, LLVM. A hand-tuned C or Rust program can match or beat each of these times. The average gap between Borne and Rust, 17 %, depends on the choice of programs.
- The lead on nbody over Rust, Go, Java and JavaScript largely comes from FMA instructions, which these languages do not use unless asked.
- Six languages are not "every language", and these are small computations written by Borne's author.

Where the real gains come from: no hidden index check; the absence of aliases is guaranteed and handed to LLVM; arithmetic is proven free of overflow; proven conditions are evaluated without branches ("life", "sort"); data is aligned on 64 bytes.

### From source code to result

Total time to analyse, translate and run (`bench/studio.py`). "Studio" is the [compiler written in Borne](#22-the-compiler-written-in-borne), which powers the development environment of BorneOS; here it is measured under Linux.

| Milliseconds, from source to result | sieve | matrices | heap sort | fib(32) |
|---|---:|---:|---:|---:|
| **Studio**, machine code | 31 | 38 | 73 | 46 |
| Studio, interpreter | 897 | 3376 | 2066 | 287 |
| C, `tcc -run` | 32 | 94 | 78 | 21 |
| C, `gcc -O2` | 62 | 68 | 102 | 76 |
| LuaJIT | 33 | 53 | 115 | 22 |
| Node.js | 54 | 80 | 99 | 49 |
| `borne build` (LLVM) | 254 | 304 | 263 | 237 |
| Python 3 | 652 | 1675 | 1816 | 243 |

The studio comes ahead of `gcc -O2`, Node.js and Python on these four programs because it checks and translates in under a millisecond. Its machine code remains up to four times slower than LLVM's: on a computation of several seconds, `borne build` and `gcc` win. On very short function calls (fib), tcc and LuaJIT are twice as fast.

**Conciseness.** Borne is not shorter than the others: on the first eight algorithms, 2,200 to 2,300 tokens against 1,997 (Go) to 2,246 (Java). Its simplicity lies rather in a single way of doing each thing, in the absence of proof annotations and in errors that state the fix. No comparative study with humans or AIs has been done.

## 17. Built-in functions and library

| Built-in function | Role |
|---|---|
| `print(…)`, `write(…)` | display, with or without a newline |
| `format(mut t, …)` | appends to a `Text` |
| `wrap clamp fit` | storing an integer (section 4) |
| `min max abs` | integers and floats |
| `sqrt`, `int(x)`, `f32(x)`, `f64(x)` | floats; `int` truncates and saturates to `i64`, NaN gives 0 |
| `swap(a, b)`, `copy(x)` | exchange, explicit copy |
| `reveal(x)`, `wipe(mut x)` | secrets (section 13) |
| `rotl(x, n)`, `popcount`, `clz`, `ctz` | bits (`u32`/`u64`) |
| `float_bits(x)`, `float_from_bits(n)` | representation of an `f64` |
| `fetch_add(v, n)` | `atomic` variable |

| Library file | Content |
|---|---|
| `std/core.bn`, always available | `Text`, `text_push`, `text_str`, `text_nat`, `text_int`, `text_f64`, `text_bool`, `text_hex`, `parse_int`, `bytes_equal`, `starts_with`, `find_byte`, `copy_into`, `fill`, `sin`, `cos` |
| `std/host.bn`, ordinary programs | `read_input(mut buf)`, `clock_ns()`, `exit(code)`, `flush()`, `black_box(x)` |
| `std/crypto.bn` | SHA-2, HMAC, HKDF, ChaCha20-Poly1305, X25519, RSA and ECDSA verification |
| `std/x509.bn` | certificates |
| `std/tls.bn` | TLS 1.3 client as a pure state machine (`tls_start`, `tls_input`, `tls_send`) |
| `std/inflate.bn` | gzip and zlib decompression |

Only `std/host.bn` and `std/keep_host.bn` contain `trusted` code. A kernel (`--freestanding`) provides `print_str`, `print_nat`, `print_int`, `print_f64`, `print_bool` and `print_end` itself; `print` builds on them.

## 18. Tools

```text
borne check  f.bn     check every proof
borne build  f.bn     compile (-o output)
borne run    f.bn     compile and run
borne audit  f.bn     proofs, trusted zone, permissions, revealed secrets, maximum stack
borne fix    f.bn     remove the `else` clauses that have become useless

--json                errors as JSON
--verify              recheck every proof at run time
--freestanding        kernel or firmware, produces a .o
--target X            another system, through zig
--cpu X               target processor
--emit-ir             LLVM IR
```

Exit status: 0 accepted, 1 refused, 2 wrong command line, 3 no usable clang. `run` returns the status of the program. `$BORNE_CC` chooses the clang command.

An error gives a stable code, the place, the values involved and a fix:

```text
error[E201] index not proven: i is 0 to 4294967295, but the length is t.len
  --> example.bn:1:41
   1 | fn get(t: []u8, i: u32) -> u8 { return t[i] }
     |                                         ^
   help: `t[i] else value`, or `if i < t.len { ... }`
```

## 19. Cheat sheet for an AI

To paste into the context of a model that must write Borne:

```text
Borne: one statement per line, no ; and no parentheses around conditions.
let (immutable), var (modifiable). No shadowing. Everything is initialised (zero is possible).
Integer types = intervals: u8, i32, nat, 0..100. Arrays [N]T. Slices []T as parameters only.
No methods, exceptions, null, heap, overloading or closures.
Build: Point(x: 1, y: 2). Variant: Shape.Circle(3). Array: [1, 2], [0 repeat 64].
Modify an argument: fn f(mut a: T) and call f(mut x).
An integer expression is exact. To store it: clamp(e), wrap(e), fit(e) else v.
Can fail (index, division, ?T): add `else value` or `else return`, or prove with if.
Loop counter: prefer for; otherwise n = clamp(n + 1).
Traversal: for x in t, for i, x in t, for i in 0..t.len, for i in reversed 0..n.
/ rounds down, % is non-negative if the divisor is positive.
match must be exhaustive: Pattern => statement, else => ... Several patterns: A, B =>.
Recursion: fn f(n: 0..=N) -> T decreases n, calls with n - 1.
Proven time: fn f(...) -> T within 500 { ... }; only for loops over bounded intervals.
Dependencies: fn f(a, b) -> T from a, b { ... }; the result depends only on a and b (16 parameters at most).
Durable: keep var n: u64 = 0; survives a restart; integers, bool, plain enums, arrays and structures of these.
Secret: secret u8; never in if, index or print; reveal(x) to publish, wipe(mut x) to erase.
Isolate: fn f(s: []u8) denies all { ... }.
Large objects (over 256 KiB): in a global variable, read field by field.
Text: print("x = {x}"). Ignored result: _ = f().
Work loop: borne check f.bn --json, apply `help`, start again.
```

## 20. Error codes

| Code | Meaning |
|---|---|
| E001, E010 | lexical, syntax |
| E100, E101 | unknown name; name already taken or reserved |
| E110 | incompatible types |
| E120 | ignored result |
| E200 | possible overflow |
| E201 | index not proven |
| E202 | possible division by zero |
| E203 | slice not proven |
| E204 | invalid shift |
| E210 | `prove` not demonstrated |
| W211 | useless `else` or `if let` (warning) |
| E300 | alias, one of them `mut` |
| E301 | modification forbidden or not announced |
| E302 | alias with a global variable |
| E303 | slice stored or returned |
| E310 | race with an interrupt, wrong use of `atomic` |
| E400 | unbounded recursion |
| E401 | missing `return` |
| E402 | code never reached |
| E405 | more than 16 parameters (limit of the dependency proof) |
| E410 | duration promised by `within` exceeded or without limit; incomplete `match` |
| E411 | object too large for the stack |
| E420 | the result depends on an input `from` does not declare |
| E430 | type that `keep` cannot store, or durable memory too large |
| E500 | operation reserved to `trusted` |
| E510 | branch, index, shift or division that depends on a secret |
| E511 | secret stored, displayed or sent in the clear |
| E520 | isolated code (`denies`) that reaches a forbidden resource |
| E521 | unknown permission |

## 21. Grammar

```text
file       = { decl }
decl       = "import" TEXT | "const" NAME [":" type] "=" expr | "type" NAME "=" type
           | "struct" NAME "{" { NAME ":" type [","] } "}"
           | "enum" NAME "{" { NAME [ "(" fields ")" ] [","] } "}"
           | ["atomic" | "keep"] "var" NAME ":" type "=" expr
           | { "trusted" [ "(" NAME { "," NAME } ")" ] | "interrupt" | "export" | "extern" } function
function   = "fn" NAME [ "[" NAME { "," NAME } "]" ] "(" [ param { "," param } ] ")"
             [ "->" type ] [ "decreases" NAME ] [ "within" expr ]
             [ "from" NAME { "," NAME } ] [ "denies" NAME { "," NAME } ] block
param      = ["mut"] NAME ":" type
type       = "secret" type | NAME | const ( ".." | "..=" ) const | "[" const "]" type | "[" "]" type | "?" type
block      = "{" { stmt } "}"
stmt       = ( "let" | "var" ) NAME [":" type] "=" expr
           | expr [ ( "=" | "+=" | "-=" | … ) expr ]
           | if | match | "while" expr block | "return" [expr] | "break" | "continue"
           | "for" NAME ["," NAME] "in" ["reversed"] expr [ ( ".." | "..=" ) expr ["step" const] ] block
           | "prove" expr | block
if         = "if" [ "let" NAME "=" ] expr block [ "else" ( if | block ) ]
match      = "match" expr "{" { ( pattern { "," pattern } | "else" ) "=>" ( stmt | block ) } "}"
pattern    = const [ ( ".." | "..=" ) const ] | TEXT | NAME "." NAME [ "(" [ NAME { "," NAME } ] ")" ]
expr       = or [ "else" ( expr | block | "return" [expr] | "break" | "continue" ) ]
or         = and { "or" and }        and = not { "and" not }       not = "not" not | comparison
comparison = binary { ( "==" | "!=" | "<" | "<=" | ">" | ">=" ) binary }
binary     = operators | ^ & << >> + - * / %, by increasing precedence
unary      = ( "-" | "~" ) unary | atom { "." NAME | "[" expr "]" | "[" [expr] ".." [expr] "]" | "(" args ")" }
atom       = INTEGER | FLOAT | TEXT | CHARACTER | "true" | "false" | "none" | "zero" | NAME
           | "(" expr ")" | "[" expr { "," expr } "]" | "[" expr "repeat" const "]" | if | match
```

## 22. The compiler written in Borne

The folder `self/` holds a second Borne compiler, written in Borne: parsing, proofs, x86-64 machine code and a virtual machine. It lives in fixed-size arrays and carries `denies all`, so it reaches no file, no network and no raw memory. BorneOS uses it to program without any other tool. Under Linux, `tests/studio_bridge.bn` turns it into a command:

```sh
./borne build tests/studio_bridge.bn -o studio
(printf j; cat examples/hello.bn) | ./studio      # j: machine code, r: interpreter, c: check only
```

`programs/` holds the demonstration programs. They draw on a canvas of 400 × 300 points with the functions of `self/canvas.bn`, which do not exist in the reference compiler. Six of them are BorneOS extensions, for example `firewall.bn`.

| File | Role |
|---|---|
| `lex.bn`, `parse.bn` | lexer and parser |
| `types.bn`, `prove.bn` | types, constants, proof engine |
| `gen.bn`, `flow.bn` | checking, intermediate code, dependencies |
| `jit.bn` | translation to machine code |
| `vm.bn` | interpreter, breakpoints, memory limits |
| `keep.bn` | durable variables |
| `ext.bn`, `extension.bn` | system extensions: proven time and memory, installation, library |

**It does not cover all of Borne**: no `trusted`, `secret`, `atomic`, permissions, `embed`, or stored integers of more than 64 bits. It also refuses a few programs that `borne` accepts (very wide intermediate computations, expressions nested over a hundred levels deep).

| Test | What it checks |
|---|---|
| `tests/studio.py` | same programs in both compilers: same refusals, same output |
| `tests/native.py` | machine code against interpreter |
| `tests/extensions.py` | trapped or random extensions: same memory and verdict in both, proven duration never exceeded, nothing private visible from the network |
| `tests/mutants.py` | randomly damaged programs: no crash, no loop, no false proof |

## 23. Known limits

- **No heap and no growable collections.** All memory is sized at compile time. This is a choice for kernels and embedded systems, and a real constraint for a server or a desktop application.
- **No threads**: race protection only covers interrupts.
- **No generic structures**, no modules with private visibility, no package manager.
- **Conservative proofs**: a correct program may be refused and need an `if` or an `else`.
- **Reference compiler in Python**, relying on LLVM for machine code. It takes over a minute on BorneOS, about 24,000 lines.
- **Targets**: see [section 1](#1-installation). Only Linux x86-64 is really exercised.
- **Ecosystem**: the language was just born. No AI saw it during training; it needs the cheat sheet of section 19.
- **Cryptography** not audited by a third party, and slower than OpenSSL: 1.3 to 7 times for SHA-256 depending on the processor, 5 to 6 times for ChaCha20-Poly1305, 1.2 to 2.6 times for signatures and key exchange. **Do not use it for sensitive data.**

## 24. Where the ideas come from

The syntax, the combination and the implementation are original, but the ideas have ancestors: interval types and absence of run-time errors (Ada/SPARK, Wuffs), references limited to parameters (Hylo), invariants by elimination (Houdini), bounded differences for indexes (ABCD), `else` on optional values (Zig, Swift), isolation by the language (Singularity), constant time checked by types (FaCT, HACL*), effects and permissions tracked by the compiler (Koka), worst-case duration computed before execution (WCET analyses, the eBPF verifier). Machine code is produced by LLVM, as for Rust, Swift and Clang.

The code, the tests and this documentation were written with Claude, an AI by Anthropic, at the request of the author of the repository. No complete human review has taken place yet: take that into account before any serious use.

Contributions are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).

## 25. License

[MIT](LICENSE). Two elements come from elsewhere: the list of certificate authorities `std/roots.bin`, taken from the Mozilla project (MPL 2.0), and LLVM, which is not included. Details in [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
