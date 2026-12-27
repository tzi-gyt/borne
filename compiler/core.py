"""Types and proven facts: intervals plus difference logic."""

from dataclasses import dataclass


@dataclass(frozen=True)
class TInt:
    lo: int
    hi: int  # inclusive
    sec: bool = False  # secret: may not branch, index or leave without `reveal`


@dataclass(frozen=True)
class TBool:
    pass


@dataclass(frozen=True)
class TFloat:
    bits: int


@dataclass(frozen=True)
class TStr:
    pass


@dataclass(frozen=True)
class TVoid:
    pass


@dataclass(frozen=True)
class TNever:
    pass


@dataclass(frozen=True)
class TNone:
    pass


@dataclass(frozen=True)
class TArr:
    n: int
    t: object


@dataclass(frozen=True)
class TSlice:
    t: object


@dataclass(frozen=True)
class TOpt:
    t: object


class TStruct:
    def __init__(s, name):
        s.name, s.fields = name, None  # [(name, type, offset)]


class TEnum:
    def __init__(s, name):
        s.name, s.variants, s.simple = name, None, True  # [(name, [(field, type, offset)])]


BOOL, STR, VOID, NEVER, NONE = TBool(), TStr(), TVoid(), TNever(), TNone()
F32, F64 = TFloat(32), TFloat(64)
MAXLEN = 1 << 40
PRIM = {f"u{b}": TInt(0, 2**b - 1) for b in (8, 16, 32, 64, 128)} | {
    f"i{b}": TInt(-(2 ** (b - 1)), 2 ** (b - 1) - 1) for b in (8, 16, 32, 64, 128)
}
PRIM |= {"nat": TInt(0, 2**63 - 1), "bool": BOOL, "f32": F32, "f64": F64, "str": STR, "never": NEVER}
NAMES = {v: k for k, v in PRIM.items()}


def unsec(t):
    """The same type without its secret mark (integers, arrays, slices)."""
    if isinstance(t, TInt):
        return TInt(t.lo, t.hi)
    if isinstance(t, TArr):
        return TArr(t.n, unsec(t.t))
    if isinstance(t, TSlice):
        return TSlice(unsec(t.t))
    return t


def hassec(t):
    if isinstance(t, TInt):
        return t.sec
    if isinstance(t, (TArr, TSlice, TOpt)):
        return hassec(t.t)
    return False


def compat(a, b):
    """Can a (public) be read as b (secret)?"""
    if a == b:
        return True
    if isinstance(a, TInt) and isinstance(b, TInt):
        return b.sec and unsec(b) == a
    if isinstance(a, TArr) and isinstance(b, TArr):
        return a.n == b.n and compat(a.t, b.t)
    if isinstance(a, TSlice) and isinstance(b, TSlice):
        return compat(a.t, b.t)
    return False


def show(t):
    if isinstance(t, TInt) and t.sec:
        return "secret " + show(unsec(t))
    if t in NAMES:
        return NAMES[t]
    if isinstance(t, TInt):
        return f"{t.lo}..={t.hi}"
    if isinstance(t, TArr):
        return f"[{t.n}]{show(t.t)}"
    if isinstance(t, TSlice):
        return f"[]{show(t.t)}"
    if isinstance(t, TOpt):
        return f"?{show(t.t)}"
    if isinstance(t, TVoid):
        return "(nothing)"
    if isinstance(t, TNone):
        return "none"
    return t.name


def fits(lo, hi, w):
    return (lo >= 0 and hi < 1 << w) or (lo >= -(1 << (w - 1)) and hi < 1 << (w - 1))


def regw(lo, hi):
    for w in (32, 64, 128):
        if fits(lo, hi, w):
            return w
    return None


def membits(t):
    for w in (8, 16, 32, 64, 128):
        if fits(t.lo, t.hi, w):
            return w
    raise ValueError


def isagg(t):
    return isinstance(t, (TArr, TOpt, TStruct)) or (isinstance(t, TEnum) and not t.simple)


def size_align(t):
    if isinstance(t, TInt):
        b = membits(t) // 8
        return b, b
    if isinstance(t, TBool):
        return 1, 1
    if isinstance(t, TFloat):
        return t.bits // 8, t.bits // 8
    if isinstance(t, TStr):
        return 16, 8
    if isinstance(t, TArr):
        s, a = size_align(t.t)
        return s * t.n, a
    if isinstance(t, TOpt):
        s, a = size_align(t.t)
        return up(s + 1, a), a
    if isinstance(t, TStruct):
        a = max([size_align(f[1])[1] for f in t.fields] or [1])
        end = 0
        for _, ft, o in t.fields:
            end = o + size_align(ft)[0]
        return up(end, a), a
    if isinstance(t, TEnum):
        if t.simple:
            return 1, 1
        e = 8
        for _, fs in t.variants:
            for _, ft, o in fs:
                e = max(e, o + size_align(ft)[0])
        return up(e, 8), 8
    raise ValueError(f"size of {show(t)}")


def up(x, a):
    return (x + a - 1) // a * a


def layout(fields, start=0):
    out = []
    for n, t in fields:
        s, a = size_align(t)
        start = up(start, a)
        out.append((n, t, start))
        start += s
    return out


def zero_ok(t):
    if isinstance(t, TInt):
        return t.lo <= 0 <= t.hi
    if isinstance(t, TArr):
        return zero_ok(t.t)
    if isinstance(t, TStruct):
        return all(zero_ok(f[1]) for f in t.fields)
    return True


# ---------------------------------------------------------------- facts
def overlap(p, q):
    """Can two memory paths (tuples) name the same area?"""
    for a, b in zip(p, q):
        if a == b:
            continue
        if isinstance(a, tuple) and isinstance(b, tuple):
            # disjoint constant index intervals (lo, hi)
            if a[1] is not None and b[1] is not None and (a[2] < b[1] or b[2] < a[1]):
                return False
            continue
        return False
    return True


class Env:
    """rng: key -> (lo, hi); dif: a -> {b: d} meaning a <= b + d."""

    __slots__ = ("rng", "dif")

    def __init__(s, rng=None, dif=None):
        s.rng, s.dif = rng or {}, dif or {}

    def copy(s):
        return Env(dict(s.rng), {a: dict(m) for a, m in s.dif.items()})

    def __eq__(s, o):
        return s.rng == o.rng and {a: m for a, m in s.dif.items() if m} == {a: m for a, m in o.dif.items() if m}


class Facts:
    def __init__(self):
        self.kty = {}  # key -> declared (lo, hi)
        self.kdeps = {}  # key -> [paths]
        self.env = Env()
        self.epoch = 0

    def krng(self, k, env=None):
        env = env or self.env
        return env.rng.get(k) or self.kty[k]

    def khi(self, k, env=None, depth=3):
        env = env or self.env
        h = self.krng(k, env)[1]
        if depth:
            for b, w in env.dif.get(k, {}).items():
                h = min(h, self.khi(b, env, depth - 1) + w)
        return h

    def klo(self, k, env=None, depth=3):
        env = env or self.env
        l = self.krng(k, env)[0]
        if depth:
            for a, m in env.dif.items():
                if k in m:
                    l = max(l, self.klo(a, env, depth - 1) - m[k])
        return l

    def dist(self, a, b, env=None, depth=5):
        """Smallest known d such that a <= b + d."""
        env = env or self.env
        if a == b:
            return 0
        best = self.krng(a, env)[1] - self.krng(b, env)[0]
        m = env.dif.get(a)
        if m:
            if b in m:
                best = min(best, m[b])
            if depth:
                for c, w in m.items():
                    if c != b:
                        best = min(best, w + self.dist(c, b, env, depth - 1))
        return best

    def add_dif(self, a, b, d):
        if a == b:
            return
        m = self.env.dif.setdefault(a, {})
        if b not in m or d < m[b]:
            m[b] = d

    def narrow(self, k, lo, hi):
        l, h = self.krng(k)
        l2, h2 = max(l, lo), min(h, hi)
        if l2 <= h2:
            self.env.rng[k] = (l2, h2)

    def kill(self, path, env=None):
        """Forgets everything that depends on a modified memory area."""
        self.epoch += 1
        env = env or self.env
        if env is None:
            return
        dead = {
            k
            for k in set(env.rng) | set(env.dif) | {b for m in env.dif.values() for b in m}
            if any(overlap(d, path) for d in self.kdeps[k])
        }
        if not dead:
            return
        for k in dead:  # elimination: a <= k <= b gives a <= b
            out = env.dif.pop(k, {})
            r = self.krng(k, env)
            for a, m in env.dif.items():
                if k in m:
                    w = m.pop(k)
                    al, ah = self.krng(a, env)
                    if r[1] + w < ah and r[1] + w >= al:
                        env.rng[a] = (al, r[1] + w)
                    for b, w2 in out.items():
                        if a != b and (b not in m or w + w2 < m[b]):
                            m[b] = w + w2
            for b, w2 in out.items():
                if b not in dead:
                    bl, bh = self.krng(b, env)
                    if r[0] - w2 > bl and r[0] - w2 <= bh:
                        env.rng[b] = (r[0] - w2, bh)
            env.rng.pop(k, None)

    def join(self, e1, e2):
        if e1 is None:
            return e2
        if e2 is None:
            return e1
        out = Env()
        for k in set(e1.rng) | set(e2.rng):
            a, b = self.krng(k, e1), self.krng(k, e2)
            r = (min(a[0], b[0]), max(a[1], b[1]))
            if r != self.kty[k]:
                out.rng[k] = r
        pairs = {(a, b) for e in (e1, e2) for a, m in e.dif.items() for b in m}
        for a, b in pairs:
            d = max(self.dist(a, b, e1, 2), self.dist(a, b, e2, 2))
            if d < self.kty[a][1] - self.kty[b][0]:
                out.dif.setdefault(a, {})[b] = d
        return out

    def weaken(self, cand, back, relax=False):
        """Keeps from cand only what back (end of an iteration) proves again."""
        out = Env()
        for k, (l, h) in cand.rng.items():
            bl, bh = self.klo(k, back), self.khi(k, back)
            t = self.kty[k]
            r = (l if bl >= l else t[0], h if bh <= h else t[1])
            if r != t:
                out.rng[k] = r
        for a, m in cand.dif.items():
            for b, w in m.items():
                d = self.dist(a, b, back)
                if d <= w:
                    out.dif.setdefault(a, {})[b] = w
                elif relax and d == w + 1:
                    out.dif.setdefault(a, {})[b] = d  # `a < b` at first, `a <= b` afterwards
        return out
