"""Proven dependencies (`from`): what each result depends on, through values, branches and calls.
Same rule as self/flow.bn. The order of statements is ignored: it may report a dependency too many, never one too few.
"""

OUT = ("world", None)
CALLER = ("path", None)
NIL = frozenset()
# direct reads of hardware or raw memory: nothing is tracked in there
RAW = {
    "asm",
    "asm_get",
    "raw_slice",
    "mem_load8",
    "mem_load16",
    "mem_load32",
    "mem_load64",
    "port_in8",
    "port_in16",
    "port_in32",
}


def root(n):
    while n.k in ("field", "index", "slice"):
        n = n.e
    return n.name if n.k == "name" else None


class Flow:
    def __init__(s, gen):
        s.g, s.sum = gen, {}
        s.moved = s.far = False
        s.dep = {}

    def needed(s, names):
        seen, todo = set(), list(names)
        while todo:
            f = todo.pop()
            if f not in seen:
                seen.add(f)
                todo += s.g.calls[f]
        return sorted(seen)

    def run(s, names):
        fs = s.needed(names)
        for f in fs:
            s.sum[f] = [NIL, {}, NIL]  # result, mut parameters, modified globals
        s.far = True
        while s.far:
            s.far = False
            for f in fs:
                s.function(s.g.fns[f])

    def grow(s, box, key, d):
        if not d <= box[key]:
            box[key] |= d
            s.moved = True
            if box is not s.dep:
                s.far = True  # seen by other functions, which are read again

    def function(s, f):
        s.f, s.me = f, s.sum[f.name]
        s.dep = {}
        s.last = NIL
        if f.body is None:
            s.grow(s.me, 0, frozenset([OUT]))
            return
        s.moved = True
        while s.moved:
            s.moved = False
            s.gone, s.loops = NIL, 0
            for p in f.params:
                s.write(p[0], frozenset([("param", p[0])]))
            s.block(f.body, frozenset([CALLER]))
            if not s.gone <= s.last:
                s.last |= s.gone
                s.moved = True
            for p in f.params:
                if p[2]:
                    s.me[1].setdefault(p[0], NIL)
                    s.grow(s.me[1], p[0], s.dep[p[0]])

    def ready(s, name):
        if name not in s.dep:
            s.dep[name] = frozenset([("global", name)]) if name in s.g.globals else NIL

    def write(s, name, d):
        if name is None or name == "_":
            return
        s.ready(name)
        s.grow(s.dep, name, d)
        if name in s.g.globals:
            s.grow(s.me, 2, d)

    def here(s, pc):
        return pc | s.gone | (s.last if s.loops else NIL)

    def path(s, n, pc):
        if n.k == "field":
            return s.path(n.e, pc)
        if n.k == "index":
            return s.path(n.e, pc) | s.expr(n.i, pc)
        if n.k == "slice":
            return s.path(n.e, pc) | s.expr(n.lo, pc) | s.expr(n.hi, pc)
        return NIL

    def call(s, n, pc):
        nm = n.f.name if n.f.k == "name" else None
        fd = s.g.fns.get(nm)
        ds = [NIL if nm in ("wrap", "clamp", "fit") and i == 1 else s.expr(a, pc) for i, (_, m, a) in enumerate(n.args)]
        every = NIL.union(*ds)
        here = s.here(pc)
        if fd is None:
            if nm in RAW:
                every |= {OUT}
            for i, (_, m, a) in enumerate(n.args):
                if m or nm == "swap" or nm == "fetch_add" and i == 0:
                    s.write(root(a), every | here)
            return every
        names = [p[0] for p in fd.params]
        given = {}
        for i, ((an, _, a), d) in enumerate(zip(n.args, ds)):
            given[an or names[min(i, len(names) - 1)]] = d

        def sub(d):
            r = frozenset(x for x in d if x[0] in ("global", "world"))
            for x in d:
                if x[0] == "global":
                    s.ready(x[1])
                    r |= s.dep[x[1]]  # a global holds what the caller put there
                if x[0] == "param":
                    r |= given.get(x[1], NIL)
                elif x == CALLER:
                    r |= here
            return r

        ret, muts, wall = s.sum[nm]
        for i, (an, m, a) in enumerate(n.args):
            if m:
                s.write(root(a), sub(muts.get(an or names[min(i, len(names) - 1)], NIL)) | here)
        if s.g.writes[nm]:
            w = sub(wall) | here
            for v in s.g.writes[nm]:
                s.ready(v)
                s.grow(s.dep, v, w)
            s.grow(s.me, 2, w)
        return sub(ret)

    def expr(s, n, pc):
        if n is None:
            return NIL
        k = n.k
        if k == "name":
            s.ready(n.name)
            return s.dep[n.name]
        if k in ("field", "neg", "not", "inv", "repeat"):
            return s.expr(n.e, pc)
        if k in ("bin", "cmp"):
            return s.expr(n.a, pc) | s.expr(n.b, pc)
        if k == "index":
            return s.expr(n.e, pc) | s.expr(n.i, pc)
        if k == "slice":
            return s.expr(n.e, pc) | s.expr(n.lo, pc) | s.expr(n.hi, pc)
        if k in ("and", "or"):
            d = s.expr(n.a, pc)
            return d | s.expr(n.b, pc | d)
        if k == "else":
            d = s.expr(n.e, pc)
            return d | s.block(n.h, pc | d)
        if k == "interp":
            return NIL.union(*[s.expr(x, pc) for x in n.parts])
        if k == "array":
            return NIL.union(*[s.expr(x, pc) for x in n.es])
        if k == "call":
            return s.call(n, pc)
        if k == "if":
            c = s.expr(n.c, pc)
            if n.bind:
                s.write(n.bind, c | s.here(pc))
            return c | s.block(n.th, pc | c) | (s.block(n.el, pc | c) if n.el else NIL)
        if k == "match":
            c = r = s.expr(n.e, pc)
            for pats, b, _ in n.arms:
                for p in pats or []:
                    for x in (p.binds or []) if p.k == "pvar" else []:
                        s.write(x, c | s.here(pc))
                r |= s.block(b, pc | c)
            return r
        if k == "block":
            return s.block(n, pc)
        return NIL

    def block(s, b, pc):
        last = NIL
        for x in b.body:
            last = s.stmt(x, pc)
        return last

    def stmt(s, n, pc):
        k = n.k
        if k == "let":
            s.write(n.name, s.expr(n.e, pc) | s.here(pc))
        elif k == "assign":
            r = root(n.lv)
            d = s.expr(n.e, pc) | s.path(n.lv, pc)
            s.write(r, d | s.here(pc))
        elif k == "return":
            s.grow(s.me, 0, s.expr(n.e, pc) | s.here(pc))
            s.gone |= pc
        elif k in ("break", "continue"):
            s.gone |= pc
        elif k == "while":
            d = s.expr(n.c, pc)
            s.loops += 1
            s.block(n.body, pc | d)
            s.loops -= 1
        elif k == "for":
            d = s.expr(n.e, pc) | s.expr(n.hi, pc) | s.expr(n.step, pc)
            for x in (n.a, n.b):
                s.write(x, d | s.here(pc))
            s.loops += 1
            s.block(n.body, pc | d)
            s.loops -= 1
        elif k == "expr":
            return s.expr(n.e, pc)
        elif k in ("if", "match", "block"):
            return s.expr(n, pc)
        return NIL


def check(gen):
    fs = [f for f in gen.fns.values() if f.from_]
    if not fs:
        return
    w = Flow(gen)
    w.run([f.name for f in fs])
    for f in fs:
        names = [p[0] for p in f.params]
        bad = next((x for x in f.from_ if x not in names and x not in gen.globals), None)
        if bad:
            gen.report(
                gen.E(
                    "E420",
                    f"`{f.name}`: from does not know `{bad}`",
                    f,
                    "name a parameter of the function or a global variable",
                )
            )
            continue
        ret, muts, _ = w.sum[f.name]
        d = set(ret)
        for p in f.params:
            if p[2]:
                d |= {x for x in muts.get(p[0], NIL) if x != ("param", p[0])}
        extra = [x for x in names if ("param", x) in d and x not in f.from_] + [
            x for x in gen.globals if ("global", x) in d and (x not in f.from_ or x in names)
        ]
        if extra:
            gen.report(
                gen.E(
                    "E420",
                    f"`{f.name}`: the result also depends on `{extra[0]}`",
                    f,
                    "add it after from, or stop using it, even in a condition",
                )
            )
        elif OUT in d:
            gen.report(
                gen.E(
                    "E420",
                    f"`{f.name}`: the result depends on the outside world (keyboard, clock, randomness)",
                    f,
                    "receive this value as a parameter",
                )
            )
