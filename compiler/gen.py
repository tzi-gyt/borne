"""Checks the program and generates LLVM IR, in one flow-sensitive pass."""

import os
import struct
from syntax import N, BorneError, walk
from core import (
    BOOL,
    Env,
    F32,
    F64,
    Facts,
    MAXLEN,
    NAMES,
    NEVER,
    PRIM,
    STR,
    TArr,
    TBool,
    TEnum,
    TFloat,
    TInt,
    TNever,
    TNone,
    TOpt,
    TSlice,
    TStr,
    TStruct,
    TVoid,
    VOID,
    compat,
    fits,
    hassec,
    isagg,
    layout,
    membits,
    overlap,
    regw,
    show,
    size_align,
    unsec,
    zero_ok,
)

BUILTINS = set("""print write format wrap clamp fit min max abs sqrt int f32 f64 swap copy embed fetch_add rotl popcount
clz ctz float_bits float_from_bits reveal wipe port_in8 port_in16 port_in32 port_out8 port_out16 port_out32 mem_load8 mem_load16
mem_load32 mem_load64 mem_store8 mem_store16 mem_store32 mem_store64 addr_of raw_slice asm asm_get""".split())
TRUSTED = {b for b in BUILTINS if b.startswith(("port_", "mem_"))} | {"addr_of", "raw_slice", "asm", "asm_get"}
FLIP = {"<": ">", "<=": ">=", ">": "<", ">=": "<=", "==": "==", "!=": "!="}
NEG = {"<": ">=", "<=": ">", ">": "<=", ">=": "<", "==": "!=", "!=": "=="}


class V:
    """t = type, v = LLVM operand; integers: w bits, interval [lo, hi], symbolic bounds."""

    __slots__ = ("t", "v", "w", "lo", "hi", "ubs", "lbs", "ep", "len", "adds", "tmp")

    def __init__(self, t, v, w=0, lo=0, hi=0, ubs=(), lbs=(), ep=-1, len=None, adds=None, tmp=False):
        self.t = t
        self.v = v
        self.w = w
        self.lo = lo
        self.hi = hi
        self.ubs = ubs
        self.lbs = lbs
        self.ep = ep
        self.len = len
        self.adds = adds
        self.tmp = tmp

    @property
    def const(self):
        return self.w and self.lo == self.hi


class Var:
    count = 0

    def __init__(self, name, t, kind, ptr=None, val=None, mut=False, atomic=False, glob=False, len=None):
        Var.count += 1
        self.id = name if glob else f"{name}%{Var.count}"
        self.name = name
        self.t = t
        self.kind = kind
        self.ptr = ptr
        self.val = val
        self.mut = mut
        self.atomic = atomic
        self.glob = glob
        self.len = len


class Place:
    def __init__(self, t, ptr, path, key, var, mut, len=None):
        self.t, self.ptr, self.path, self.key, self.var, self.mut, self.len = t, ptr, path, key, var, mut, len


class FS:
    def __init__(self):
        self.allocas, self.blocks, self.cur = [], [], None


class Poison(Exception):
    pass


class Gen(Facts):
    def __init__(self, decls, verify=False, freestanding=False, base="."):
        super().__init__()
        self.decls, self.verify, self.freestanding = decls, verify, freestanding
        self.warnings = []
        self.reveals = []
        self.wsec = False
        self.errors, self.consts, self.types, self.globals, self.fns = [], {}, {}, {}, {}
        self.out, self.gl, self.n, self.strs, self.meta, self.insts = [], [], 0, {}, {}, {}
        self.dry = 0
        self.fail = None
        self.loops = []
        self.scopes = []
        self.tsub = {}
        self.proofs = {"index": 0, "overflow": 0, "division": 0, "slice": 0, "runtime checks": 0}
        self.fs = FS()
        self.queue = []
        self.used_intr = set()
        self.times = 1
        self.lname = None
        self.costs = {}
        self.bounds = {}

    # ------------------------------------------------------------ proven durations (`within`)
    NOEND = 1 << 62

    def step(self, k, n=None, why=None):
        """Counts k steps (turns, calls, compared bytes), as many times as the enclosing loops repeat them."""
        if self.dry or self.lname is None:
            return
        c = self.costs[self.lname]
        c[0] = min(c[0] + k * self.times, self.NOEND)
        if c[0] >= self.NOEND and c[2] is None and n is not None:
            c[2] = (n, why)

    def duration(self, l, seen=()):
        """(steps at most, reason when there is no limit)"""
        if l in seen:
            return self.NOEND, (self.insts[l], "recursion")
        if l in self.bounds:
            return self.bounds[l]
        c = self.costs.get(l)
        if c is None:
            return 0, None
        t, why = c[0], c[2]
        for m, k in c[1].items():
            d, w = self.duration(m, seen + (l,))
            t = min(t + d * k, self.NOEND)
            if t >= self.NOEND and why is None:
                why = w or (self.insts[m], "call")
        if not seen:
            self.bounds[l] = t, why
        return t, why

    def check_durations(self):
        for l, f in list(self.insts.items()):
            if f.within is None or "extern" in f.flags:
                continue
            try:
                most = self.cint(f.within)
            except BorneError as e:
                self.report(e)
                continue
            t, why = self.duration(l)
            if t <= most:
                continue
            if t >= self.NOEND:
                self.report(
                    self.E(
                        "E410",
                        f"`{f.name}`: no proven time limit",
                        f,
                        (f"{why[1]}, line {why[0].pos[1]}: " if why else "")
                        + (
                            "write it with a for loop"
                            if why and why[1] == "recursion"
                            else (
                                "remove the printing"
                                if why and why[1] == "printing"
                                else "iterate with for over a range or an array of known size"
                            )
                        ),
                    )
                )
            else:
                self.report(
                    self.E(
                        "E410",
                        f"`{f.name}` can take {t} steps, limit {most}",
                        f,
                        "a step = a call, a loop turn or a compared byte",
                    )
                )

    # ------------------------------------------------------------ helpers
    def E(self, code, msg, n, help=None):
        return BorneError(code, msg, n.pos if hasattr(n, "pos") else n, help)

    def report(self, e):
        if self.dry or isinstance(e, Poison):
            return
        if not any(x.pos == e.pos and x.code == e.code for x in self.errors):
            self.errors.append(e)

    def warn(self, e):
        if not self.dry and not any(x.pos == e.pos for x in self.warnings):
            self.warnings.append(e)

    def tmp(self):
        self.n += 1
        return f"%t{self.n}"

    def lab(self, h="b"):
        self.n += 1
        return f"{h}{self.n}"

    def emit(self, s):
        if self.fs.cur is not None:
            self.fs.cur[1].append(s)

    def op(self, s):
        r = self.tmp()
        self.emit(f"{r} = {s}")
        return r

    def start(self, l):
        self.fs.cur = (l, [])
        self.fs.blocks.append(self.fs.cur)

    def term(self, s):
        self.emit(s)
        self.fs.cur = None

    def br(self, l):
        self.term(f"br label %{l}")

    STACK_MAX = 262144

    def alloca(self, t):
        s, a = size_align(t)
        r = self.tmp()
        if s > self.STACK_MAX:
            raise BorneError(
                "E411",
                f"{show(t)} takes {s // 1024} KiB: too much for the stack (limit: {self.STACK_MAX // 1024} KiB)",
                self.spos,
                "keep it in a global variable, and read its fields without copying the whole",
            )
        self.fs.allocas.append(f"{r} = alloca {self.mty(t)}, align {max(a, 8 if s >= 16 else a)}")
        return r

    def count(self, k):
        if not self.dry:
            self.proofs[k] += 1

    # ------------------------------------------------------------ LLVM types
    def mty(self, t):
        if isinstance(t, TInt):
            return f"i{membits(t)}"
        if isinstance(t, TBool) or (isinstance(t, TEnum) and t.simple):
            return "i8"
        if isinstance(t, TFloat):
            return "float" if t.bits == 32 else "double"
        if isinstance(t, TStr):
            return "{ ptr, i64 }"
        return f"[{size_align(t)[0]} x i8]"

    def rty(self, t):
        if isinstance(t, TInt):
            return f"i{regw(t.lo, t.hi)}"
        if isinstance(t, TBool):
            return "i1"
        if isinstance(t, TEnum) and t.simple:
            return "i32"
        if isinstance(t, (TVoid, TNever)) or isagg(t):
            return "void"
        return self.mty(t)

    # ------------------------------------------------------------ types and constants
    def rtype(self, n):
        if n is None:
            return VOID
        if n.k == "tname":
            if n.name in self.tsub:
                return self.tsub[n.name]
            if n.name in PRIM:
                return PRIM[n.name]
            t = self.types.get(n.name)
            if t is None:
                raise self.E("E100", f"unknown type `{n.name}`", n, self.near(n.name, list(PRIM) + list(self.types)))
            if isinstance(t, N):
                t = self.types[n.name] = self.rtype(t)
            return t
        if n.k == "trange":
            lo, hi = self.cint(n.lo), self.cint(n.hi)
            if not n.inc:
                hi -= 1
            if lo > hi:
                raise self.E("E110", f"empty range {lo}..={hi}", n)
            if not fits(lo, hi, 128):
                raise self.E("E110", "a stored type must fit in 128 bits", n)
            return TInt(lo, hi)
        if n.k == "tsecret":
            t = self.rtype(n.t)
            if not isinstance(t, TInt):
                raise self.E(
                    "E110", f"secret applies to an integer type, not to {show(t)}", n, "for an array: [32]secret u8"
                )
            return TInt(t.lo, t.hi, True)
        if n.k == "topt":
            return TOpt(self.rtype(n.t))
        if n.k == "tslice":
            return TSlice(self.rtype(n.t))
        c = self.cint(n.n)
        if not 0 < c <= MAXLEN:
            raise self.E("E110", f"invalid array size: {c}", n)
        t = self.rtype(n.t)
        if isinstance(t, TSlice):
            raise self.E("E303", "a slice []T cannot be stored: it only exists as a parameter", n)
        return TArr(c, t)

    def cint(self, n):
        v = self.ceval(n)
        if type(v) is not int:
            raise self.E("E110", "constant integer expected", n)
        return v

    def near(self, name, names):
        import difflib

        m = difflib.get_close_matches(name, names, 1)
        return f"did you mean `{m[0]}`?" if m else None

    def islocal(self, name):
        return any(name in s for s in self.scopes)

    def ceval(self, n):
        k = n.k
        if k in ("int", "float", "bool"):
            return n.v
        if k == "str":
            return n.v
        if k == "name" and n.name in self.consts and not self.islocal(n.name):
            c = self.consts[n.name]
            if isinstance(c, N):
                if getattr(c, "busy", 0):
                    raise self.E("E100", f"constant `{n.name}` defined by itself", n)
                c.busy = 1
                v = self.ceval(c.e)
                c.busy = 0
                if c.ty is not None:
                    t = self.rtype(c.ty)
                    if isinstance(t, TFloat):
                        v = float(v)
                    if isinstance(t, TInt) and type(v) is int and not t.lo <= v <= t.hi:
                        raise self.E("E200", f"{v} outside {show(t)}", c)
                self.consts[n.name] = c = v
            if not isinstance(c, Var):
                return c
        if k == "neg":
            return -self.ceval(n.e)
        if k == "inv":
            return ~self.cint(n.e)
        if k == "field" and n.name == "len":
            if n.e.k == "name" and self.islocal(n.e.name):
                raise self.E("E100", "constant value expected", n)
            if n.e.k == "name" and n.e.name in self.globals and isinstance(self.globals[n.e.name].t, TArr):
                return self.globals[n.e.name].t.n
            if (
                n.e.k == "name"
                and isinstance(self.consts.get(n.e.name), Var)
                and isinstance(self.consts[n.e.name].t, TArr)
            ):
                return self.consts[n.e.name].t.n
            v = self.ceval(n.e)
            if isinstance(v, bytes):
                return len(v)
        if k == "bin":
            a, b = self.ceval(n.a), self.ceval(n.b)
            if n.op in "/%" and b == 0:
                raise self.E("E202", "division by zero", n)
            try:
                return {
                    "+": lambda: a + b,
                    "-": lambda: a - b,
                    "*": lambda: a * b,
                    "/": lambda: a // b if type(a) is int and type(b) is int else a / b,
                    "%": lambda: a % b,
                    "&": lambda: a & b,
                    "|": lambda: a | b,
                    "^": lambda: a ^ b,
                    "<<": lambda: a << b,
                    ">>": lambda: a >> b,
                }[n.op]()
            except TypeError:
                pass
        raise self.E("E100", "constant value expected (computable at compile time)", n)

    def cbytes(self, n, t, segs):
        """Flattens a constant initialiser into pieces: bytes or ('ptr', string)."""

        def raw(b):
            if segs and isinstance(segs[-1], bytearray):
                segs[-1].extend(b)
            else:
                segs.append(bytearray(b))

        sz, _ = size_align(t)
        if n.k == "zero":
            if not zero_ok(t):
                raise self.E("E110", f"zero is not a value of {show(t)}", n)
            return raw(bytes(sz))
        if isinstance(t, TInt):
            v = self.cint(n)
            if not t.lo <= v <= t.hi:
                raise self.E("E200", f"{v} is not in {show(t)}", n)
            return raw((v % (1 << (sz * 8))).to_bytes(sz, "little"))
        if isinstance(t, TBool):
            v = self.ceval(n)
            if type(v) is not bool:
                raise self.E("E110", "bool expected", n)
            return raw(bytes([v]))
        if isinstance(t, TFloat):
            return raw(struct.pack("<f" if t.bits == 32 else "<d", float(self.ceval(n))))
        if isinstance(t, TStr):
            v = self.ceval(n)
            if not isinstance(v, bytes):
                raise self.E("E110", "text expected", n)
            segs.append(("ptr", self.strc(v)))
            return raw(len(v).to_bytes(8, "little"))
        if isinstance(t, TEnum) and t.simple and n.k == "field" and n.e.k == "name" and self.types.get(n.e.name) is t:
            return raw(bytes([self.variant(t, n.name, n)[0]]))
        if isinstance(t, TOpt):
            if n.k == "none":
                return raw(bytes(sz))
            i = size_align(t.t)[0]
            self.cbytes(n, t.t, segs)
            return raw(b"\1" + bytes(sz - i - 1))
        if isinstance(t, TArr):
            if n.k == "call" and n.f.k == "name" and n.f.name == "embed":
                b = self.embed(n)
                if len(b) != sz or t.t != PRIM["u8"]:
                    raise self.E("E110", f"the file is {len(b)} bytes, the type {show(t)}", n)
                return raw(b)
            if n.k == "str" and t.t == PRIM["u8"] and len(n.v) == t.n:
                return raw(n.v)
            if n.k == "repeat":
                c = self.cint(n.n)
                if c != t.n:
                    raise self.E("E110", f"{c} elements instead of {t.n}", n)
                s2 = []
                self.cbytes(n.e, t.t, s2)
                if len(s2) == 1 and isinstance(s2[0], bytearray):
                    return raw(bytes(s2[0]) * c)
                for _ in range(c):
                    self.cbytes(n.e, t.t, segs)
                return
            if n.k == "array":
                if len(n.es) != t.n:
                    raise self.E("E110", f"{len(n.es)} elements instead of {t.n}", n)
                for e in n.es:
                    self.cbytes(e, t.t, segs)
                return
        if isinstance(t, TStruct) and n.k == "call" and n.f.k == "name" and self.types.get(n.f.name) is t:
            pos = 0
            for (fnm, ft, off), a in zip(t.fields, self.match_args(n, [f[0] for f in t.fields], t.name)):
                raw(bytes(off - pos))
                self.cbytes(a[2], ft, segs)
                pos = off + size_align(ft)[0]
            return raw(bytes(sz - pos))
        if n.k == "name" and isinstance(self.consts.get(n.name), Var):
            return self.cbytes(self.consts[n.name].val, t, segs)
        raise self.E("E110", f"constant initializer of type {show(t)} expected", n)

    def embed(self, n):
        f = n.args[0][2].v.decode()
        p = os.path.join(os.path.dirname(n.pos[0]), f)
        if not os.path.exists(p):
            p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), f)
        try:
            return open(p, "rb").read()
        except OSError:
            raise self.E("E100", f"file not found: {p}", n)

    def strc(self, b):
        if b not in self.strs:
            self.strs[b] = f"@.s{len(self.strs)}"
            self.gl.append(
                f'{self.strs[b]} = private unnamed_addr constant [{len(b) or 1} x i8] c"{esc(b or bytes(1))}", align 1'
            )
        return self.strs[b]

    def global_def(self, name, t, n, const):
        segs = []
        self.cbytes(n, t, segs)
        sz_, a = size_align(t)
        a = 64 if sz_ >= 64 else max(a, 16)
        if self.freestanding and sz_ and sz_ % 4096 == 0:
            a = 4096  # whole pages, so their permissions can be set without touching the neighbours
        kind = "constant" if const else "global"
        if len(segs) == 1 and not any(segs[0]):
            self.gl.append(f"@{name} = internal {kind} [{len(segs[0])} x i8] zeroinitializer, align {a}")
            return
        tys = ", ".join("ptr" if isinstance(s, tuple) else f"[{len(s)} x i8]" for s in segs)
        vs = ", ".join(f"ptr {s[1]}" if isinstance(s, tuple) else f'[{len(s)} x i8] c"{esc(s)}"' for s in segs)
        self.gl.append(f"@{name} = internal {kind} <{{ {tys} }}> <{{ {vs} }}>, align {a}")

    def variant(self, t, name, n):
        for i, (v, fs) in enumerate(t.variants):
            if v == name:
                return i, fs
        raise self.E("E100", f"`{name}` is not a variant of {t.name}", n, self.near(name, [v[0] for v in t.variants]))

    def match_args(self, n, names, what):
        if len(n.args) != len(names):
            raise self.E(
                "E110", f"{what} expects {len(names)} argument(s) ({', '.join(names)}), {len(n.args)} given", n
            )
        if names and all(a[0] for a in n.args):
            by = {a[0]: a for a in n.args}
            for x in by:
                if x not in names:
                    raise self.E("E100", f"{what} has no field `{x}`", n, self.near(x, names))
            if len(by) == len(names):
                return [by[x] for x in names]
        for a, x in zip(n.args, names):
            if a[0] and a[0] != x:
                raise self.E("E110", f"argument `{a[0]}` given in place of `{x}`", n)
        return n.args

    # ------------------------------------------------------------ program
    def run(self):
        self.file_of = {d.name: d.pos[0] for d in self.decls}
        for d in self.decls:
            try:
                nm = getattr(d, "name", None)
                if nm in BUILTINS or nm in PRIM:
                    raise self.E("E101", f"`{nm}` is reserved by the language", d)
                if nm in self.consts or nm in self.types or nm in self.fns or nm in self.globals:
                    raise self.E("E101", f"`{nm}` is already defined", d)
                if d.k == "const":
                    self.consts[nm] = d
                elif d.k == "type":
                    self.types[nm] = d.ty
                elif d.k == "struct":
                    self.types[nm] = TStruct(nm)
                elif d.k == "enum":
                    t = self.types[nm] = TEnum(nm)
                    t.simple = not any(v[1] for v in d.variants)
                elif d.k == "fn":
                    self.fns[nm] = d
                elif d.k == "global":
                    self.globals[nm] = Var(nm, None, "mem", "@" + nm, mut=True, atomic=d.atomic, glob=True)
            except BorneError as e:
                self.report(e)
        todo = [d for d in self.decls if d.k in ("struct", "enum")]
        busy = set()

        def lay(d):
            t = self.types[d.name]
            if not isinstance(t, TStruct if d.k == "struct" else TEnum):
                return  # name already taken: reported below
            if (t.fields if d.k == "struct" else t.variants) is not None:
                return
            if d.name in busy:
                raise self.E("E110", f"{d.name} contains itself: infinite size", d, "use an index into an array")
            busy.add(d.name)

            def deps(n):
                if n.k == "tname":
                    for o in todo:
                        if o.name == n.name:
                            lay(o)
                    x = self.types.get(n.name)
                    if isinstance(x, N):
                        deps(x)
                elif n.k in ("tarr", "topt", "tsecret"):
                    deps(n.t)
                elif n.k == "tslice":
                    raise self.E(
                        "E303", "a slice []T cannot be stored in a struct", n, "store an array, an index, or a str"
                    )

            fl = d.fields if d.k == "struct" else [f for v in d.variants for f in v[1]]
            for f in fl:
                deps(f[1])
            if d.k == "struct":
                t.fields = layout([(f[0], self.rtype(f[1])) for f in fl])
            else:
                t.variants = [(v[0], layout([(f[0], self.rtype(f[1])) for f in v[1]], 8)) for v in d.variants]

        for d in todo:
            try:
                lay(d)
            except BorneError as e:
                self.report(e)
                t = self.types[d.name]
                if d.k == "struct":
                    t.fields = t.fields or []
                else:
                    t.variants = t.variants or []
        for d in self.decls:
            try:
                if d.k == "const":
                    self.def_const(d)
                elif d.k == "global" and d.name in self.globals:
                    self.globals[d.name].t = self.rtype(d.ty)
            except BorneError as e:
                self.report(e)
        for d in self.decls:
            if d.k == "global" and d.name in self.globals and self.globals[d.name].t:
                try:
                    t = self.globals[d.name].t
                    if d.atomic and not isinstance(t.t if isinstance(t, TArr) else t, (TInt, TBool)):
                        raise self.E("E310", "atomic applies to an integer, a bool, or an array of these", d)
                    self.global_def(d.name, t, d.e, False)
                except BorneError as e:
                    self.report(e)
        if any(d.k == "global" and d.keep for d in self.decls):
            import keep

            for d in keep.build(self)[0]:
                self.fns[d.name] = d
                self.decls.append(d)
                self.file_of[d.name] = d.pos[0]
        for f in self.fns.values():
            if len(f.params) > 16:
                self.report(
                    self.E(
                        "E405",
                        f"`{f.name}` has more than 16 parameters: group them in a struct",
                        f,
                        "the proof of dependencies and flow handles at most 16 parameters",
                    )
                )
        self.analyse()
        for f in list(self.fns.values()):
            if not f.tparams and f.k == "fn":
                try:
                    self.fn(f, f.name, {})
                except BorneError as e:
                    self.report(e)
                except Poison:
                    pass
        if not self.errors:
            self.check_durations()
        if not self.errors:
            import flow

            flow.check(self)
        return self.module()

    def def_const(self, d):
        if isinstance(self.consts[d.name], Var):
            return
        e = d.e
        if d.ty is not None:
            t = self.rtype(d.ty)
            if isagg(t):
                self.global_def("c." + d.name, t, e, True)
                self.consts[d.name] = Var(d.name, t, "mem", "@c." + d.name, val=e, glob=False)
                return
        elif e.k == "call" and e.f.k == "name" and e.f.name == "embed":
            t = TArr(len(self.embed(e)), PRIM["u8"])
            self.global_def("c." + d.name, t, e, True)
            self.consts[d.name] = Var(d.name, t, "mem", "@c." + d.name, val=e)
            return
        elif e.k in ("array", "repeat"):
            raise self.E(
                "E110",
                "a constant array must declare its type",
                d,
                f"const {d.name}: [{len(e.es) if e.k == 'array' else 'N'}]u8 = ...",
            )
        self.ceval(N("name", d.pos, name=d.name))

    # ------------------------------------------------------------ whole-program analyses: effects, races, recursion
    def analyse(self):
        calls, rd, wr = {}, {}, {}
        self.locals = {}
        escaped, raw = set(), set()  # addresses taken by addr_of; functions that write raw memory
        for f in self.fns.values():
            c, r, w, loc = set(), set(), set(), {p[0] for p in f.params}

            def names(n):
                if n.k == "let":
                    loc.add(n.name)
                if n.k == "for":
                    loc.update(x for x in (n.a, n.b) if x)
                if n.k == "if" and n.bind:
                    loc.add(n.bind)
                if n.k == "pvar":
                    loc.update(n.binds or [])

            if f.body:
                walk(f.body, names)
            self.locals[f.name] = loc

            def root(n):
                while n.k in ("field", "index", "slice"):
                    n = n.e
                return n.name if n.k == "name" else None

            def vis(n):
                if n.k == "name" and n.name in self.globals:
                    r.add(n.name)
                if n.k == "assign" and root(n.lv) in self.globals:
                    w.add(root(n.lv))
                if n.k == "call" and n.f.k == "name":
                    nm = n.f.name
                    if nm in self.fns:
                        c.add(nm)
                    if nm == "addr_of" and n.args and root(n.args[0][2]) in self.globals:
                        escaped.add(root(n.args[0][2]))
                    if nm in ("asm", "asm_get") or nm.startswith("mem_store"):
                        raw.add(f.name)
                    if nm in ("print", "write"):
                        c.update(
                            x
                            for x in ("print_str", "print_int", "print_nat", "print_bool", "print_f64", "print_end")
                            if x in self.fns
                        )
                    if nm == "format":
                        c.update(
                            x for x in ("text_str", "text_int", "text_nat", "text_bool", "text_f64") if x in self.fns
                        )
                    for i, (_, m, a) in enumerate(n.args):
                        if a.k in ("name", "field", "index", "slice") and (
                            m or nm == "swap" or (nm == "fetch_add" and i == 0)
                        ):
                            if root(a) in self.globals:
                                w.add(root(a))

            if f.body:
                walk(f.body, vis)
            calls[f.name], rd[f.name], wr[f.name] = c, r - loc, w - loc
        self.calls = calls

        def close(m):
            ch = True
            while ch:
                ch = False
                for f in m:
                    for g in calls[f]:
                        if not m[g] <= m[f]:
                            m[f] |= m[g]
                            ch = True

        drd, dwr = {k: set(v) for k, v in rd.items()}, {k: set(v) for k, v in wr.items()}
        for f in raw:
            wr[f] |= escaped  # whatever a raw write may have changed is no longer known
        close(rd)
        close(wr)
        self.reads, self.writes = rd, wr
        self.taken = {(g,) for g in escaped if g in self.globals}
        # recursion
        reach = {f: set(c) for f, c in calls.items()}
        ch = True
        while ch:
            ch = False
            for f in reach:
                for g in list(reach[f]):
                    if not reach[g] <= reach[f]:
                        reach[f] |= reach[g]
                        ch = True
        self.scc = {f: {g for g in reach[f] if f in reach[g]} for f in reach}  # groups of mutually recursive functions
        for f in self.fns.values():
            if f.name in reach[f.name]:
                if f.dec is None and len(self.scc[f.name]) > 1:
                    self.report(
                        self.E(
                            "E400",
                            f"mutual recursion through `{f.name}`: the stack cannot be bounded",
                            f,
                            "give each function of the cycle ({}) a measure `decreases n` that gets smaller at each call".format(
                                ", ".join(sorted(self.scc[f.name])[:5])
                            ),
                        )
                    )
                elif f.dec is None:
                    self.report(
                        self.E(
                            "E400",
                            f"`{f.name}` is recursive without a decreasing measure",
                            f,
                            "add after the return type: decreases n   (n: integer parameter that gets smaller at each call)",
                        )
                    )
        # permissions: `denies x` = no reachable function has capability x
        known = {c for f in self.fns.values() for c in f.caps}
        for f in self.fns.values():
            for d in f.denies:
                if d != "all" and d not in known:
                    self.report(self.E("E521", f"unknown capability `{d}`", f, self.near(d, list(known) + ["all"])))
                    continue
                prev, todo, hit = {f.name: None}, [f.name], None
                while todo and hit is None:
                    x = todo.pop(0)
                    if d in self.fns[x].caps or (d == "all" and "trusted" in self.fns[x].flags):
                        hit = x
                        break
                    for y in sorted(calls[x]):
                        if y not in prev:
                            prev[y] = x
                            todo.append(y)
                if hit:
                    path = []
                    while hit:
                        path.append(hit)
                        hit = prev[hit]
                    self.report(
                        self.E(
                            "E520",
                            f"`{f.name}` denies the capability {d}, but can reach it: {' -> '.join(reversed(path))}",
                            f,
                            "remove this call, or move it out of the isolated area",
                        )
                    )
        # races between interrupts and normal code
        irq = {f.name for f in self.fns.values() if "interrupt" in f.flags}
        ir = set(irq).union(*[reach[f] for f in irq]) if irq else set()
        roots = [f for f in self.fns if f not in ir] + []
        nm = set(roots).union(*[reach[f] for f in roots]) if roots else set()
        if irq:
            for g, v in self.globals.items():
                if v.atomic:
                    continue
                i, m = any(g in drd[f] for f in ir), any(g in drd[f] for f in nm)
                if i and m and (any(g in dwr[f] for f in ir | nm)):
                    d = next(d for d in self.decls if d.k == "global" and d.name == g)
                    self.report(
                        self.E(
                            "E310",
                            f"possible race: `{g}` is shared between an interrupt and the rest of the program",
                            d,
                            f"declare: atomic var {g}",
                        )
                    )

    # ------------------------------------------------------------ functions
    def sig(self, f, sub=None):
        old, self.tsub = self.tsub, sub or {}
        try:
            return [(p[0], self.rtype(p[1]), p[2]) for p in f.params], self.rtype(f.ret)
        finally:
            self.tsub = old

    def fn(self, f, lname, sub):
        if lname in self.insts:
            return
        self.insts[lname] = f
        saved = (
            self.fs,
            self.env,
            self.scopes,
            self.tsub,
            self.loops,
            self.fail,
            getattr(self, "f", None),
            self.dry,
            getattr(self, "ret", None),
        )
        time_ = self.times, self.lname
        self.dry = 0
        self.times, self.lname = 1, lname
        self.costs[lname] = [0, {}, None]
        try:
            ps, ret = self.sig(f, sub)
            if isinstance(ret, TSlice):
                raise self.E(
                    "E303",
                    "a function cannot return a slice (the memory could disappear)",
                    f,
                    "receive the destination as a mut parameter",
                )
            self.fs, self.env, self.scopes, self.tsub, self.loops, self.fail, self.f, self.ret = (
                FS(),
                Env(),
                [{}],
                sub,
                [],
                None,
                f,
                ret,
            )
            args = []
            ext = "extern" in f.flags
            if isagg(ret):
                s, a = size_align(ret)
                args.append(f"ptr noalias nocapture sret([{s} x i8]) align {a} %ret")
            self.start("entry")
            for (n, t, mut), pn in zip(ps, f.params):
                a = f"%a.{n}"
                if isinstance(t, TSlice):
                    ro = "" if mut else " readonly"
                    args += [f"ptr noalias nocapture{ro} align {size_align(t.t)[1]} {a}", f"i64 {a}.n"]
                    v = Var(n, t, "mem", a, mut=mut)
                    v.len = f"{a}.n"
                elif mut or isagg(t):
                    s, al = size_align(t)
                    ro = "" if mut else " readonly"
                    args.append(f"ptr noalias nocapture{ro} align {al} dereferenceable({s}) {a}")
                    v = Var(n, t, "mem", a, mut=mut)
                elif isinstance(t, TStr):
                    args += [f"ptr {a}", f"i64 {a}.n"]
                    v = Var(n, t, "val", val=V(STR, a, len=f"{a}.n"))
                else:
                    args.append(f"{self.rty(t)} {a}")
                    v = Var(n, t, "val", val=V(t, a, regw(t.lo, t.hi), t.lo, t.hi) if isinstance(t, TInt) else V(t, a))
                if not ext:
                    self.declare(v, pn[3])
            if ext:
                self.gl.append(f"declare {self.rty(ret)} @{f.name}({', '.join(x.rsplit(' ', 1)[0] for x in args)})")
                return
            if f.dec:
                d = next((p for p in ps if p[0] == f.dec), None)
                if not d or not isinstance(d[1], TInt) or d[2]:
                    raise self.E("E400", f"decreases {f.dec}: non-mut integer parameter expected", f)
            nerr = len(self.errors)
            self.block(f.body)
            if self.env is not None:
                if isinstance(ret, TVoid):
                    self.term("ret void")
                elif len(self.errors) > nerr:
                    return
                else:
                    raise self.E(
                        "E401",
                        f"`{f.name}` can end without "
                        + ("looping (type never)" if isinstance(ret, TNever) else "returning a value"),
                        f.endpos,
                    )
            exp = "export" in f.flags or "interrupt" in f.flags
            head = f"define {'' if exp else 'internal '}{self.rty(ret)} @{self.ln(lname)}({', '.join(args)}) #{1 if isinstance(ret, TNever) else 0} {{"
            body = [head]
            for i, (l, ls) in enumerate(self.fs.blocks):
                body.append(l + ":")
                if i == 0:
                    body += ["  " + x for x in self.fs.allocas]
                body += ["  " + x for x in ls]
                if not ls or not ls[-1].startswith(("br ", "ret ", "unreachable", "switch ")):
                    body.append("  unreachable")
            self.out.append("\n".join(body) + "\n}")
        finally:
            self.fs, self.env, self.scopes, self.tsub, self.loops, self.fail, self.f, self.dry, self.ret = saved
            self.times, self.lname = time_

    def ln(self, n):
        if n == "main" and not self.freestanding:
            return "bn.main"
        return n if all(c.isalnum() or c in "_." for c in n) else f'"{n}"'

    def declare(self, v, n):
        if v.name != "_":
            if any(v.name in s for s in self.scopes):
                raise self.E(
                    "E101", f"`{v.name}` already exists here", n, "Borne forbids shadowing: choose another name"
                )
            for d in (self.globals, self.consts, self.fns, self.types):
                if v.name in d and self.file_of[v.name] == self.f.pos[0]:
                    raise self.E("E101", f"`{v.name}` shadows a global definition", n, "choose another name")
            if v.name in BUILTINS or v.name in PRIM:
                raise self.E("E101", f"`{v.name}` is reserved by the language", n)
            self.scopes[-1][v.name] = v
        return v

    def key(self, k, ty, deps):
        self.kty[k] = ty
        self.kdeps[k] = deps
        return k

    def lookup(self, name, n):
        for s in reversed(self.scopes):
            if name in s:
                v = s[name]
                if v.kind == "poison":
                    raise Poison()
                return v
        if name in self.locals.get(self.f.name, ()):
            raise self.E("E100", f"`{name}` is used before its declaration", n)
        if name in self.globals:
            g = self.globals[name]
            if g.t is None:
                raise Poison()
            return g
        if name in self.consts:
            c = self.consts[name]
            if isinstance(c, Var):
                return c
            if isinstance(c, N):
                raise Poison()
            return c
        allv = (
            [x for s in self.scopes for x in s]
            + list(self.globals)
            + list(self.consts)
            + list(self.fns)
            + list(BUILTINS)
        )
        raise self.E("E100", f"unknown name `{name}`", n, self.near(name, allv))

    # ------------------------------------------------------------ instructions
    def block(self, b, scope=True):
        if scope:
            self.scopes.append({})
        try:
            for s in b.body:
                if self.env is None:
                    self.report(self.E("E402", "code never reached", s))
                    break
                try:
                    self.stmt(s)
                except BorneError as e:
                    self.report(e)
                    if s.k == "let":
                        self.scopes[-1][s.name] = Var(s.name, None, "poison")
                    if self.fs.cur is None and self.env is not None:
                        self.start(self.lab("err"))
                except Poison:
                    if s.k == "let":
                        self.scopes[-1][s.name] = Var(s.name, None, "poison")
                    if self.fs.cur is None and self.env is not None:
                        self.start(self.lab("err"))
        finally:
            if scope:
                if self.env is not None:
                    self.leave(self.scopes[-1])
                self.scopes.pop()

    def leave(self, scope, env=None):
        for v in scope.values():
            self.kill((v.id,), env)

    line = 0
    spos = ("?", 0, 0)

    def width(self, lo, hi):
        w = regw(lo, hi)
        if w is None:
            raise self.E(
                "E200",
                f"values too large to be compared ({rng(lo, hi)})",
                self.spos,
                "reduce the operands with clamp or wrap",
            )
        return w

    def stmt(self, s):
        self.line = s.pos[1]
        self.spos = s.pos
        getattr(self, "s_" + s.k)(s)

    def s_block(self, s):
        self.block(s)

    def s_let(self, s):
        t = self.rtype(s.ty) if s.ty else None
        if isinstance(t, TSlice):
            raise self.E(
                "E303", "a slice cannot be kept in a variable", s, "pass the slice directly as a function argument"
            )
        if t is None and s.e.k in ("zero", "none"):
            raise self.E(
                "E110",
                f"the type of `{s.name}` cannot be inferred",
                s,
                f"write: {'var' if s.mut else 'let'} {s.name}: T = {s.e.k}",
            )
        if t and isagg(t) or (t is None and self.is_ctor(s.e)):
            if t is None:
                t = self.is_ctor(s.e)
            p = self.alloca(t)
            self.into(s.e, p, t)
            return self.declare(Var(s.name, t, "mem", p, mut=s.mut), s)
        v = self.expr_as(s.e, t) if t else self.expr(s.e)
        if isinstance(v.t, (TVoid, TNever)):
            raise self.E("E110", "this expression returns no value", s)
        if isinstance(v.t, TSlice):
            raise self.E(
                "E303",
                "a slice cannot be kept in a variable",
                s,
                "pass the slice directly as a function argument, or copy it into an array",
            )
        if s.name == "_":
            return
        if isagg(v.t):
            p = v.v
            if not v.tmp:
                p = self.alloca(v.t)
                self.memcpy(p, v.v, v.t)
            return self.declare(Var(s.name, v.t, "mem", p, mut=s.mut), s)
        if isinstance(v.t, TInt) and t is None:
            sec = v.t.sec
            t = (
                PRIM["nat"]
                if v.lo >= 0 and v.hi < 1 << 63
                else (
                    PRIM["u64"]
                    if v.lo >= 0 and v.hi < 1 << 64
                    else PRIM["u128"] if v.lo >= 0 else PRIM["i64"] if fits(v.lo, v.hi, 64) else PRIM["i128"]
                )
            )
            if not s.mut:
                t = TInt(v.lo, v.hi) if fits(v.lo, v.hi, 128) else t
            t = TInt(t.lo, t.hi, sec)
            v = self.coerce(v, t, s)
        f = self.vfacts(v) if isinstance(v.t, TInt) else None
        if not s.mut:
            nv = Var(s.name, t or v.t, "val", val=v)
        else:
            vt = t or v.t
            p = self.alloca(vt)
            self.store(v, p, vt)
            nv = Var(s.name, vt, "mem", p, mut=True)
        self.declare(nv, s)
        if f:
            self.learn(self.key(nv.id, (t.lo, t.hi), [(nv.id,)]), v, f)

    def vfacts(self, v):
        """Symbolic bounds of v that still hold."""
        return (list(v.ubs), list(v.lbs)) if v.ep == self.epoch else ([], [])

    def learn(self, k, v, f):
        self.narrow(k, v.lo, v.hi)
        for b, d in f[0]:
            if b != k:
                self.add_dif(k, b, d)
        for b, d in f[1]:
            if b != k:
                self.add_dif(b, k, -d)

    def s_assign(self, s):
        if s.lv.k == "name" and s.lv.name == "_":
            if s.op:
                raise self.E("E010", "`_` has no value", s)
            self.expr(s.e)
            return
        t = self.ptype(s.lv)
        if isagg(t):
            if s.op:
                raise self.E("E110", f"operator {s.op}= cannot be applied to {show(t)}", s)
            if s.e.k in ("zero",) or (s.e.k == "none"):
                p = self.place(s.lv, True)
                self.into(s.e, p.ptr, t)
                self.kill(p.path)
                return
            v = self.expr_as(s.e, t)
            p = self.place(s.lv, True)
            self.memcpy(p.ptr, v.v, t)
            self.kill(p.path)
            return
        if s.op:
            cur = N("binv", s.pos, op=s.op, lv=s.lv, b=s.e)
            v = self.coerce(self.binv(cur, t), t, s)
        else:
            v = self.expr_as(s.e, t)
        p = self.place(s.lv, True)
        self.store(v, p.ptr, t, p.var.atomic)
        if isinstance(t, TInt) and p.key and not p.var.atomic:
            ub, lb = self.vfacts(v)
            k = p.key
            for x, d in list(ub):
                if x == k:
                    ub += [(b, w + d) for b, w in self.env.dif.get(k, {}).items()]
            for x, d in list(lb):
                if x == k:
                    lb += [(a, d - m[k]) for a, m in self.env.dif.items() if k in m]
            self.kill(p.path)
            ok = lambda b: b != k and not any(overlap(q, p.path) for q in self.kdeps[b])
            if not any(overlap(q, p.path) for q in self.kdeps[k][1:]):
                self.learn(k, v, ([x for x in ub if ok(x[0])], [x for x in lb if ok(x[0])]))
        else:
            self.kill(p.path)

    def binv(self, n, t):
        a = self.load(self.place(n.lv))
        return self.arith(n.op, a, self.expr(n.b, t), n)

    def s_expr(self, s):
        v = self.expr(s.e)
        if s.e.k in ("if", "match", "else"):
            return
        if not isinstance(v.t, (TVoid, TNever)):
            raise self.E("E120", f"result of type {show(v.t)} ignored", s, "write `_ = ...` to ignore it on purpose")

    def s_prove(self, s):
        fs = self.fs
        self.fs = FS()
        self.start("p")
        env = self.env.copy()
        a = self.lab()
        b = self.lab()
        _, f = self.cond(s.e, a, b, prove=True)
        self.fs = fs
        self.env = env
        if f is not None:
            raise self.E(
                "E210", "property not proven", s, "add the missing condition with if, or use a more precise type"
            )

    def s_if(self, s):
        self.if_expr(s, None, False)

    def s_match(self, s):
        self.match_expr(s, None, False)

    def s_return(self, s):
        r = self.ret
        if isinstance(r, TNever):
            raise self.E("E401", "a never function does not return", s)
        if s.e is None:
            if not isinstance(r, TVoid):
                raise self.E("E110", f"value of type {show(r)} expected", s)
            self.term("ret void")
        elif isinstance(r, TVoid):
            raise self.E("E110", "this function declares no return type", s, "add -> T after the parameters")
        elif isagg(r):
            self.into(s.e, "%ret", r)
            self.term("ret void")
        else:
            v = self.expr_as(s.e, r)
            if isinstance(r, TStr):
                x = self.op(f"insertvalue {{ ptr, i64 }} poison, ptr {v.v}, 0")
                x = self.op(f"insertvalue {{ ptr, i64 }} {x}, i64 {self.lenv(v)}, 1")
                self.term(f"ret {{ ptr, i64 }} {x}")
            else:
                self.term(f"ret {self.rty(r)} {self.cast(v, regw(r.lo, r.hi)) if isinstance(r, TInt) else v.v}")
        self.env = None

    def s_break(self, s):
        self.jump(s, 0)

    def s_continue(self, s):
        self.jump(s, 1)

    def jump(self, s, i):
        if not self.loops:
            raise self.E("E010", f"{s.k} outside a loop", s)
        l = self.loops[-1]
        l[2 + i].append(self.env.copy())
        self.br(l[i])
        self.env = None

    # -- loops: invariants found by fixed point (Houdini's algorithm)
    def fix(self, body):
        cand = self.env.copy()
        for it in range(8):
            fs, sc, lp = self.fs, [dict(s) for s in self.scopes], self.loops
            self.fs = FS()
            self.start("dry")
            self.dry += 1
            try:
                back = body(cand.copy())
            finally:
                self.fs, self.scopes, self.loops = fs, sc, lp
                self.dry -= 1
            if back is None:
                break
            new = self.weaken(cand, back, it == 0)
            if new == cand:
                break
            cand = new
        else:
            cand = Env()
        return cand

    def s_while(self, s):
        head, bd, ex = self.lab("while"), self.lab("do"), self.lab("end")
        self.br(head)
        res = [None]

        def body(env):
            self.env = env
            self.start(head)
            lp = [ex, head, [], []]
            t, f = self.cond(s.c, bd, ex)
            self.start(bd)
            self.env = t
            self.loops = self.loops + [lp]
            if t is not None:
                self.block(s.body)
            else:
                self.fs.cur = None
            if self.env is not None:
                lp[3].append(self.env)
                self.br(head)
            self.loops = self.loops[:-1]
            res[0] = f
            for e in lp[2]:
                res[0] = self.join(res[0], e)
            b = None
            for e in lp[3]:
                b = self.join(b, e)
            return b

        e0 = self.env.copy()
        fs = self.fs
        self.fs = FS()
        self.start("x")
        self.dry += 1
        try:
            t, _ = self.cond(s.c, "x", "y")
            for a, m in (t.dif.items() if t is not None else ()):  # `a < b` in the condition: try a <= b
                for b, w in m.items():
                    if b not in e0.dif.get(a, {}) and self.dist(a, b, e0) <= w + 1:
                        e0.dif.setdefault(a, {})[b] = w + 1
        except (BorneError, Poison):
            pass
        finally:
            self.fs = fs
            self.dry -= 1
            self.env = e0
        c = self.fix(body)
        self.step(self.NOEND, s, "while loop")
        keep, self.times = self.times, self.NOEND
        body(c)
        self.times = keep
        self.env = res[0]
        if self.env is not None:
            self.start(ex)

    def s_for(self, s):
        head, bd, nx, ex = self.lab("for"), self.lab("do"), self.lab("next"), self.lab("end")
        elem = None
        if s.hi is None:  # for x in array
            pl = self.place(s.e) if self.is_place(s.e) and s.e.k != "slice" else None
            if pl is None or not isinstance(pl.t, (TArr, TSlice, TStr)):
                v = self.expr(s.e)
                if not isinstance(v.t, (TStr, TArr, TSlice)):
                    raise self.E("E110", f"for iterates over a range a..b, an array or a text, not {show(v.t)}", s)
                pl = Place(v.t, v.v, None, None, None, False, v.len)
            lo = self.cst(0)
            hi = self.plen(pl)
            step = 1
            elem = pl
            iname, ename = s.b and s.a, s.b or s.a
        else:
            if s.b:
                raise self.E("E010", "a range provides only one variable", s)
            lo, hi = self.expr(s.e), self.expr(s.hi)
            step = self.cint(s.step) if s.step else 1
            for v in (lo, hi):
                if not isinstance(v.t, TInt):
                    raise self.E("E110", f"integer bound expected, found {show(v.t)}", s)
                self.nosec(v, "a number of turns")
            if step < 1:
                raise self.E("E110", "step must be positive", s, "use `for i in reversed a..b` to count down")
            if s.inc:
                hi = self.arith("+", hi, self.cst(1), s)
            iname, ename = s.a, None
        if s.rev and step != 1:
            raise self.E("E010", "reversed and step cannot be combined", s)
        top = max(hi.hi + step - 1, lo.hi)
        if not fits(min(lo.lo, hi.lo), max(top, hi.hi), 64):
            raise self.E("E200", "loop bounds too large", s)
        f_lo, f_hi = self.vfacts(lo), self.vfacts(hi)
        g1 = self.key(f"#lo{self.n}", (lo.lo, lo.hi), [])
        g2 = self.key(f"#hi{self.n}", (hi.lo, hi.hi), [])
        self.n += 1
        self.learn(g1, lo, f_lo)
        self.learn(g2, hi, f_hi)
        cv = self.op("alloca i64, align 8")
        self.fs.cur[1].pop()
        self.fs.allocas.append(f"{cv} = alloca i64, align 8")
        lov, hiv = self.cast(lo, 64), self.cast(hi, 64)
        self.emit(f"store i64 {hiv if s.rev else lov}, ptr {cv}")
        sg = "s" if min(lo.lo, hi.lo) < 0 else "u"
        res = [None]
        ilo, ihi = lo.lo, max(hi.hi - 1, lo.lo)
        self.br(head)

        def body(env):
            self.env = env
            self.start(head)
            lp = [ex, nx, [], []]
            c = self.op(f"load i64, ptr {cv}")
            t = self.op(f"icmp {sg}{'gt' if s.rev else 'lt'} i64 {c}, {lov if s.rev else hiv}")
            self.emit(f"br i1 {t}, label %{bd}, label %{ex}")
            self.fs.cur = None
            f = env.copy()
            self.start(bd)
            self.scopes.append({})
            self.loops = self.loops + [lp]
            i = c
            if s.rev:
                i = self.op(f"sub nsw i64 {c}, 1")
                self.emit(f"store i64 {i}, ptr {cv}")
            iv = V(TInt(ilo, ihi), i, 64, ilo, ihi)
            if iname:
                nm = self.declare(Var(iname, TInt(ilo, ihi), "val", val=iv), s).id
                self.key(nm, (ilo, ihi), [(nm,)])
                self.add_dif(nm, g2, -1)
                self.add_dif(g1, nm, 0)
            if ename and ename != "_":
                p = self.elem(elem, iv, None)
                if isagg(p.t):
                    q = self.alloca(p.t)
                    self.memcpy(q, p.ptr, p.t)
                    self.declare(Var(ename, p.t, "mem", q), s)
                else:
                    v = self.load(p)
                    self.declare(Var(ename, p.t, "val", val=v), s)
            if ihi < ilo:
                pass
            self.block(s.body)
            if self.env is not None:
                lp[3].append(self.env)
                self.br(nx)
            self.loops = self.loops[:-1]
            b = None
            for e in lp[3]:
                b = self.join(b, e)
            self.start(nx)
            if not s.rev:
                c2 = self.op(f"load i64, ptr {cv}")
                fl = "nsw" if fits(ilo, top, 64) and top < 1 << 63 else "nuw"
                c3 = self.op(f"add {fl}{' nuw' if ilo >= 0 and fl == 'nsw' else ''} i64 {c2}, {step}")
                self.emit(f"store i64 {c3}, ptr {cv}")
            self.br(head)
            if b is not None:
                self.leave(self.scopes[-1], b)
            self.scopes.pop()
            res[0] = f
            for e in lp[2]:
                res[0] = self.join(res[0], e)
            return b

        turns = max(min(hi.hi - lo.lo, self.dist(g2, g1)) + step - 1, 0) // step
        c = self.fix(body)
        self.step(turns, s, "loop without a useful limit")
        keep, self.times = self.times, min(self.times * turns, self.NOEND)
        body(c)
        self.times = keep
        self.env = res[0]
        self.start(ex)

    # ------------------------------------------------------------ conditions
    def cond(self, n, lt, lf, prove=False):
        """Emits the branch; returns (facts if true, facts if false), None = impossible."""
        if n.k == "not":
            t, f = self.cond(n.e, lf, lt, prove)
            return f, t
        if n.k in ("and", "or") and not prove:
            r = self.speculate(n)
            if r is not None:
                fs, self.fs = self.fs, FS()
                self.start("x")
                self.nospec = True
                self.dry += 1
                try:
                    t, f = self.cond(n, "x", "y")
                finally:
                    self.fs = fs
                    self.nospec = False
                    self.dry -= 1
                self.emit(f"br i1 {r}, label %{lt}, label %{lf}")
                self.fs.cur = None
                return t, f
        if n.k in ("and", "or"):
            mid = self.lab()
            self.sure = None
            if n.k == "and":
                t1, f1 = self.cond(n.a, mid, lf, prove)
                go = t1
            else:
                t1, f1 = self.cond(n.a, lt, mid, prove)
                go = f1
            if n.a.k == "cmp" and self.sure is (n.k == "or"):
                go = None  # the outcome of a is already known
            self.start(mid)
            self.env = go
            if go is None:
                self.env = (t1 or f1 or Env()).copy()
                dead = True
            else:
                dead = False
            if dead:  # b is never evaluated: only its type errors matter
                fs, self.fs = self.fs, FS()
                self.start("x")
                self.dry += 1
                try:
                    self.cond(n.b, "x", "y", prove)
                except BorneError as e:
                    if not e.code.startswith("E2"):
                        raise
                finally:
                    self.fs = fs
                    self.dry -= 1
                if self.verify:
                    self.used_intr.add("declare void @bn_trap(i64)")
                    self.emit(f"call void @bn_trap(i64 {self.line})")
                self.term("unreachable")
                t2 = f2 = None
            else:
                t2, f2 = self.cond(n.b, lt, lf, prove)
            return (t2, self.join(f1, f2)) if n.k == "and" else (self.join(t1, t2), f2)
        if n.k == "bool":
            self.br(lt if n.v else lf)
            e = self.env
            return (e, None) if n.v else (None, e)
        if n.k == "cmp":
            a, b = self.cmp_args(n)
            if isinstance(a.t, TInt):
                op = n.op
                st = self.sure = self.decide(op, a, b)
                r = self.icmp(op, a, b)
                if self.verify or st is None:
                    self.emit(f"br i1 {r}, label %{lt}, label %{lf}")
                    self.fs.cur = None
                else:
                    self.br(lt if st else lf)
                e0 = self.env
                fa, fb = self.vfacts(a), self.vfacts(b)
                ts = []
                for o in (op, NEG[op]):
                    self.env = e0.copy()
                    self.assume(o, a, fa, b, fb)
                    ts.append(self.env)
                if prove:
                    return (ts[0], None) if st is True else (ts[0], ts[1])
                return ts[0], ts[1]
            r = self.cmpv(n, a, b)
        else:
            v = self.expr(n, BOOL)
            if not isinstance(v.t, TBool):
                raise self.E(
                    "E110",
                    f"bool condition expected, found {show(v.t)}",
                    n,
                    "compare explicitly: x != 0" if isinstance(v.t, TInt) else None,
                )
            r = v.v
        self.emit(f"br i1 {r}, label %{lt}, label %{lf}")
        self.fs.cur = None
        return self.env, self.env.copy()

    nospec = False
    PURE = {"and", "or", "not", "cmp", "bool", "name", "field", "index", "int", "float", "bin", "neg"}

    def speculate(self, n):
        """`a and b` without a branch: allowed because all of it is pure and proven without the help of a."""
        if self.nospec or self.verify or self.fs.cur is None:
            return None
        c = [0]
        ok = [True]

        def vis(x):
            c[0] += 1
            if (
                x.k not in self.PURE
                or (x.k == "bin" and x.op in "/%")
                or (x.k == "name" and x.name in self.globals and self.globals[x.name].atomic)
            ):
                ok[0] = False

        walk(n, vis)
        if not ok[0] or c[0] > 40:
            return None
        b, l, fail, env, ep = self.fs.cur, len(self.fs.cur[1]), self.fail, self.env.copy(), self.epoch
        self.fail = None
        self.dry += 1
        self.nospec = True

        def go(x):
            if x.k in ("and", "or"):
                p, q = go(x.a), go(x.b)
                return self.op(f"{x.k} i1 {p}, {q}")
            if x.k == "not":
                return self.op(f"xor i1 {go(x.e)}, true")
            v = self.expr(x, BOOL)
            if not isinstance(v.t, TBool):
                raise Poison()
            return v.v

        try:
            r = go(n)
        except (BorneError, Poison):
            r = None
        finally:
            self.fail = fail
            self.dry -= 1
            self.nospec = False
            self.env = env
            self.epoch = ep
        if r is None or self.fs.cur is not b:
            if self.fs.cur is not b:
                raise AssertionError("speculation")
            del b[1][l:]
            return None
        return r

    def cmp_args(self, n):
        a, b = n.a, n.b
        if a.k in ("int", "none", "zero"):
            vb = self.expr(b)
            va = self.expr(a, vb.t)
        else:
            va = self.expr(a)
            vb = self.expr(b, va.t)
        return va, vb

    def le(self, a, b, d):
        """Is a <= b + d proven?"""
        if self.tight(a)[1] <= self.tight(b)[0] + d:
            return True
        ua, lb = self.vfacts(a)[0], self.vfacts(b)[1]
        return any(self.dist(k1, k2) + d1 <= d2 + d for k1, d1 in ua for k2, d2 in lb)

    def tight(self, v):
        lo, hi = v.lo, v.hi
        if v.ep == self.epoch and self.env is not None:
            for k, d in v.ubs:
                hi = min(hi, self.khi(k) + d)
            for k, d in v.lbs:
                lo = max(lo, self.klo(k) + d)
            if lo > hi:
                return v.lo, v.hi
        return lo, hi

    def decide(self, op, a, b):
        if op in (">", ">="):
            a, b, op = b, a, FLIP[op]
        if op == "<":
            return True if self.le(a, b, -1) else False if self.le(b, a, 0) else None
        if op == "<=":
            return True if self.le(a, b, 0) else False if self.le(b, a, -1) else None
        eq = (
            True if self.le(a, b, 0) and self.le(b, a, 0) else False if self.le(a, b, -1) or self.le(b, a, -1) else None
        )
        return eq if op == "==" else (None if eq is None else not eq)

    def assume(self, op, a, fa, b, fb):
        if op in (">", ">="):
            a, fa, b, fb, op = b, fb, a, fa, FLIP[op]

        def le(x, fx, y, fy, d):  # x <= y + d
            for k1, d1 in fx[1]:
                self.narrow(k1, -1 << 200, self.tight(y)[1] + d - d1)
                for k2, d2 in fy[0]:
                    self.add_dif(k1, k2, d2 + d - d1)
            for k2, d2 in fy[0]:
                self.narrow(k2, self.tight(x)[0] - d - d2, 1 << 200)

        if op == "<":
            le(a, fa, b, fb, -1)
        elif op == "<=":
            le(a, fa, b, fb, 0)
        elif op == "==":
            le(a, fa, b, fb, 0)
            le(b, fb, a, fa, 0)
        else:
            for x, fx, y in ((a, fa, b), (b, fb, a)):
                if y.lo == y.hi:
                    for k, d in fx[0]:
                        if (k, d) in fx[1]:
                            l, h = self.klo(k), self.khi(k)
                            c = y.lo - d
                            if c == l:
                                self.narrow(k, l + 1, h)
                            elif c == h:
                                self.narrow(k, l, h - 1)

    def nosec(self, v, what):
        if isinstance(v.t, TInt) and v.t.sec:
            raise self.E(
                "E510",
                f"{what} depends on secret data: its duration would reveal it",
                self.spos,
                "compute without branching (masks), or declassify explicitly with reveal(x)",
            )

    def icmp(self, op, a, b):
        self.nosec(a, "a comparison")
        self.nosec(b, "a comparison")
        lo, hi = min(a.lo, b.lo), max(a.hi, b.hi)
        w = self.width(lo, hi)
        for x in (a, b):
            if not x.const:
                w = max(w, x.w)
        sg = "u" if lo >= 0 else "s"
        o = {"==": "eq", "!=": "ne", "<": sg + "lt", "<=": sg + "le", ">": sg + "gt", ">=": sg + "ge"}[op]
        return self.op(f"icmp {o} i{w} {self.cast(a, w)}, {self.cast(b, w)}")

    def cmpv(self, n, a, b):
        t, op = a.t, n.op
        eqs = op in ("==", "!=")
        if isinstance(t, TInt) and isinstance(b.t, TInt):
            return self.icmp(op, a, b)
        if isinstance(t, TFloat) and t == b.t:
            o = {"==": "oeq", "!=": "une", "<": "olt", "<=": "ole", ">": "ogt", ">=": "oge"}[op]
            return self.op(f"fcmp {o} {self.mty(t)} {a.v}, {b.v}")
        if eqs and isinstance(t, TBool) and t == b.t:
            return self.op(f"icmp {'eq' if op == '==' else 'ne'} i1 {a.v}, {b.v}")
        if eqs and isinstance(t, TEnum) and t is b.t:
            if t.simple:
                return self.op(f"icmp {'eq' if op == '==' else 'ne'} i32 {a.v}, {b.v}")
            raise self.E("E110", f"{show(t)} carries data: use match", n)
        if eqs and self.isbytes(t) and self.isbytes(b.t):
            r = self.streq(a, b)
            return r if op == "==" else self.op(f"xor i1 {r}, true")
        if eqs and isinstance(t, TOpt) and n.b.k == "none":
            s, _ = size_align(t.t)
            p = self.op(f"getelementptr inbounds i8, ptr {a.v}, i64 {s}")
            x = self.op(f"load i8, ptr {p}")
            return self.op(f"icmp {'eq' if op == '==' else 'ne'} i8 {x}, 0")
        raise self.E(
            "E110",
            f"cannot compare {op} between {show(t)} and {show(b.t)}",
            n,
            "convert with f64(x) or int(x)" if TFloat in (type(t), type(b.t)) else None,
        )

    def isbytes(self, t):
        return isinstance(t, TStr) or (isinstance(t, TSlice) and t.t == PRIM["u8"])

    def streq(self, a, b):
        most = lambda v: v.len.hi if isinstance(v.len, V) else 1 << 40
        self.step(min(most(a), most(b)), getattr(self, "f", None), "text comparison without a limit")
        if "bytes_equal" not in self.fns:
            raise BorneError("E100", "bytes_equal is missing (std/core.bn)", ("?", 0, 0))
        return self.op(f"call i1 @bytes_equal(ptr {a.v}, i64 {self.lenv(a)}, ptr {b.v}, i64 {self.lenv(b)})")

    def lenv(self, v):
        return v.len if isinstance(v.len, str) else self.cast(v.len, 64)

    # ------------------------------------------------------------ memory
    def memcpy(self, d, s, t):
        self.used_intr.add("declare void @llvm.memcpy.p0.p0.i64(ptr noalias writeonly, ptr noalias readonly, i64, i1)")
        sz, a = size_align(t)
        self.emit(f"call void @llvm.memcpy.p0.p0.i64(ptr align {a} {d}, ptr align {a} {s}, i64 {sz}, i1 false)")

    def range_md(self, w, lo, hi):
        hi1 = hi + 1
        if hi1 - lo >= 1 << w:
            return ""
        sg = lambda x: x - (1 << w) if x >= 1 << (w - 1) else x
        k = f"!{{i{w} {sg(lo % (1 << w))}, i{w} {sg(hi1 % (1 << w))}}}"
        if k not in self.meta:
            self.meta[k] = f"!{len(self.meta) + 10}"
        return f", !range {self.meta[k]}"

    def load(self, p):
        t = p.t
        at = p.var is not None and p.var.atomic
        if isinstance(t, TInt):
            w = membits(t)
            rw = regw(t.lo, t.hi)
            md = "" if at else self.range_md(w, t.lo, t.hi)
            x = self.op(f"load {'atomic ' if at else ''}i{w}, ptr {p.ptr}{' seq_cst' if at else ''}, align {w//8}{md}")
            if w < rw:
                x = self.op(f"{'sext' if t.lo < 0 else 'zext'} i{w} {x} to i{rw}")
            lo, hi, l = t.lo, t.hi, ()
            if p.key and not at:
                lo, hi = max(lo, self.klo(p.key)), min(hi, self.khi(p.key))
                l = ((p.key, 0),)
                if lo > hi:
                    lo, hi = t.lo, t.hi
            return V(TInt(lo, hi, t.sec), x, rw, lo, hi, l, l, self.epoch)
        if isinstance(t, TBool):
            x = self.op(
                f"load {'atomic ' if at else ''}i8, ptr {p.ptr}{' seq_cst' if at else ''}, align 1{'' if at else self.range_md(8, 0, 1)}"
            )
            return V(t, self.op(f"trunc i8 {x} to i1"))
        if isinstance(t, TEnum) and t.simple:
            x = self.op(f"load i8, ptr {p.ptr}{self.range_md(8, 0, len(t.variants) - 1)}")
            return V(t, self.op(f"zext i8 {x} to i32"))
        if isinstance(t, TStr):
            a = self.op(f"load ptr, ptr {p.ptr}, align 8")
            q = self.op(f"getelementptr inbounds i8, ptr {p.ptr}, i64 8")
            l = self.op(f"load i64, ptr {q}, align 8{self.range_md(64, 0, MAXLEN)}")
            return V(STR, a, len=self.slen(l, p.key and f"len({p.key})", p.path))
        if isagg(t):
            return V(t, p.ptr)
        return V(t, self.op(f"load {self.mty(t)}, ptr {p.ptr}, align {size_align(t)[1]}"))

    def slen(self, l, k, path):
        if k:
            if k not in self.kty:
                self.key(k, (0, MAXLEN), [] if path == () else self.kdeps.get(k[4:-1]) or [path])
            f = ((k, 0),)
            return V(TInt(0, MAXLEN), l, 64, self.klo(k), self.khi(k), f, f, self.epoch)
        return V(TInt(0, MAXLEN), l, 64, 0, MAXLEN)

    def store(self, v, ptr, t, at=False):
        if isagg(t):
            return self.memcpy(ptr, v.v, t)
        if isinstance(t, TStr):
            self.emit(f"store ptr {v.v}, ptr {ptr}, align 8")
            q = self.op(f"getelementptr inbounds i8, ptr {ptr}, i64 8")
            return self.emit(f"store i64 {self.lenv(v)}, ptr {q}, align 8")
        a = size_align(t)[1]
        if isinstance(t, TInt):
            w = membits(t)
            x = self.cast(v, w)
        elif isinstance(t, TBool):
            w = 8
            x = self.op(f"zext i1 {v.v} to i8")
        elif isinstance(t, TEnum):
            w = 8
            x = self.op(f"trunc i32 {v.v} to i8")
        else:
            return self.emit(f"store {self.mty(t)} {v.v}, ptr {ptr}, align {a}")
        self.emit(f"store {'atomic ' if at else ''}i{w} {x}, ptr {ptr}{' seq_cst' if at else ''}, align {a}")

    def cst(self, c, t=None):
        return V(t or TInt(c, c), str(c), regw(c, c) or 128, c, c)

    def cast(self, v, w):
        if v.const:
            c = v.lo
            if w < 128 and not fits(c, c, w):
                c %= 1 << w
            return str(c)
        if v.w == w:
            return v.v
        if v.w > w:
            return self.op(f"trunc i{v.w} {v.v} to i{w}")
        return self.op(f"{'sext' if v.lo < 0 else 'zext'} i{v.w} {v.v} to i{w}")

    # ------------------------------------------------------------ places
    def is_place(self, n):
        while n.k in ("field", "index", "slice"):
            n = n.e
        if n.k != "name" or (n.name in self.types and not self.islocal(n.name)):
            return False
        try:
            v = self.lookup(n.name, n)
        except BorneError:
            return True
        return isinstance(v, Var) and v.kind == "mem"

    def ptype(self, n):
        fs, fail, ep = self.fs, self.fail, self.epoch
        self.fs = FS()
        self.start("x")
        env = self.env.copy()
        self.dry += 1
        self.fail = ("x", [])
        try:
            r = n
            while r.k in ("field", "index"):
                r = r.e
            if r.k == "name":
                v = self.lookup(r.name, r)
                if not isinstance(v, Var):
                    raise self.E("E301", f"`{r.name}` is a constant", n)
                if v.kind == "val":
                    raise self.E(
                        "E301", f"`{r.name}` cannot be modified", n, f"declare `var {r.name}` instead of `let {r.name}`"
                    )
            if not self.is_place(n):
                raise self.E("E301", "this expression cannot be modified", n)
            return self.place(n).t
        finally:
            self.fs, self.fail, self.env, self.epoch = fs, fail, env, ep
            self.dry -= 1

    def place(self, n, write=False):
        p = self.place0(n)
        if write and not p.mut:
            nm = p.var.name if p.var else "?"
            raise self.E("E301", f"`{nm}` cannot be modified", n, f"declare `var {nm}`, or `mut {nm}` as a parameter")
        return p

    def place0(self, n):
        if n.k == "name":
            v = self.lookup(n.name, n)
            if not isinstance(v, Var):
                raise self.E("E301", f"`{n.name}` is a constant", n)
            if v.kind == "val":
                return Place(v.t, None, (v.id,), v.id, v, False, None)
            k = None if v.atomic else v.id
            if k and isinstance(v.t, TInt) and k not in self.kty:
                self.key(k, (v.t.lo, v.t.hi), [(v.id,)])
            return Place(v.t, v.ptr, (v.id,), k, v, v.mut, v.len)
        if n.k == "field":
            b = self.base(n.e)
            t = b.t
            if not isinstance(t, TStruct):
                raise self.E(
                    "E110",
                    f"{show(t)} has no field `{n.name}`",
                    n,
                    (
                        "use match"
                        if isinstance(t, TEnum)
                        else "unwrap with if let or else" if isinstance(t, TOpt) else None
                    ),
                )
            for fn, ft, off in t.fields:
                if fn == n.name:
                    p = b.ptr if off == 0 else self.op(f"getelementptr inbounds i8, ptr {b.ptr}, i64 {off}")
                    path = b.path and b.path + ("." + fn,)
                    k = b.key and f"{b.key}.{fn}"
                    if k and isinstance(ft, TInt) and k not in self.kty:
                        self.key(k, (ft.lo, ft.hi), [path])
                    elif k:
                        self.kdeps.setdefault(k, [path] + self.kdeps.get(b.key, [])[1:])
                    if k and isinstance(ft, TInt):
                        self.kdeps[k] = [path] + self.kdeps.get(b.key, [None])[1:]
                    return Place(ft, p, path, k, b.var, b.mut)
            raise self.E("E100", f"{t.name} has no field `{n.name}`", n, self.near(n.name, [f[0] for f in t.fields]))
        if n.k == "index":
            b = self.base(n.e)
            if not isinstance(b.t, (TArr, TSlice, TStr)):
                raise self.E("E110", f"{show(b.t)} cannot be indexed", n)
            i = self.expr(n.i)
            if not isinstance(i.t, TInt):
                raise self.E("E110", f"integer index expected, found {show(i.t)}", n)
            self.nosec(i, "a memory address")
            ln = self.plen(b)
            self.check_index(i, ln, n, b)
            return self.elem(b, i, n)
        raise self.E("E301", "memory place expected", n)

    def base(self, n):
        if self.is_place(n) and n.k != "slice":
            p = self.place0(n)
            if isinstance(p.t, TStr):
                v = self.load(p)
                return Place(STR, v.v, p.path, p.key, p.var, False, v.len)
            return p
        v = self.expr(n)
        key = None
        if n.k == "name" and v.t is STR:
            x = self.lookup(n.name, n)
            key = x.id if isinstance(x, Var) else None
        return Place(v.t, v.v, (key,) if key else None, key, None, False, v.len)

    def plen(self, p):
        if isinstance(p.t, TArr):
            return self.cst(p.t.n)
        if isinstance(p.len, V):
            return p.len
        if p.len is None:
            return self.load(p).len
        return self.slen(p.len, p.key and f"len({p.key})", () if isinstance(p.t, TSlice) else p.path)

    def elem(self, b, i, n):
        et = b.t.t if not isinstance(b.t, TStr) else PRIM["u8"]
        ptr = self.op(f"getelementptr inbounds {self.mty(et)}, ptr {b.ptr}, i64 {self.cast(i, 64)}")
        path = key = None
        if b.path:
            c = i.lo if i.const else None
            lk = i.ubs[0] if i.ep == self.epoch and i.ubs and i.ubs[0] in i.lbs else None
            path = b.path + ((str(c) if i.const else lk or f"?{ptr}", *((i.lo, i.hi))),)
            if b.key and (i.const or lk):
                key = f"{b.key}[{c if i.const else f'{lk[0]}+{lk[1]}'}]"
                deps = [path] + self.kdeps.get(b.key, [None])[1:] + ([] if i.const else self.kdeps[lk[0]])
                path = b.path + ((f"{c}" if i.const else f"{lk}", None, None) if not i.const else (f"{c}", c, c),)
                deps[0] = path
                self.kdeps[key] = deps
                if isinstance(et, TInt):
                    self.kty.setdefault(key, (et.lo, et.hi))
        return Place(et, ptr, path, key, b.var, b.mut)

    def trapif(self, bad):
        self.used_intr.add("declare void @llvm.trap()")
        t, o = self.lab("trap"), self.lab("ok")
        self.emit(f"br i1 {bad}, label %{t}, label %{o}")
        self.fs.cur = None
        self.start(t)
        if self.freestanding:
            self.emit(f'call void asm sideeffect "ud2", "{{ax}}"(i64 {self.line})')
        else:
            self.used_intr.add("declare void @bn_trap(i64)")
            self.emit(f"call void @bn_trap(i64 {self.line})")
        self.term("unreachable")
        self.start(o)

    def guard(self, ok):
        """A run-time check the program asked for with `else` or `if let`."""
        self.count("runtime checks")
        o = self.lab("ok")
        self.fail[1].append(self.env.copy())
        self.emit(f"br i1 {ok}, label %{o}, label %{self.fail[0]}")
        self.fs.cur = None
        self.start(o)

    def check_index(self, i, ln, n, b=None, le=False, what="index"):
        d = 0 if le else -1
        lo = self.tight(i)[0]
        okl, okh = lo >= 0, self.le(i, ln, d)
        if okl and okh:
            self.count("slice" if le else "index")
            if self.verify:
                self.trapif(self.op(f"icmp {'ugt' if le else 'uge'} i128 {self.cast(i, 128)}, {self.cast(ln, 128)}"))
            return
        if self.fail:
            fi, fl = self.vfacts(i), self.vfacts(ln)
            w = 128 if i.hi >= 1 << 63 and i.lo < 0 else 64
            self.guard(self.op(f"icmp {'ule' if le else 'ult'} i{w} {self.cast(i, w)}, {self.cast(ln, w)}"))
            z = self.cst(0)
            self.assume(">=", i, fi, z, ((), ()))
            self.assume("<=" if le else "<", i, fi, ln, fl)
            return
        l, h = self.tight(i)
        nm = src(n.e) if hasattr(n, "e") else "t"
        ix = src(n.i) if n.k == "index" and hasattr(n, "i") else "i"
        lens = str(ln.lo) if ln.const else f"{nm}.len"
        why = f"{ix} is {rng(l, h)}, but the length is {lens}"
        raise self.E(
            "E201",
            f"{what} not proven: {why}",
            n,
            f"`{src(n)} else value`, or `if {'0 <= ' if l < 0 else ''}{ix} < {nm}.len {{ ... }}`",
        )

    # ------------------------------------------------------------ expressions
    def coerce(self, v, t, n):
        if isinstance(t, TInt) and isinstance(v.t, TInt):
            if v.t.sec and not t.sec:
                raise self.E(
                    "E511",
                    "secret data cannot become public here",
                    n,
                    "keep the secret type, or accept the leak with reveal(x)",
                )
            l, h = self.tight(v)
            if l < t.lo or h > t.hi:
                m = f"{t.lo} to {t.hi}"
                raise self.E(
                    "E200",
                    f"possible overflow: the value ranges from {l} to {h}, {show(t)} accepts {m}",
                    n,
                    "choose: clamp(x) to saturate, wrap(x) for modular arithmetic, fit(x) else value to handle the case",
                )
            self.count("overflow")
            if self.verify and not v.const:
                sg = "u" if v.lo >= 0 else "s"
                if v.lo >= 0 and t.lo < 0:
                    bad = "false"
                else:
                    bad = self.op(f"icmp {sg}lt i128 {self.cast(v, 128)}, {t.lo}")
                b2 = self.op(f"icmp {sg}gt i128 {self.cast(v, 128)}, {t.hi}")
                self.trapif(self.op(f"or i1 {bad}, {b2}"))
            x, w = v.v, v.w
            if w == 128 and not v.const:
                w = max(regw(l, h), regw(t.lo, t.hi))
                x = self.cast(v, w)
            return V(t, x, w, l, h, v.ubs, v.lbs, v.ep)
        if v.t == t or v.t is t or isinstance(v.t, TNever):
            return v
        if compat(v.t, t):
            return V(t, v.v, len=v.len, tmp=v.tmp)
        if hassec(v.t) and unsec(v.t) == t:
            raise self.E(
                "E511",
                "secret data cannot become public here",
                n,
                "keep the secret type, or accept the leak with reveal(x)",
            )
        if isinstance(t, TSlice) and self.sub(v.t, t):
            return v
        h = None
        if isinstance(t, TFloat) and isinstance(v.t, (TInt, TFloat)):
            h = f"convert explicitly: {show(t)}(x)"
        elif isinstance(t, TInt) and isinstance(v.t, TFloat):
            h = "convert explicitly: int(x), then clamp/fit"
        elif isinstance(v.t, TOpt):
            h = "unwrap it: `x else value` or `if let y = x { ... }`"
        raise self.E("E110", f"{show(t)} expected, found {show(v.t)}", n, h)

    def sub(self, a, b):
        return isinstance(a, TStr) and unsec(b.t) == PRIM["u8"] or isinstance(a, TSlice) and compat(a, b)

    def is_ctor(self, n):
        if n.k == "call" and n.f.k == "name" and isinstance(self.types.get(n.f.name), TStruct):
            return self.types[n.f.name]
        if n.k == "call" and n.f.k == "field" and n.f.e.k == "name" and isinstance(self.types.get(n.f.e.name), TEnum):
            return self.types[n.f.e.name]
        if (
            n.k == "field"
            and n.e.k == "name"
            and isinstance(self.types.get(n.e.name), TEnum)
            and not self.types[n.e.name].simple
        ):
            return self.types[n.e.name]
        return None

    def expr_as(self, n, t):
        if isagg(t):
            if n.k in ("zero", "none", "array", "repeat") or self.is_ctor(n) or isinstance(t, TOpt):
                p = self.alloca(t)
                self.into(n, p, t)
                return V(t, p, tmp=True)
        return self.coerce(self.expr(n, t), t, n)

    def into(self, n, p, t):
        if n.k == "zero":
            if not zero_ok(t):
                raise self.E("E110", f"zero is not a value of {show(t)}", n)
            self.used_intr.add("declare void @llvm.memset.p0.i64(ptr writeonly, i8, i64, i1)")
            return self.emit(
                f"call void @llvm.memset.p0.i64(ptr align {size_align(t)[1]} {p}, i8 0, i64 {size_align(t)[0]}, i1 false)"
            )

        def at(o):
            return p if o == 0 else self.op(f"getelementptr inbounds i8, ptr {p}, i64 {o}")

        def put(e, o, ft):
            if isagg(ft):
                self.into(e, at(o), ft)
            else:
                v = self.expr_as(e, ft)
                self.store(v, at(o), ft)

        if isinstance(t, TOpt):
            s = size_align(t.t)[0]
            if n.k == "none":
                return self.emit(f"store i8 0, ptr {at(s)}")
            if n.k not in ("if", "match", "else"):
                if isagg(t.t) and (n.k in ("array", "repeat") or self.is_ctor(n)):
                    self.into(n, p, t.t)
                else:
                    v = self.expr(n, t.t)
                    if v.t == t:
                        return self.memcpy(p, v.v, t)
                    if n.k == "call" and isinstance(v.t, TNever):
                        return
                    self.store(self.coerce(v, t.t, n), p, t.t)
                return self.emit(f"store i8 1, ptr {at(s)}")
            v = self.expr(n, t)
            if isinstance(v.t, TNever):
                return
            if v.t != t:
                self.store(self.coerce(v, t.t, n), p, t.t)
                return self.emit(f"store i8 1, ptr {at(s)}")
            return self.memcpy(p, v.v, t)
        if isinstance(t, TArr) and n.k == "array":
            if len(n.es) != t.n:
                raise self.E("E110", f"{len(n.es)} elements instead of {t.n}", n)
            s = size_align(t.t)[0]
            for i, e in enumerate(n.es):
                put(e, i * s, t.t)
            return
        if isinstance(t, TArr) and n.k == "repeat":
            c = self.cint(n.n)
            if c != t.n:
                raise self.E("E110", f"{c} elements instead of {t.n}", n)
            s = size_align(t.t)[0]
            put(n.e, 0, t.t)
            if c > 1:
                l0, l1, l2 = self.fs.cur[0], self.lab("fill"), self.lab("ok")
                self.br(l1)
                self.start(l1)
                i, j = self.tmp(), self.tmp()
                self.emit(f"{i} = phi i64 [ 1, %{l0} ], [ {j}, %{l1} ]")
                q = self.op(f"getelementptr inbounds [{s} x i8], ptr {p}, i64 {i}")
                self.memcpy(q, p, t.t)
                self.emit(f"{j} = add nuw nsw i64 {i}, 1")
                c1 = self.op(f"icmp ult i64 {j}, {c}")
                self.emit(f"br i1 {c1}, label %{l1}, label %{l2}")
                self.fs.cur = None
                self.start(l2)
            return
        ct = self.is_ctor(n)
        if ct is not None and ct is t:
            if isinstance(t, TStruct):
                for (fn, ft, o), a in zip(t.fields, self.match_args(n, [f[0] for f in t.fields], t.name)):
                    put(a[2], o, ft)
                return
            fl = n.f if n.k == "call" else n
            i, fs = self.variant(t, fl.name, n)
            args = self.match_args(n, [f[0] for f in fs], f"{t.name}.{fl.name}") if n.k == "call" else []
            if len(args) != len(fs):
                raise self.E("E110", f"{t.name}.{fl.name} expects {len(fs)} value(s)", n)
            for (fn, ft, o), a in zip(fs, args):
                put(a[2], o, ft)
            return self.emit(f"store i8 {i}, ptr {p}")
        v = self.coerce(self.expr(n, t), t, n)
        if not isinstance(v.t, TNever):
            self.memcpy(p, v.v, t)

    def expr(self, n, want=None):
        return getattr(self, "e_" + n.k)(n, want)

    def e_int(self, n, w):
        if isinstance(w, TFloat):
            return V(w, fconst(float(n.v), w))
        if regw(n.v, n.v) is None:
            raise self.E("E200", "literal too large", n)
        return self.cst(n.v)

    def e_float(self, n, w):
        t = w if isinstance(w, TFloat) else F64
        return V(t, fconst(n.v, t))

    def e_bool(self, n, w):
        return V(BOOL, "true" if n.v else "false")

    def e_str(self, n, w):
        return V(STR, self.strc(n.v), len=self.cst(len(n.v)))

    def e_interp(self, n, w):
        raise self.E(
            "E110", "a text with {…} can only be used in print, write or format", n, 'format(mut text, "…{x}…")'
        )

    def e_none(self, n, w):
        if not isinstance(w, TOpt):
            raise self.E("E110", "none without an expected type ?T", n)
        return self.expr_as(n, w)

    def e_zero(self, n, w):
        if w is None:
            raise self.E("E110", "zero without an expected type", n)
        if isinstance(w, TInt):
            return self.cst(0)
        if isinstance(w, TFloat):
            return V(w, fconst(0.0, w))
        if isinstance(w, TBool):
            return V(BOOL, "false")
        if isinstance(w, TStr):
            return self.e_str(N("str", n.pos, v=b""), w)
        if isinstance(w, TEnum) and w.simple:
            return V(w, "0")
        return self.expr_as(n, w)

    def e_array(self, n, w):
        if isinstance(w, TArr):
            return self.expr_as(n, w)
        raise self.E("E110", "an array literal needs a type", n, "let t: [3]u8 = [1, 2, 3]")

    e_repeat = e_array

    def e_name(self, n, want):
        if n.name in self.fns and not self.islocal(n.name):
            raise self.E("E110", f"`{n.name}` is a function: add ( )", n)
        v = self.lookup(n.name, n)
        if not isinstance(v, Var):
            if type(v) is int:
                if isinstance(want, TFloat):
                    return V(want, fconst(float(v), want))
                return self.cst(v)
            if type(v) is bool:
                return V(BOOL, "true" if v else "false")
            if type(v) is float:
                t = want if isinstance(want, TFloat) else F64
                return V(t, fconst(v, t))
            return V(STR, self.strc(v), len=self.cst(len(v)))
        if v.kind == "val":
            x = v.val
            if isinstance(x.t, TInt):
                k = v.id
                if k not in self.kty:
                    self.key(k, (x.t.lo, x.t.hi), [(k,)])
                lo, hi = self.klo(k), self.khi(k)
                if lo > hi:
                    lo, hi = x.lo, x.hi
                f = ((k, 0),)
                return V(x.t, x.v, x.w, max(lo, x.lo), min(hi, x.hi), f, f, self.epoch)
            if isinstance(x.t, TStr):
                if isinstance(x.len, V) and x.len.const:
                    return V(STR, x.v, len=x.len)
                return V(STR, x.v, len=self.slen(self.lenv(x), f"len({v.id})", (v.id,)))
            return x
        if isinstance(v.t, TSlice):
            return V(v.t, v.ptr, len=self.slen(v.len, f"len({v.id})", ()))
        return self.load(self.place(n))

    def e_field(self, n, want):
        if n.e.k == "name" and isinstance(self.types.get(n.e.name), TEnum):
            t = self.types[n.e.name]
            if not t.simple:
                return self.expr_as(n, t)
            return V(t, str(self.variant(t, n.name, n)[0]))
        if n.name in ("len", "index"):
            b = self.base(n.e)
            if n.name == "len" and isinstance(b.t, (TArr, TSlice, TStr)):
                return self.plen(b)
            if n.name == "index" and isinstance(b.t, TEnum):
                h = len(b.t.variants) - 1
                if b.t.simple:
                    v = self.expr(n.e).v
                else:
                    v = self.op(f"load i8, ptr {b.ptr}")
                    v = self.op(f"zext i8 {v} to i32")
                return V(TInt(0, h), v, 32, 0, h)
        return self.load(self.place(n))

    def e_index(self, n, want):
        return self.load(self.place(n))

    def e_slice(self, n, want):
        b = self.base(n.e)
        if not isinstance(b.t, (TArr, TSlice, TStr)):
            raise self.E("E110", f"{show(b.t)} cannot be sliced", n)
        L = self.plen(b)
        lo = self.expr(n.lo) if n.lo else self.cst(0)
        hi = self.expr(n.hi) if n.hi else L
        if n.inc:
            hi = self.arith("+", hi, self.cst(1), n)
        for x in (lo, hi):
            if not isinstance(x.t, TInt):
                raise self.E("E110", "integer bound expected", n)
            self.nosec(x, "a memory address")
        self.check_index(hi, L, n, b, True, "slice end")
        if not (self.tight(lo)[0] >= 0 and self.le(lo, hi, 0)):
            if self.fail:
                self.check_index(lo, hi, n, b, True)
            else:
                raise self.E(
                    "E203",
                    f"slice not proven: start {rng(*self.tight(lo))}, end {rng(*self.tight(hi))}",
                    n,
                    "check with `if a <= b { ... }`",
                )
        else:
            self.count("slice")
            if self.verify:
                self.trapif(self.op(f"icmp sgt i128 {self.cast(lo, 128)}, {self.cast(hi, 128)}"))
        et = b.t.t if not isinstance(b.t, TStr) else PRIM["u8"]
        ln = self.arith("-", hi, lo, n) if lo.lo or not lo.const else hi
        l2, h2 = self.tight(ln)
        ln = V(ln.t, ln.v, ln.w, max(0, l2), min(MAXLEN, h2), ln.ubs, ln.lbs, ln.ep)
        p = (
            self.op(f"getelementptr inbounds {self.mty(et)}, ptr {b.ptr}, i64 {self.cast(lo, 64)}")
            if not (lo.const and lo.lo == 0)
            else b.ptr
        )
        return V(STR if isinstance(b.t, TStr) else TSlice(et), p, len=ln)

    # -- values coming from several branches
    def merge(self, res, n, want):
        """res: [(V, block, env)]; open blocks, still to be linked."""
        end = self.lab("end")
        self.env = None
        for _, _, e in res:
            self.env = self.join(self.env, e)
        res = [r for r in res if r[2] is not None]
        if not res:
            self.fs.cur = None
            return V(NEVER, "poison")
        t0 = next((r[0].t for r in res if not isinstance(r[0].t, (TNone,))), None)
        if isinstance(want, TOpt) and any(r[0].t == want for r in res):
            t0 = want
        if isinstance(t0, TInt):
            for v, b, e in res:
                if not isinstance(v.t, TInt):
                    raise self.E("E110", f"the branches return {show(t0)} and {show(v.t)}", n)
            lo, hi = min(r[0].lo for r in res), max(r[0].hi for r in res)
            w = regw(lo, hi)
            if w is None:
                raise self.E("E200", "values too large", n)
            w = max([w] + [r[0].w for r in res if not r[0].const])
        if isinstance(t0, TSlice):
            if len(res) > 1:
                raise self.E(
                    "E303",
                    "a slice cannot depend on a choice between two branches",
                    n,
                    "call the function in each branch",
                )
            self.fs.cur = res[0][1]
            return res[0][0]
        phis, lens = [], []
        slot = self.alloca(t0) if isagg(t0) else None
        for v, b, e in res:
            self.fs.cur = b
            if isinstance(t0, TInt):
                x = self.cast(v, w)
            elif isagg(t0):
                if v.t != t0 and isinstance(t0, TOpt):
                    self.store(self.coerce(v, t0.t, n), slot, t0.t)
                    q = self.op(f"getelementptr inbounds i8, ptr {slot}, i64 {size_align(t0.t)[0]}")
                    self.emit(f"store i8 1, ptr {q}")
                else:
                    self.coerce(v, t0, n)
                    self.memcpy(slot, v.v, t0)
                x = slot
            else:
                self.coerce(v, t0, n)
                x = v.v
            if isinstance(t0, TStr):
                lens.append((self.lenv(v), b[0]))
            phis.append((x, b[0]))
            self.br(end)
        self.start(end)
        if isagg(t0):
            return V(t0, slot, tmp=True)
        if isinstance(t0, (TVoid, TNever)):
            return V(t0, "poison")
        ty = f"i{w}" if isinstance(t0, TInt) else "ptr" if isinstance(t0, TStr) else self.rty(t0)
        r = self.op(f"phi {ty} " + ", ".join(f"[ {x}, %{b} ]" for x, b in phis))
        if isinstance(t0, TInt):
            ep = self.epoch
            same = all(v.ep == ep for v, _, _ in res)
            ub = self.common(res, 0) if same else []
            lb = self.common(res, 1) if same else []
            return V(TInt(lo, hi, any(r_[0].t.sec for r_ in res)), r, w, lo, hi, ub, lb, ep)
        if isinstance(t0, TStr):
            l = self.op("phi i64 " + ", ".join(f"[ {x}, %{b} ]" for x, b in lens))
            return V(STR, r, len=self.slen(l, None, None))
        return V(t0, r)

    def common(self, res, side):
        """Symbolic bounds that hold whichever branch is taken."""
        out = None
        for v, _, e in res:
            m = {}
            if v.const:  # a constant is compared with the keys as a number
                m = None
            else:
                for k, d in (v.lbs if side else v.ubs):
                    m[k] = max(m.get(k, d), d) if side else min(m.get(k, d), d)
                    if not side:
                        for b, w in e.dif.get(k, {}).items():
                            m[b] = min(m.get(b, d + w), d + w)
                    else:
                        for a, x in e.dif.items():
                            if k in x:
                                m[a] = max(m.get(a, d - x[k]), d - x[k])
            if out is None:
                out = [(v, m, e)]
            else:
                out.append((v, m, e))
        keys = set().union(*[set(m) for _, m, _ in out if m]) if out else set()
        r = []
        for k in keys:
            ds = []
            for v, m, e in out:
                if m is not None:
                    if k not in m:
                        break
                    ds.append(m[k])
                else:
                    ds.append(v.lo - (self.krng(k, e)[1] if side else self.krng(k, e)[0]))
            else:
                r.append((k, min(ds) if side else max(ds)))
        return sorted(r)[:8]

    def valblock(self, b, want, value):
        """Runs a block; its last expression is its value."""
        if value and b.body and b.body[-1].k in ("expr", "if", "match"):
            self.scopes.append({})
            v = V(NEVER, "poison")
            try:
                if len(b.body) > 1:
                    self.block(N("block", b.pos, body=b.body[:-1]), False)
                l = b.body[-1]
                e = l.e if l.k == "expr" else l
                if self.env is None:
                    return V(NEVER, "poison")
                v = self.expr(e, want)
                if isinstance(want, TInt) and isinstance(v.t, TInt):
                    pass
                if isagg(v.t) and not v.tmp and self.env is not None:
                    q = self.alloca(v.t)
                    self.memcpy(q, v.v, v.t)
                    v = V(v.t, q, tmp=True)
                return v
            finally:
                if self.env is not None:
                    vl, vh = self.tight(v) if isinstance(v.t, TInt) else (0, 0)
                    self.leave(self.scopes[-1])
                    if isinstance(v.t, TInt):
                        v.lo, v.hi = vl, vh
                self.scopes.pop()
        self.block(b)
        if value and self.env is not None:
            raise self.E("E110", "this branch must give a value", b)
        return V(NEVER if self.env is None else VOID, "poison")

    def e_if(self, n, want):
        return self.if_expr(n, want, True)

    def e_match(self, n, want):
        return self.match_expr(n, want, True)

    def if_expr(self, n, want, value):
        a, b = self.lab("then"), self.lab("else")
        res = []
        if value and n.el is None:
            raise self.E("E110", "an if used as a value needs an else", n)
        if n.bind:
            old, self.fail = self.fail, (b, [])
            v = self.unwrap(self.expr(n.c), n.c)
            fl = self.fail[1]
            self.fail = old
            f = None
            for e in fl:
                f = self.join(f, e)
            if not fl:
                self.warn(self.E("W211", "this `if let` always succeeds", n, "use a plain assignment"))
            self.scopes.append({})
            if isagg(v.t):
                q = self.alloca(v.t)
                self.memcpy(q, v.v, v.t)
                self.declare(Var(n.bind, v.t, "mem", q), n)
            else:
                vf = self.vfacts(v) if isinstance(v.t, TInt) else None
                k = self.declare(Var(n.bind, v.t, "val", val=v), n).id
                if vf:
                    self.learn(self.key(k, (v.t.lo, v.t.hi), [(k,)]), v, vf)
            v1 = self.valblock(n.th, want, value)
            if self.env is not None and self.scopes[-1]:
                self.leave(self.scopes[-1])
            self.scopes.pop()
        else:
            t, f = self.cond(n.c, a, b)
            self.start(a)
            self.env = t
            if t is None:
                self.env = f.copy()
                v1 = self.valblock(n.th, want, value)
                t = None
                self.env = None
                self.fs.cur = None
            else:
                v1 = self.valblock(n.th, want, value)
        if self.env is not None:
            res.append((v1, self.fs.cur, self.env))
        self.start(b)
        self.env = f
        if f is None:
            self.fs.cur = None
            v2 = V(NEVER, "poison")
        elif n.el:
            v2 = self.valblock(n.el, want, value)
        else:
            v2 = V(VOID, "poison")
        if self.env is not None:
            res.append((v2, self.fs.cur, self.env))
        if not value:
            res = [(V(VOID, "poison"), b, e) for _, b, e in res]
        return self.merge(res, n, want)

    def e_else(self, n, want):
        l = self.lab("else")
        old, self.fail = self.fail, (l, [])
        try:
            v = self.unwrap(self.expr(n.e, want), n.e)
        finally:
            fl, self.fail = self.fail[1], old
        if not fl:
            self.warn(
                self.E("W211", "this `else` is useless: the operation is already proven safe", n, "remove the else")
            )
            return v
        if isagg(v.t) and not v.tmp:
            q = self.alloca(v.t)
            self.memcpy(q, v.v, v.t)
            v = V(v.t, q, tmp=True)
        res = [(v, self.fs.cur, self.env)] if self.env is not None else []
        f = None
        for e in fl:
            f = self.join(f, e)
        self.start(l)
        self.env = f
        d = self.valblock(n.h, want if want else v.t, n.h.body and n.h.body[-1].k == "expr")
        if self.env is not None:
            if isinstance(d.t, TVoid) and not isinstance(v.t, TVoid):
                raise self.E("E110", "the else block must give a value or leave (return, break, continue)", n)
            res.append((d, self.fs.cur, self.env))
        return self.merge(res, n, want)

    def unwrap(self, v, n):
        if not isinstance(v.t, TOpt):
            return v
        t = v.t.t
        s = size_align(t)[0]
        p = self.op(f"getelementptr inbounds i8, ptr {v.v}, i64 {s}")
        x = self.op(f"load i8, ptr {p}")
        self.guard(self.op(f"icmp ne i8 {x}, 0"))
        r = self.load(Place(t, v.v, None, None, None, False))
        r.tmp = v.tmp
        return r

    def match_expr(self, n, want, value):
        v = self.expr(n.e)
        t = v.t
        res = []
        if isagg(t) and not isinstance(t, TEnum):
            raise self.E("E110", f"cannot match on {show(t)}", n)
        end_seen = False
        covered = set()
        ivs = []
        e0 = self.env
        tag = None
        if isinstance(t, TEnum):
            tag = v.v if t.simple else self.op(f"load i8, ptr {v.v}{self.range_md(8, 0, len(t.variants)-1)}")
        tw = "i32" if isinstance(t, TEnum) and t.simple else "i8"
        for ai, (pats, body, ap) in enumerate(n.arms):
            if end_seen:
                raise self.E("E402", "branch never reached", ap)
            a, nx = self.lab("case"), self.lab("other")
            binds = None
            self.env = e0.copy()
            if pats is None:
                end_seen = True
                self.br(a)
            else:
                rs = []
                for p in pats:
                    if isinstance(t, TEnum):
                        if p.k != "pvar" or p.enum != t.name:
                            raise self.E("E110", f"pattern {t.name}.… expected", p)
                        i, fs = self.variant(t, p.v, p)
                        if i in covered:
                            raise self.E("E402", f"{t.name}.{p.v} is already handled", p)
                        covered.add(i)
                        rs.append(self.op(f"icmp eq {tw} {tag}, {i}"))
                        if p.binds is not None:
                            if len(pats) > 1:
                                raise self.E("E110", "a pattern with data must stand alone", p)
                            if len(p.binds) != len(fs):
                                raise self.E("E110", f"{t.name}.{p.v} holds {len(fs)} value(s)", p)
                            binds = list(zip(p.binds, fs))
                    elif isinstance(t, TStr) or isinstance(t, TSlice):
                        if p.k != "pstr":
                            raise self.E("E110", "text pattern expected", p)
                        rs.append(self.streq(v, V(STR, self.strc(p.v), len=self.cst(len(p.v)))))
                    elif isinstance(t, TInt):
                        if p.k != "pint":
                            raise self.E("E110", "integer pattern expected", p)
                        lo = self.cint(p.lo)
                        hi = lo if p.hi is None else self.cint(p.hi) - (0 if p.inc else 1)
                        ivs.append((lo, hi))
                        if lo == hi:
                            rs.append(self.icmp("==", v, self.cst(lo)))
                        else:
                            r1 = self.icmp(">=", v, self.cst(lo))
                            r2 = self.icmp("<=", v, self.cst(hi))
                            rs.append(self.op(f"and i1 {r1}, {r2}"))
                        if len(pats) == 1:
                            fv = self.vfacts(v)
                            self.assume(">=", v, fv, self.cst(lo), ((), ()))
                            self.assume("<=", v, fv, self.cst(hi), ((), ()))
                    elif isinstance(t, TBool):
                        if p.k != "pint" or p.lo.k != "bool":
                            raise self.E("E110", "pattern true or false expected", p)
                        covered.add(p.lo.v)
                        rs.append(self.op(f"icmp eq i1 {v.v}, {'true' if p.lo.v else 'false'}"))
                    else:
                        raise self.E("E110", f"cannot match on {show(t)}", n)
                r = rs[0]
                for x in rs[1:]:
                    r = self.op(f"or i1 {r}, {x}")
                self.emit(f"br i1 {r}, label %{a}, label %{nx}")
                self.fs.cur = None
            self.start(a)
            self.scopes.append({})
            try:
                for bn, (fn, ft, off) in binds or []:
                    if bn == "_":
                        continue
                    q = self.op(f"getelementptr inbounds i8, ptr {v.v}, i64 {off}")
                    if isagg(ft):
                        z = self.alloca(ft)
                        self.memcpy(z, q, ft)
                        self.declare(Var(bn, ft, "mem", z), ap)
                    else:
                        self.declare(Var(bn, ft, "val", val=self.load(Place(ft, q, None, None, None, False))), ap)
                x = self.valblock(body, want, value)
                if self.env is not None:
                    self.leave(self.scopes[-1])
                    res.append((x if value else V(VOID, "poison"), self.fs.cur, self.env))
            finally:
                self.scopes.pop()
            if not end_seen:
                self.start(nx)
            else:
                self.fs.cur = None
        if not end_seen:
            if isinstance(t, TEnum):
                miss = [x[0] for i, x in enumerate(t.variants) if i not in covered]
            elif isinstance(t, TBool):
                miss = [str(x).lower() for x in (True, False) if x not in covered]
            elif isinstance(t, TInt):
                pos, miss = v.lo, []
                for lo, hi in sorted(ivs):
                    if lo > pos:
                        break
                    pos = max(pos, hi + 1)
                if pos <= v.hi:
                    miss = [str(pos)]
            else:
                miss = ["else"]
            if miss:
                raise self.E(
                    "E410",
                    f"incomplete match: {', '.join(miss)} not handled",
                    n,
                    "add the missing cases, or else => ...",
                )
            self.term("unreachable")
        return self.merge(res, n, want)

    # -- logic and arithmetic
    def e_cmp(self, n, w):
        a, b = self.cmp_args(n)
        return V(BOOL, self.cmpv(n, a, b))

    def e_and(self, n, w):
        r = self.speculate(n)
        if r is not None:
            return V(BOOL, r)
        a, b, end = self.lab("true"), self.lab("false"), self.lab("end")
        e0 = self.env.copy()
        t, f = self.cond(n, a, b)
        self.start(a)
        self.br(end)
        self.start(b)
        self.br(end)
        self.start(end)
        self.env = self.join(t, f) or e0
        return V(BOOL, self.op(f"phi i1 [ true, %{a} ], [ false, %{b} ]"))

    e_or = e_and

    def e_not(self, n, w):
        v = self.expr(n.e, BOOL)
        if not isinstance(v.t, TBool):
            raise self.E("E110", f"not expects a bool, found {show(v.t)}", n)
        return V(BOOL, self.op(f"xor i1 {v.v}, true"))

    def e_neg(self, n, w):
        v = self.expr(n.e, w)
        if isinstance(v.t, TFloat):
            return V(v.t, self.op(f"fneg {self.mty(v.t)} {v.v}"))
        return self.arith("-", self.cst(0), v, n)

    def e_inv(self, n, w):
        return self.arith("-", self.cst(-1), self.expr(n.e), n)

    def e_bin(self, n, w):
        lit = lambda x: x.k in ("int", "float") or (
            x.k == "name" and type(self.consts.get(x.name)) in (int, float) and not self.islocal(x.name)
        )
        fw = w if isinstance(w, TFloat) else None
        if lit(n.a) and not lit(n.b):
            b = self.expr(n.b, fw)
            a = self.expr(n.a, b.t if isinstance(b.t, TFloat) else None)
        else:
            a = self.expr(n.a, fw)
            b = self.expr(n.b, a.t if isinstance(a.t, TFloat) else None)
        v = self.arith(n.op, a, b, n)
        if isinstance(v.t, TInt) and not v.const and not (set(v.ubs) & set(v.lbs)):
            c = self.canon(n)  # `i + j` becomes a named quantity, so an `if` on it can serve an index
            if c:
                k = "{" + c[0] + "}"
                if k not in self.kty:
                    self.key(k, (-1 << 200, 1 << 200), c[1])
                if v.ep != self.epoch:
                    v.ubs, v.lbs, v.ep = [], [], self.epoch
                v.ubs = [(k, 0)] + list(v.ubs)
                v.lbs = [(k, 0)] + list(v.lbs)
                if k in self.env.rng:
                    v.lo, v.hi = self.tight(v)
        return v

    def canon(self, n):
        """Canonical name of a pure expression and what it depends on, or None."""
        if n.k == "int":
            return str(n.v), []
        if n.k == "bin":
            a = self.canon(n.a)
            b = a and self.canon(n.b)
            return ("(" + a[0] + n.op + b[0] + ")", a[1] + b[1]) if b else None
        path = []
        x = n
        while x.k == "field":
            path.append("." + x.name)
            x = x.e
        if x.k != "name":
            return None
        for s in reversed(self.scopes):
            if x.name in s:
                v = s[x.name]
                break
        else:
            v = self.globals.get(x.name) or self.consts.get(x.name)
            if type(v) is int and not path:
                return str(v), []
        if not isinstance(v, Var) or v.atomic or v.kind == "poison":
            return None
        p = (v.id,) + tuple(reversed(path))
        return "".join(p), [p]

    def arith(self, op, a, b, n):
        if isinstance(a.t, TInt) and isinstance(b.t, TInt) and (a.t.sec or b.t.sec):
            if op in "/%":
                self.nosec(a, "the duration of a division")
                self.nosec(b, "the duration of a division")
            if op in ("<<", ">>"):
                self.nosec(b, "a shift")
            r = self.arith1(op, a, b, n)
            r.t = TInt(r.t.lo, r.t.hi, True)
            return r
        return self.arith1(op, a, b, n)

    def arith1(self, op, a, b, n):
        if isinstance(a.t, TFloat) or isinstance(b.t, TFloat):
            if a.t != b.t:
                raise self.E(
                    "E110",
                    f"operation {op} between {show(a.t)} and {show(b.t)}",
                    n,
                    "convert explicitly: f64(x) or f32(x)",
                )
            o = {"+": "fadd", "-": "fsub", "*": "fmul", "/": "fdiv"}.get(op)
            if not o:
                raise self.E("E110", f"{op} does not exist for {show(a.t)}", n)
            return V(a.t, self.op(f"{o} contract {self.mty(a.t)} {a.v}, {b.v}"))
        if isinstance(a.t, TBool) and isinstance(b.t, TBool) and op in "&|^":
            return V(BOOL, self.op(f"{ {'&': 'and', '|': 'or', '^': 'xor'}[op]} i1 {a.v}, {b.v}"))
        if not isinstance(a.t, TInt) or not isinstance(b.t, TInt):
            raise self.E("E110", f"operation {op} between {show(a.t)} and {show(b.t)}", n)
        (al, ah), (bl, bh) = self.tight(a), self.tight(b)
        ub, lb = [], []
        adds = None
        fa, fb = self.vfacts(a), self.vfacts(b)
        w0 = 0
        sh = lambda l, d: [(k, x + d) for k, x in l]
        if op == "+":
            lo, hi = al + bl, ah + bh
            adds = (a, b)
            ub = sh(fa[0], bh) + sh(fb[0], ah)
            lb = sh(fa[1], bl) + sh(fb[1], al)
            ins = "add"
        elif op == "-":
            lo, hi = al - bh, ah - bl
            ins = "sub"
            for k1, d1 in fa[0]:
                for k2, d2 in fb[1]:
                    hi = min(hi, self.dist(k1, k2) + d1 - d2)
            for k1, d1 in fb[0]:
                for k2, d2 in fa[1]:
                    lo = max(lo, -(self.dist(k1, k2) + d1 - d2))
            if lo > hi:
                lo, hi = al - bh, ah - bl
            ub, lb = sh(fa[0], -bl), sh(fa[1], -bh)
        elif op == "*":
            c = [al * bl, al * bh, ah * bl, ah * bh]
            lo, hi = min(c), max(c)
            ins = "mul"
            if al >= 0 and bl >= 1:
                lb = sh(fa[1], 0)
            if bl >= 0 and al >= 1:
                lb = lb + sh(fb[1], 0)
        elif op in "/%":
            if bl <= 0 <= bh:
                if bl == 0 and bh == 0:
                    raise self.E("E202", "division by zero", n)
                if not self.fail or bl < 0 and False:
                    raise self.E(
                        "E202",
                        f"possible division by zero: the divisor is {rng(bl, bh)}",
                        n,
                        "`a / b else value`, or `if b != 0 { ... }`",
                    )
                w = max(b.w, regw(bl, bh))
                self.guard(self.op(f"icmp ne i{w} {self.cast(b, w)}, 0"))
                if bl == 0:
                    self.assume("!=", b, fb, self.cst(0), ((), ()))
                    bl = 1
            else:
                self.count("division")
            bs = [x for x in (bl, bh, -1, 1) if x and bl <= x <= bh]
            if op == "/":
                c = [x // y for x in (al, ah) for y in bs]
                lo, hi = min(c), max(c)
                if al >= 0 and bl >= 1:
                    ub = sh(fa[0], -1 if al >= 1 and bl >= 2 else 0)
                if b.const and b.lo == 2 and a.adds and a.adds[0].ep == self.epoch:  # middle (x + y) / 2
                    x, y = a.adds
                    for x, y in ((x, y), (y, x)):
                        if self.le(x, y, 0):
                            s = self.le(x, y, -1)
                            lb = lb + sh(self.vfacts(x)[1], 0)
                            ub = ub + sh(self.vfacts(y)[0], -1 if s else 0)
                            lo, hi = max(lo, self.tight(x)[0]), min(hi, self.tight(y)[1] - (1 if s else 0))
                            break
            else:
                lo, hi = (0 if bl > 0 else bl + 1), (bh - 1 if bh > 0 else 0)
                if bl < 0 < bh:
                    lo, hi = bl + 1, bh - 1
                if al >= 0 and bl > 0:
                    hi = min(hi, ah)
                    ub = sh(fb[0], -1) + sh(fa[0], 0)
                elif bl > 0:
                    ub = sh(fb[0], -1)
                if al >= 0 and bl > ah:
                    return a
            if a.const and b.const:
                c = a.lo // b.lo if op == "/" else a.lo % b.lo
                return self.cst(c)
            w = max(regw(min(al, bl, lo), max(ah, bh, hi)) or 128, *(min(x.w, 64) for x in (a, b) if not x.const), 32)
            if w > 64:
                raise self.E("E200", "division on more than 64 bits", n, "reduce the operands first with clamp or wrap")
            A, B = self.cast(a, w), self.cast(b, w)
            if al >= 0 and bl >= 0:
                r = self.op(f"{'udiv' if op == '/' else 'urem'} i{w} {A}, {B}")
            else:  # integer division rounded down
                if al == -(1 << (w - 1)) and bl <= -1 <= bh:
                    if w == 32:
                        w = 64
                        A, B = self.cast(a, w), self.cast(b, w)
                    else:
                        raise self.E("E200", "possible overflow in the division (minimum / -1)", n)
                rm = self.op(f"srem i{w} {A}, {B}")
                nz = self.op(f"icmp ne i{w} {rm}, 0")
                x = self.op(f"xor i{w} {rm}, {B}")
                sg = self.op(f"icmp slt i{w} {x}, 0")
                f = self.op(f"and i1 {nz}, {sg}")
                if op == "/":
                    q = self.op(f"sdiv i{w} {A}, {B}")
                    z = self.op(f"sext i1 {f} to i{w}")
                    r = self.op(f"add i{w} {q}, {z}")
                else:
                    y = self.op(f"add i{w} {rm}, {B}")
                    r = self.op(f"select i1 {f}, i{w} {y}, i{w} {rm}")
            return self.ranged(V(TInt(lo, hi), r, w, lo, hi, ub[:8], lb[:8], self.epoch))
        elif op in ("<<", ">>"):
            if bl < 0 or bh > 127:
                raise self.E("E204", f"shift by {rng(bl, bh)} bits", n, "ensure 0..64: x >> (n & 63)")
            if op == "<<":
                c = [al << bl, al << bh, ah << bl, ah << bh]
                ins = "shl"
            else:
                c = [al >> bl, al >> bh, ah >> bl, ah >> bh]
                ins = "ashr" if al < 0 else "lshr"
                ub = sh(fa[0], -1 if al >= 1 and bl >= 1 else 0) if al >= 0 else []
            lo, hi = min(c), max(c)
            w0 = regw(0, 0) if bh < 32 else 64 if bh < 64 else 128
        else:
            m = max(ah, bh, ~al if al < 0 else 0, ~bl if bl < 0 else 0).bit_length()
            if al >= 0 and bl >= 0:
                lo, hi = (0, min(ah, bh)) if op == "&" else (max(al, bl) if op == "|" else 0, (1 << m) - 1)
                if op == "&":
                    ub = sh(fa[0], 0) + sh(fb[0], 0)
            elif op == "&" and (al >= 0 or bl >= 0):
                lo, hi = 0, ah if al >= 0 else bh
            else:
                lo, hi = -(1 << m), (1 << m) - 1
            ins = {"&": "and", "|": "or", "^": "xor"}[op]
        if a.const and b.const:
            c = {
                "+": lambda: a.lo + b.lo,
                "-": lambda: a.lo - b.lo,
                "*": lambda: a.lo * b.lo,
                "<<": lambda: a.lo << b.lo,
                ">>": lambda: a.lo >> b.lo,
                "&": lambda: a.lo & b.lo,
                "|": lambda: a.lo | b.lo,
                "^": lambda: a.lo ^ b.lo,
            }[op]()
            if regw(c, c) is None:
                raise self.E("E200", "constant too large", n)
            return self.cst(c)
        ulo, uhi = min(al, bl, lo), max(ah, bh, hi)
        w = regw(ulo, uhi)
        if w is None:
            raise self.E(
                "E200",
                f"the intermediate result may exceed 128 bits ({rng(lo, hi)})",
                n,
                "reduce the operands with clamp or wrap",
            )
        w = max(w, w0, *(x.w for x in (a, b) if not x.const), 32)
        if self.verify:
            w = 128
        fl = ""
        if ins in ("add", "sub", "mul", "shl") and not self.verify:
            if ulo >= 0:
                fl += " nuw"
            if ulo >= -(1 << (w - 1)) and uhi < 1 << (w - 1) and (ins != "shl" or True):
                fl += " nsw"
        r = self.op(f"{ins}{fl} i{w} {self.cast(a, w)}, {self.cast(b, w)}")
        ded = lambda l: list(dict.fromkeys(l))[:8]
        return self.ranged(V(TInt(lo, hi), r, w, lo, hi, ded(ub), ded(lb), self.epoch, adds=adds))

    def ranged(self, v):
        if self.verify:
            sg = "u" if v.lo >= 0 else "s"  # above 2^127 only the unsigned comparison is right
            a = self.op(f"icmp {sg}lt i128 {self.cast(v, 128)}, {v.lo}")
            b = self.op(f"icmp {sg}gt i128 {self.cast(v, 128)}, {v.hi}")
            self.trapif(self.op(f"or i1 {a}, {b}"))
        return v

    # ------------------------------------------------------------ calls
    def e_call(self, n, want):
        f = n.f
        if f.k == "field":
            if f.e.k == "name" and isinstance(self.types.get(f.e.name), TEnum):
                return self.expr_as(n, self.types[f.e.name])
            raise self.E("E110", "Borne has no methods", n, f"write {f.name}({src(f.e)}, ...)")
        if f.k != "name":
            raise self.E("E110", "this cannot be called", n)
        if f.name in BUILTINS:
            return self.builtin(f.name, n, want)
        if isinstance(self.types.get(f.name), TStruct):
            return self.expr_as(n, self.types[f.name])
        if f.name not in self.fns:
            raise self.E(
                "E100",
                f"unknown function `{f.name}`",
                n,
                self.near(f.name, list(self.fns) + list(BUILTINS) + list(self.types)),
            )
        fd = self.fns[f.name]
        if "extern" in fd.flags and "trusted" not in self.f.flags:
            raise self.E("E500", f"`{f.name}` is external: only trusted functions may call it", n)
        args = self.match_args(n, [p[0] for p in fd.params], f.name)
        lname = f.name
        sub = {}
        if fd.tparams:
            for p, a in zip(fd.params, args):
                self.infer(p[1], a[2], fd.tparams, sub)
            for tp in fd.tparams:
                if tp not in sub:
                    raise self.E("E110", f"type {tp} cannot be inferred", n)
            lname = f"{f.name}[{','.join(show(sub[t]) for t in fd.tparams)}]"
            self.fn(fd, lname, sub)
        ps, ret = self.sig(fd, sub)
        vals = self.args(n, fd, ps, args)
        if fd.name in self.scc[self.f.name] and fd.dec and self.f.dec:
            i = [p[0] for p in ps].index(fd.dec)
            m = self.f.dec
            self.expr(N("name", n.pos, name=m))
            var = self.lookup(m, n)
            k = var.id
            me = V(var.t, "0", 64, self.klo(k), self.khi(k), ((k, 0),), ((k, 0),), self.epoch)
            if not self.le(vals[i][0], me, -1):
                raise self.E(
                    "E400",
                    f"this recursive call does not prove that {m} decreases",
                    n,
                    f"pass {m} - 1 (or less), after checking {m} > {ps[i][1].lo}",
                )
        ops = []
        pre = None
        if isagg(ret):
            pre = self.alloca(ret)
            s, al = size_align(ret)
            ops.append(f"ptr sret([{s} x i8]) align {al} {pre}")
        for v, o in vals:
            ops += o
        for g in self.writes[f.name]:
            self.kill((g,))
        for (_, m, a), (pn, pt, pm) in zip(args, ps):
            if pm:
                self.kill(self.apath(a))
        c = f"call {self.rty(ret)} @{self.ln(lname)}({', '.join(ops)})"
        self.step(1, n, "call")
        if not self.dry and not isinstance(ret, TNever) and self.lname:
            q = self.costs[self.lname][1]
            q[lname] = min(q.get(lname, 0) + self.times, self.NOEND)
        if isinstance(ret, TNever):
            self.emit(c)
            self.term("unreachable")
            self.env = None
            return V(NEVER, "poison")
        if self.rty(ret) == "void":
            self.emit(c)
            return V(ret, pre or "poison", tmp=True)
        r = self.op(c)
        if isinstance(ret, TStr):
            p = self.op(f"extractvalue {{ ptr, i64 }} {r}, 0")
            l = self.op(f"extractvalue {{ ptr, i64 }} {r}, 1")
            return V(STR, p, len=self.slen(l, None, None))
        if isinstance(ret, TInt):
            return V(ret, r, regw(ret.lo, ret.hi), ret.lo, ret.hi)
        return V(ret, r)

    def apath(self, a):
        if a.k == "slice":
            return self.apath(a.e)
        if a.k == "name":
            v = self.lookup(a.name, a)
            return (v.id if isinstance(v, Var) else a.name,)
        if a.k == "field":
            return self.apath(a.e) + ("." + a.name,)
        if a.k == "index":
            c = None
            try:
                c = self.cint(a.i)
            except BorneError:
                pass
            return self.apath(a.e) + ((str(c), c, c) if c is not None else ("*", None, None),)
        if a.k == "call" and a.f.k == "name" and a.f.name == "raw_slice":
            return ("#raw",)
        return ("#tmp",)

    def infer(self, tn, a, tps, sub):
        if tn.k == "tname" and tn.name in tps:
            t = self.stype(a)
            if tn.name not in sub:
                sub[tn.name] = t
            elif isinstance(t, TInt) and isinstance(sub[tn.name], TInt) and a.k not in ("int",):
                u = sub[tn.name]
                sub[tn.name] = TInt(min(t.lo, u.lo), max(t.hi, u.hi))
        elif tn.k in ("tslice", "tarr"):
            t = self.stype(a)
            if isinstance(t, TStr):
                t = TSlice(PRIM["u8"])
            if not isinstance(t, (TArr, TSlice)):
                raise self.E("E110", f"array expected, found {show(t)}", a)
            if tn.t.k == "tname" and tn.t.name in tps:
                sub.setdefault(tn.t.name, t.t)
        elif tn.k == "topt":
            t = self.stype(a)
            if isinstance(t, TOpt) and tn.t.k == "tname":
                sub.setdefault(tn.t.name, t.t)

    def stype(self, a):
        """Declared type of an argument, without emitting code."""
        if self.is_place(a) and a.k != "slice":
            return self.ptype(a)
        if a.k == "name" and self.islocal(a.name):
            v = self.lookup(a.name, a)
            if v.kind == "val" and (not isinstance(v.t, TInt) or unsec(v.t) in NAMES):
                return v.t
        fs, fail, ep, env = self.fs, self.fail, self.epoch, self.env.copy()
        self.fs = FS()
        self.start("x")
        self.dry += 1
        self.fail = ("x", [])
        try:
            t = self.expr(a).t
            if isinstance(t, TInt) and t.sec:
                return TInt(*((-(2**63), 2**63 - 1) if t.lo < 0 else (0, 2**64 - 1)), True)
            if isinstance(t, TInt):
                return PRIM["i64"] if t.lo >= -(2**63) and t.hi < 2**63 else PRIM["u64"]
            return t
        finally:
            self.fs, self.fail, self.env, self.epoch = fs, fail, env, ep
            self.dry -= 1

    def args(self, n, fd, ps, args):
        out = []
        refs = []
        for (_, m, a), (pn, pt, pm) in zip(args, ps):
            if pm and not m:
                raise self.E(
                    "E301", f"`{pn}` is modified by {fd.name}: the call must say so", a, f"write: mut {src(a)}"
                )
            if m and not pm:
                raise self.E("E301", f"{fd.name} does not modify `{pn}`", a, "remove mut")
            if isinstance(pt, TSlice):
                if a.k == "call" and a.f.k == "name" and a.f.name == "raw_slice":
                    v = self.raw_slice(a, pt)
                elif self.is_place(a) and a.k != "slice":
                    p = self.place(a, pm)
                    if hassec(p.t) and not hassec(pt):
                        raise self.E(
                            "E511",
                            "secret data cannot become public here",
                            a,
                            "keep []secret, or accept the leak with reveal(x)",
                        )
                    ok = (lambda q, r: q == r) if pm else compat
                    if isinstance(p.t, TArr) and ok(p.t.t, pt.t):
                        v = V(pt, p.ptr, len=self.cst(p.t.n))
                    elif isinstance(p.t, TSlice) and ok(p.t, pt):
                        v = V(pt, p.ptr, len=self.plen(p))
                    elif isinstance(p.t, TStr) and not pm:
                        v = self.coerce(self.load(p), pt, a)
                    else:
                        raise self.E("E110", f"{show(pt)} expected, found {show(p.t)}", a)
                    if p.var and p.var.atomic:
                        raise self.E("E310", "an atomic array cannot be passed by reference", a)
                    refs.append((a, pm))
                else:
                    if pm:
                        if not self.is_place(a):
                            raise self.E("E301", "modifiable destination expected", a)
                        self.place(a.e, True)
                    if a.k == "slice" and self.is_place(a):
                        refs.append((a, pm))
                    v = self.expr(a)
                    if isinstance(v.t, TArr) and v.t.t == pt.t:
                        v = V(pt, v.v, len=self.cst(v.t.n))
                    if pm and v.t != pt:
                        raise self.E("E110", f"{show(pt)} expected, found {show(v.t)} (mut requires the same type)", a)
                    v = self.coerce(v, pt, a)
                out.append((v, [f"ptr {v.v}", f"i64 {self.lenv(v)}"]))
            elif pm:
                if not self.is_place(a):
                    raise self.E("E301", "modifiable variable expected", a)
                p = self.place(a, True)
                if p.t != pt:
                    raise self.E("E110", f"{show(pt)} expected, found {show(p.t)} (mut requires the same type)", a)
                if p.var and p.var.atomic:
                    raise self.E("E310", "an atomic variable cannot be passed as mut", a)
                refs.append((a, True))
                out.append((V(pt, p.ptr), [f"ptr {p.ptr}"]))
            elif isagg(pt):
                if self.is_place(a):
                    refs.append((a, False))
                v = self.expr_as(a, pt)
                out.append((v, [f"ptr {v.v}"]))
            else:
                v = self.expr_as(a, pt)
                if isinstance(pt, TStr):
                    out.append((v, [f"ptr {v.v}", f"i64 {self.lenv(v)}"]))
                elif isinstance(pt, TInt):
                    out.append((v, [f"{self.rty(pt)} {self.cast(v, regw(pt.lo, pt.hi))}"]))
                else:
                    out.append((v, [f"{self.rty(pt)} {v.v}"]))
        self.alias(refs, fd.name, n)
        return out

    def alias(self, refs, fname, n):
        ps = [(self.apath(a), self.span(a), m, a) for a, m in refs]
        for i, (p, sp, m, a) in enumerate(ps):
            for q, sq, m2, b in ps[i + 1 :]:
                if (m or m2) and overlap(p, q):
                    if p == q and sp and sq and (sp[1] <= sq[0] or sq[1] <= sp[0]):
                        continue
                    raise self.E(
                        "E300",
                        f"`{src(a)}` and `{src(b)}` are the same memory, and one of them is mut",
                        n,
                        "pass copy(x), or separate the data",
                    )
            g = p[0]
            if g in self.globals:
                if g in self.writes[fname] or (m and g in self.reads[fname]):
                    raise self.E(
                        "E302",
                        f"{fname} already accesses the global variable `{g}`: passing it as an argument too would create an alias",
                        n,
                        f"remove the parameter, or pass copy({g})",
                    )

    def span(self, a):
        if a.k != "slice":
            return None
        try:
            return (self.cint(a.lo) if a.lo else 0, self.cint(a.hi) + a.inc if a.hi else 1 << 60)
        except BorneError:
            return None

    # ------------------------------------------------------------ built-in functions
    def raw_slice(self, a, pt):
        self.need_trust("raw_slice", a)
        ad = self.expr_as(a.args[0][2], PRIM["u64"])
        ln = self.expr_as(a.args[1][2], TInt(0, MAXLEN))
        return V(pt, self.op(f"inttoptr i64 {self.cast(ad, 64)} to ptr"), len=ln)

    def brute(self):
        """A write to raw memory may have changed everything whose address was taken."""
        for p in list(self.taken):
            self.kill(p)

    def need_trust(self, name, n):
        if "trusted" not in self.f.flags:
            raise self.E(
                "E500",
                f"{name} touches the hardware: reserved for trusted functions",
                n,
                f"declare: trusted fn {self.f.name}(...)",
            )

    def callv(self, name, n, ops):
        if name not in self.fns:
            raise self.E("E100", f"`{name}` is not defined (std library missing)", n)
        for g in self.writes[name]:
            self.kill((g,))
        self.emit(f"call void @{name}({', '.join(ops)})")

    def out_parts(self, n, args, pre, first):
        self.step(self.NOEND, n, "printing")
        parts = []
        for a in args:
            parts += a[2].parts if a[2].k == "interp" else [a[2]]
        for p in parts:
            v = self.expr(p)
            t = v.t
            if isinstance(t, TArr) and t.t == PRIM["u8"]:
                v = V(TSlice(t.t), v.v, len=self.cst(t.n))
                t = v.t
            if isinstance(v.t, TOpt):
                raise self.E("E110", "?T value: unwrap it before printing", p, "`x else value`")
            if self.isbytes(t):
                self.callv(pre + "str", n, first + [f"ptr {v.v}", f"i64 {self.lenv(v)}"])
            elif isinstance(t, TInt):
                if t.sec:
                    raise self.E("E511", "secret data cannot be printed", p, "reveal(x) if this is intended")
                v = V(v.t, v.v, v.w, v.lo, v.hi)
                if v.lo >= 0:
                    self.callv(pre + "nat", n, first + [f"i64 {self.cast(self.coerce(v, PRIM['u64'], p), 64)}"])
                else:
                    self.callv(pre + "int", n, first + [f"i64 {self.cast(self.coerce(v, PRIM['i64'], p), 64)}"])
            elif isinstance(t, TBool):
                self.callv(pre + "bool", n, first + [f"i1 {v.v}"])
            elif isinstance(t, TFloat):
                x = v.v if t.bits == 64 else self.op(f"fpext float {v.v} to double")
                self.callv(pre + "f64", n, first + [f"double {x}"])
            elif isinstance(t, TStruct) and t.name == "Text":
                off = {f[0]: f[2] for f in t.fields}
                q = self.op(f"getelementptr inbounds i8, ptr {v.v}, i64 {off['len']}")
                ft = next(f[1] for f in t.fields if f[0] == "len")
                l = self.load(Place(ft, q, None, None, None, False))
                b = self.op(f"getelementptr inbounds i8, ptr {v.v}, i64 {off['buf']}")
                self.callv(pre + "str", n, first + [f"ptr {b}", f"i64 {self.cast(l, 64)}"])
            elif isinstance(t, TEnum) and t.simple:
                base = f"@.names.{t.name}"
                if base not in self.strs:
                    self.strs[base] = 1
                    es = ", ".join(
                        f"{{ ptr, i64 }} {{ ptr {self.strc(x[0].encode())}, i64 {len(x[0].encode())} }}"
                        for x in t.variants
                    )
                    self.gl.append(f"{base} = private constant [{len(t.variants)} x {{ ptr, i64 }}] [{es}]")
                q = self.op(f"getelementptr inbounds {{ ptr, i64 }}, ptr {base}, i32 {v.v}")
                s = self.load(Place(STR, q, None, None, None, False))
                self.callv(pre + "str", n, first + [f"ptr {s.v}", f"i64 {self.lenv(s)}"])
            else:
                raise self.E("E110", f"{show(t)} cannot be printed directly", p, "print its fields")

    def e_wrapmod(self, n, w):
        """Evaluation modulo 2^w: exact for + - * << & | ^ ~ (ring morphism)."""
        if n.k == "bin" and n.op in ("+", "-", "*", "&", "|", "^"):
            if not self.has_float(n):
                a, b = self.e_wrapmod(n.a, w), self.e_wrapmod(n.b, w)
                return self.op(
                    f"{ {'+': 'add', '-': 'sub', '*': 'mul', '&': 'and', '|': 'or', '^': 'xor'}[n.op]} i{w} {a}, {b}"
                )
        if n.k == "bin" and n.op == "<<":
            b = self.expr(n.b)
            self.nosec(b, "a shift")
            l, h = self.tight(b) if isinstance(b.t, TInt) else (0, 999)
            if 0 <= l and h < w:
                a = self.e_wrapmod(n.a, w)
                return self.op(f"shl i{w} {a}, {self.cast(b, w)}")
        if n.k == "neg":
            return self.op(f"sub i{w} 0, {self.e_wrapmod(n.e, w)}")
        if n.k == "inv":
            return self.op(f"xor i{w} {self.e_wrapmod(n.e, w)}, -1")
        v = self.expr(n)
        if not isinstance(v.t, TInt):
            raise self.E("E110", f"wrap expects an integer, found {show(v.t)}", n)
        self.wsec |= v.t.sec
        return self.cast(v, w)

    def has_float(self, n):
        return False

    def builtin(self, name, n, want):
        A = [a[2] for a in n.args]
        if name in TRUSTED:
            self.need_trust(name, n)

        def argc(*c):
            if len(A) not in c:
                raise self.E("E110", f"{name} expects {' or '.join(map(str, c))} argument(s)", n)

        if name in ("print", "write"):
            self.out_parts(n, n.args, "print_", [])
            if name == "print":
                self.callv("print_end", n, [])
            return V(VOID, "poison")
        if name == "format":
            if not n.args or not n.args[0][1]:
                raise self.E("E301", "format(mut text, ...)", n)
            p = self.place(A[0], True)
            if not isinstance(p.t, TStruct) or p.t.name != "Text":
                raise self.E("E110", "format writes into a Text", n)
            self.out_parts(n, n.args[1:], "text_", [f"ptr {p.ptr}"])
            self.kill(p.path)
            return V(VOID, "poison")
        if name in ("wrap", "clamp", "fit"):
            argc(1, 2)
            t = self.rtype(A[1]) if len(A) == 2 else want
            if isinstance(t, TOpt):
                t = t.t
            if not isinstance(t, TInt):
                raise self.E("E110", f"{name} needs a destination integer type", n, f"{name}(x, u8)")
            if name == "wrap":
                w = membits(t)
                if (t.hi - t.lo + 1) != 1 << w:
                    raise self.E("E110", f"wrap needs a power-of-two type (u8…i64), not {show(t)}", n, "use x % n")
                rw = regw(t.lo, t.hi)
                osec, self.wsec = self.wsec, False
                if A[0].k in ("bin", "neg", "inv"):
                    xw = max(w, 32)
                    x = self.e_wrapmod(A[0], xw)
                else:
                    v = self.expr(A[0])
                    if not isinstance(v.t, TInt):
                        raise self.E("E110", f"wrap expects an integer, found {show(v.t)}", n)
                    self.wsec |= v.t.sec
                    if t.lo <= v.lo and v.hi <= t.hi:
                        sec, self.wsec = self.wsec, osec
                        return V(TInt(t.lo, t.hi, sec), v.v, v.w, v.lo, v.hi, v.ubs, v.lbs, v.ep)
                    xw = 128 if v.const else max(v.w, w)
                    x = self.cast(v, xw)
                if xw > w:
                    x = self.op(f"trunc i{xw} {x} to i{w}")
                if rw > w:
                    x = self.op(f"{'sext' if t.lo < 0 else 'zext'} i{w} {x} to i{rw}")
                sec, self.wsec = self.wsec, osec
                return V(TInt(t.lo, t.hi, sec), x, rw, t.lo, t.hi)
            v = self.expr(A[0])
            if not isinstance(v.t, TInt):
                raise self.E("E110", f"{name} expects an integer, found {show(v.t)}", n)
            l, h = self.tight(v)
            if v.t.sec:
                if l >= t.lo and h <= t.hi:
                    return self.coerce(v, TInt(t.lo, t.hi, True), n)
                self.nosec(v, name)
            if name == "clamp":
                if h < t.lo or l > t.hi:
                    return self.cst(t.lo if h < t.lo else t.hi)
                r = v
                if h > t.hi:
                    r = self.minmax("min", r, self.cst(t.hi))
                if l < t.lo:
                    r = self.minmax("max", r, self.cst(t.lo))
                nl, nh = max(l, t.lo), min(h, t.hi)
                w = regw(nl, nh)
                ep = self.epoch
                f = self.vfacts(v)
                x = self.cast(r, w) if r.w > w else self.cast(r, r.w)
                w = min(w, r.w) if r.w > w else r.w
                return V(TInt(nl, nh), x, w, nl, nh, f[0] if l >= t.lo else (), f[1] if h <= t.hi else (), ep)
            if l >= t.lo and h <= t.hi:
                return self.coerce(v, t, n)
            if not self.fail:
                raise self.E(
                    "E200",
                    "fit can fail: this case must be handled",
                    n,
                    "`fit(x) else value` or `if let y = fit(x, T) { ... }`",
                )
            r1 = self.icmp(">=", v, self.cst(t.lo))
            r2 = self.icmp("<=", v, self.cst(t.hi))
            self.guard(self.op(f"and i1 {r1}, {r2}"))
            f = self.vfacts(v)
            self.assume(">=", v, f, self.cst(t.lo), ((), ()))
            self.assume("<=", v, f, self.cst(t.hi), ((), ()))
            l, h = max(l, t.lo), min(h, t.hi)
            w = regw(l, h)
            return V(t, self.cast(v, w) if v.w > w else v.v, min(w, v.w), l, h, v.ubs, v.lbs, v.ep)
        if name in ("min", "max"):
            argc(2)
            a = self.expr(A[0], want)
            b = self.expr(A[1], a.t)
            if isinstance(a.t, TFloat):
                if a.t != b.t:
                    raise self.E("E110", f"{name} between {show(a.t)} and {show(b.t)}", n)
                c = self.op(f"fcmp {'olt' if name == 'min' else 'ogt'} {self.mty(a.t)} {a.v}, {b.v}")
                return V(a.t, self.op(f"select i1 {c}, {self.mty(a.t)} {a.v}, {self.mty(a.t)} {b.v}"))
            if not isinstance(a.t, TInt) or not isinstance(b.t, TInt):
                raise self.E("E110", f"{name} expects two numbers of the same kind", n)
            return self.minmax(name, a, b)
        if name == "abs":
            argc(1)
            v = self.expr(A[0], want)
            if isinstance(v.t, TFloat):
                self.used_intr.add(f"declare {self.mty(v.t)} @llvm.fabs.f{v.t.bits}({self.mty(v.t)})")
                return V(v.t, self.op(f"call {self.mty(v.t)} @llvm.fabs.f{v.t.bits}({self.mty(v.t)} {v.v})"))
            m = self.arith("-", self.cst(0), v, n)
            r = self.minmax("max", v, m)
            return V(r.t, r.v, r.w, max(0, r.lo), r.hi)
        if name == "sqrt":
            argc(1)
            v = self.expr(A[0], want)
            if not isinstance(v.t, TFloat):
                raise self.E("E110", "sqrt expects an f32 or f64", n)
            m = self.mty(v.t)
            self.used_intr.add(f"declare {m} @llvm.sqrt.f{v.t.bits}({m})")
            return V(v.t, self.op(f"call {m} @llvm.sqrt.f{v.t.bits}({m} {v.v})"))
        if name in ("f32", "f64"):
            argc(1)
            t = F32 if name == "f32" else F64
            v = self.expr(A[0], t if A[0].k in ("int", "float") else None)
            if isinstance(v.t, TFloat):
                if v.t == t:
                    return v
                return V(t, self.op(f"{'fpext' if t.bits == 64 else 'fptrunc'} {self.mty(v.t)} {v.v} to {self.mty(t)}"))
            if not isinstance(v.t, TInt):
                raise self.E("E110", f"{name} expects a number", n)
            self.nosec(v, name)
            if v.w > 64:
                if not fits(v.lo, v.hi, 64):
                    raise self.E(
                        "E200",
                        "float conversion of an integer wider than 64 bits",
                        n,
                        "reduce it first with clamp or wrap",
                    )
                v = V(v.t, self.cast(v, 64), 64, v.lo, v.hi)
            if v.lo >= 0 and v.hi < 1 << (v.w - 1):
                return V(t, self.op(f"sitofp i{v.w} {self.cast(v, v.w)} to {self.mty(t)}"))
            return V(t, self.op(f"{'sitofp' if v.lo < 0 else 'uitofp'} i{v.w} {self.cast(v, v.w)} to {self.mty(t)}"))
        if name == "int":
            argc(1)
            v = self.expr(A[0])
            if isinstance(v.t, TInt):
                return v
            if not isinstance(v.t, TFloat):
                raise self.E("E110", "int expects an f32 or f64", n)
            m = self.mty(v.t)
            self.used_intr.add(f"declare i64 @llvm.fptosi.sat.i64.f{v.t.bits}({m})")
            t = PRIM["i64"]
            return V(t, self.op(f"call i64 @llvm.fptosi.sat.i64.f{v.t.bits}({m} {v.v})"), 64, t.lo, t.hi)
        if name == "reveal":
            argc(1)
            v = self.expr(A[0])
            if not hassec(v.t):
                raise self.E("E110", f"reveal expects secret data, found {show(v.t)}", n, "remove reveal")
            if not self.dry:
                self.reveals.append(n.pos)
            if isinstance(v.t, TInt):
                return V(unsec(v.t), v.v, v.w, v.lo, v.hi, v.ubs, v.lbs, v.ep)
            if isinstance(v.t, TArr):
                q = self.alloca(v.t)
                self.memcpy(q, v.v, v.t)
                return V(unsec(v.t), q, tmp=True)
            raise self.E(
                "E110",
                "reveal applies to an integer or an array, not to a slice",
                n,
                "copy the element you need: reveal(s[i])",
            )
        if name == "wipe":
            if len(n.args) != 1 or not n.args[0][1]:
                raise self.E("E301", "wipe(mut x)", n)
            p = self.place(A[0], True)
            self.used_intr.add("declare void @llvm.memset.p0.i64(ptr writeonly, i8, i64, i1)")
            if isinstance(p.t, TSlice):
                if not zero_ok(p.t.t):
                    raise self.E("E110", f"zero is not a value of {show(p.t.t)}", n)
                sz = self.op(f"mul nuw i64 {self.lenv(V(p.t, p.ptr, len=self.plen(p)))}, {size_align(p.t.t)[0]}")
                al = size_align(p.t.t)[1]
            else:
                if not zero_ok(p.t):
                    raise self.E("E110", f"zero is not a value of {show(p.t)}", n)
                sz, al = size_align(p.t)
            self.emit(f"call void @llvm.memset.p0.i64(ptr align {al} {p.ptr}, i8 0, i64 {sz}, i1 true)")
            self.kill(p.path)
            return V(VOID, "poison")
        if name == "swap":
            argc(2)
            a, b = self.place(A[0], True), self.place(A[1], True)
            if a.t != b.t:
                raise self.E("E110", "swap needs two places of the same type", n)
            if isagg(a.t):
                q = self.alloca(a.t)
                self.memcpy(q, a.ptr, a.t)
                r = self.alloca(a.t)
                self.memcpy(r, b.ptr, a.t)
                self.memcpy(a.ptr, r, a.t)
                self.memcpy(b.ptr, q, a.t)
            else:
                x, y = self.load(a), self.load(b)
                self.store(y, a.ptr, a.t)
                self.store(x, b.ptr, a.t)
            self.kill(a.path)
            self.kill(b.path)
            return V(VOID, "poison")
        if name == "copy":
            argc(1)
            v = self.expr(A[0], want)
            if isagg(v.t):
                q = self.alloca(v.t)
                self.memcpy(q, v.v, v.t)
                return V(v.t, q, tmp=True)
            return v
        if name == "fetch_add":
            argc(2)
            p = self.place(A[0], True)
            if not p.var.atomic or not isinstance(p.t, TInt) or p.t.hi - p.t.lo + 1 != 1 << membits(p.t):
                raise self.E("E310", "fetch_add applies to an atomic variable u8…i64", n)
            v = self.expr_as(A[1], p.t)
            w = membits(p.t)
            x = self.op(f"atomicrmw add ptr {p.ptr}, i{w} {self.cast(v, w)} seq_cst")
            rw = regw(p.t.lo, p.t.hi)
            if rw > w:
                x = self.op(f"{'sext' if p.t.lo < 0 else 'zext'} i{w} {x} to i{rw}")
            return V(p.t, x, rw, p.t.lo, p.t.hi)
        if name == "rotl":
            argc(2)
            t0 = self.stype(A[0])
            ws = (PRIM["u32"], PRIM["u64"])
            if A[0].k not in ("name", "field", "index"):
                if isinstance(want, TInt) and unsec(want) in ws:
                    t0 = TInt(want.lo, want.hi, hassec(t0))
                elif A[0].k != "call":
                    raise self.E("E110", "ambiguous rotation width", n, "store the value first: let x: u32 = ...")
            elif A[0].k == "name" and self.islocal(A[0].name):
                t0 = self.lookup(A[0].name, n).t
            t = unsec(t0)
            if t not in (PRIM["u32"], PRIM["u64"]):
                raise self.E("E110", "rotl expects a u32 or u64", n)
            w = membits(t)
            v, k = self.expr_as(A[0], t0), self.expr_as(A[1], TInt(0, w - 1))
            self.used_intr.add(f"declare i{w} @llvm.fshl.i{w}(i{w}, i{w}, i{w})")
            x = self.cast(v, w)
            return (
                V(t, self.op(f"call i{w} @llvm.fshl.i{w}(i{w} {x}, i{w} {x}, i{w} {self.cast(k, w)})"), w, t.lo, t.hi)
                if not t0.sec
                else V(
                    t0, self.op(f"call i{w} @llvm.fshl.i{w}(i{w} {x}, i{w} {x}, i{w} {self.cast(k, w)})"), w, t.lo, t.hi
                )
            )
        if name in ("popcount", "clz", "ctz"):
            argc(1)
            v = self.expr_as(A[0], PRIM["u64"])
            x = self.cast(v, 64)
            i = {"popcount": "ctpop", "clz": "ctlz", "ctz": "cttz"}[name]
            self.used_intr.add(f"declare i64 @llvm.{i}.i64(i64{'' if i == 'ctpop' else ', i1'})")
            return V(
                TInt(0, 64),
                self.op(f"call i64 @llvm.{i}.i64(i64 {x}{'' if i == 'ctpop' else ', i1 false'})"),
                64,
                0,
                64,
            )
        if name == "float_bits":
            v = self.expr_as(A[0], F64)
            return V(PRIM["u64"], self.op(f"bitcast double {v.v} to i64"), 64, 0, 2**64 - 1)
        if name == "float_from_bits":
            v = self.expr_as(A[0], PRIM["u64"])
            return V(F64, self.op(f"bitcast i64 {self.cast(v, 64)} to double"))
        if name == "embed":
            raise self.E("E110", "embed can only be used in a global constant", n, 'const DATA = embed("file")')
        if name == "raw_slice":
            raise self.E("E303", "raw_slice can only be used as a function argument", n)
        # -- hardware
        if name == "addr_of":
            argc(1)
            p = self.place(A[0])
            self.taken.add(self.apath(A[0]))
            return V(TInt(0, 2**47 - 1), self.op(f"ptrtoint ptr {p.ptr} to i64"), 64, 0, 2**47 - 1)
        bits = int("".join(c for c in name if c.isdigit()) or 0)
        T = PRIM.get(f"u{bits}")
        if name.startswith("mem_load"):
            argc(1)
            a = self.expr_as(A[0], PRIM["u64"])
            p = self.op(f"inttoptr i64 {self.cast(a, 64)} to ptr")
            x = self.op(f"load volatile i{bits}, ptr {p}, align 1")
            rw = max(32, bits)
            if rw > bits:
                x = self.op(f"zext i{bits} {x} to i{rw}")
            return V(T, x, rw, 0, T.hi)
        if name.startswith("mem_store"):
            argc(2)
            a = self.expr_as(A[0], PRIM["u64"])
            v = self.expr_as(A[1], T)
            p = self.op(f"inttoptr i64 {self.cast(a, 64)} to ptr")
            self.emit(f"store volatile i{bits} {self.cast(v, bits)}, ptr {p}, align 1")
            self.brute()
            return V(VOID, "poison")
        rg = {8: "al", 16: "ax", 32: "eax"}.get(bits)
        if name.startswith("port_in"):
            argc(1)
            a = self.expr_as(A[0], PRIM["u16"])
            x = self.op(
                f'call i{bits} asm sideeffect inteldialect "in {rg}, dx", "={{ax}},{{dx}},~{{memory}}"(i16 {self.cast(a, 16)})'
            )
            if bits < 32:
                x = self.op(f"zext i{bits} {x} to i32")
            return V(T, x, 32, 0, T.hi)
        if name.startswith("port_out"):
            argc(2)
            a = self.expr_as(A[0], PRIM["u16"])
            v = self.expr_as(A[1], T)
            self.emit(
                f'call void asm sideeffect inteldialect "out dx, {rg}", "{{dx}},{{ax}},~{{memory}}"(i16 {self.cast(a, 16)}, i{bits} {self.cast(v, bits)})'
            )
            return V(VOID, "poison")
        if name in ("asm", "asm_get"):
            if not A or A[0].k != "str":
                raise self.E("E110", f'{name}("instruction", inputs…)', n)
            vs = [self.expr_as(a, PRIM["u64"]) for a in A[1:]]
            txt = esc(A[0].v.replace(b"\n", b"\n\t"))
            cs = ",".join(
                (["=r"] if name == "asm_get" else [])
                + ["r"] * len(vs)
                + [f"~{{{r}}}" for r in "rax rcx rdx rsi rdi r8 r9 r10 r11".split()]
                + [f"~{{xmm{i}}}" for i in range(16)]
                + ["~{memory}", "~{cc}"]
            )
            ar = ", ".join(f"i64 {self.cast(v, 64)}" for v in vs)
            self.brute()
            if name == "asm":
                self.emit(f'call void asm sideeffect inteldialect "{txt}", "{cs}"({ar})')
                return V(VOID, "poison")
            return V(
                PRIM["u64"], self.op(f'call i64 asm sideeffect inteldialect "{txt}", "{cs}"({ar})'), 64, 0, 2**64 - 1
            )
        raise self.E("E100", f"{name} is not supported", n)

    def both(self, fx, y, fy, ylim, low):
        """Bounds (key, d) true of both x and y (low: x >= key + d; otherwise x <= key + d)."""
        out = []
        for k, d in fx:
            if low:
                c = max([ylim - self.khi(k)] + [e - self.dist(k, k2) for k2, e in fy])
                out.append((k, min(d, c)))
            else:
                c = min([ylim - self.klo(k)] + [e + self.dist(k2, k) for k2, e in fy])
                out.append((k, max(d, c)))
        return out

    def minmax(self, k, a, b):
        self.nosec(a, k)
        self.nosec(b, k)
        (al, ah), (bl, bh) = self.tight(a), self.tight(b)
        fa, fb = self.vfacts(a), self.vfacts(b)
        if k == "min":
            lo, hi, ub, lb = (
                min(al, bl),
                min(ah, bh),
                fa[0] + fb[0],
                self.both(fa[1], b, fb[1], bl, 1) + self.both(fb[1], a, fa[1], al, 1),
            )
        else:
            lo, hi, ub, lb = (
                max(al, bl),
                max(ah, bh),
                self.both(fa[0], b, fb[0], bh, 0) + self.both(fb[0], a, fa[0], ah, 0),
                fa[1] + fb[1],
            )
        if a.const and b.const:
            return self.cst(lo)
        w = max(self.width(min(al, bl), max(ah, bh)), *(x.w for x in (a, b) if not x.const))
        s = "u" if min(al, bl) >= 0 else "s"
        self.used_intr.add(f"declare i{w} @llvm.{s}{k}.i{w}(i{w}, i{w})")
        r = self.op(f"call i{w} @llvm.{s}{k}.i{w}(i{w} {self.cast(a, w)}, i{w} {self.cast(b, w)})")
        return self.ranged(V(TInt(lo, hi), r, w, lo, hi, ub, lb, self.epoch))

    # ------------------------------------------------------------ final module
    def module(self):
        o = [
            'source_filename = "borne"',
            'target triple = "x86_64-unknown-none-elf"' if self.freestanding else "",
            *sorted(self.used_intr),
            *self.gl,
            *self.out,
        ]
        if not self.freestanding:
            f = self.fns.get("main")
            if f:
                if f.ret:
                    self.report(self.E("E110", "main returns nothing", f, "use exit(code)"))
                fl = "call void @flush()" if "flush" in self.fns else ""
                op, cl = (
                    ("call void @keep_open_()", "call void @keep_close_()") if "keep_open_" in self.fns else ("", "")
                )
                o.append(f"define i32 @main() {{\n  {op}\n  call void @bn.main()\n  {cl}\n  {fl}\n  ret i32 0\n}}")
        rz = "noredzone " if self.freestanding else ""  # an interrupt may arrive at any moment
        o.append(f"attributes #0 = {{ {rz}nounwind }}\nattributes #1 = {{ {rz}nounwind noreturn }}")
        o += [f"{v} = {k}" for k, v in self.meta.items()]
        return "\n".join(o)


def esc(b):
    return "".join(chr(c) if 32 <= c < 127 and c not in (34, 92) else f"\\{c:02X}" for c in b)


def fconst(v, t):
    if t.bits == 32:
        v = struct.unpack("<f", struct.pack("<f", v))[0]
    return "0x" + struct.pack(">d", v).hex().upper()


def rng(l, h):
    return str(l) if l == h else f"{l} to {h}"


def src(n):
    k = n.k
    if k == "name":
        return n.name
    if k in ("int", "float"):
        return str(n.v)
    if k == "str":
        return '"…"'
    if k == "field":
        return f"{src(n.e)}.{n.name}"
    if k == "index":
        return f"{src(n.e)}[{src(n.i)}]"
    if k == "slice":
        return f"{src(n.e)}[{src(n.lo) if n.lo else ''}{'..=' if n.inc else '..'}{src(n.hi) if n.hi else ''}]"
    if k == "bin":
        return f"{src(n.a)} {n.op} {src(n.b)}"
    if k == "neg":
        return f"-{src(n.e)}"
    if k == "call":
        return f"{src(n.f)}({', '.join(src(a[2]) for a in n.args)})"
    return "…"
