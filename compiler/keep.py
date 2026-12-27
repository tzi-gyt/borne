"""Durable memory: writes, in Borne, the two functions that save and reload the `keep var` variables."""

from core import TArr, TBool, TEnum, TInt, TStruct
from syntax import lex, Parser

P = 0x100000001B3
M = (1 << 64) - 1


def bytes_of(span):
    return 1 if span < 1 << 8 else 2 if span < 1 << 16 else 4 if span < 1 << 32 else 8


def build(gen):
    save, load, n = [], [], [0]

    class No(Exception):
        pass

    def name():
        n[0] += 1
        return f"i{n[0]}_"

    def shape(t):
        """(bytes, sequence of integers that identifies the type)"""
        if isinstance(t, TBool):
            return 1, [1, 0, 1]
        if isinstance(t, TInt):
            if t.sec or t.hi - t.lo > M:
                raise No
            return bytes_of(t.hi - t.lo), [1, t.lo & M, t.hi - t.lo]
        if isinstance(t, TEnum) and t.simple:
            return bytes_of(len(t.variants) - 1), [1, 0, len(t.variants) - 1]
        if isinstance(t, TArr):
            b, k = shape(t.t)
            return b * t.n, [t.n] + k
        if isinstance(t, TStruct):
            r = [shape(f[1]) for f in t.fields]
            return sum(x[0] for x in r), [x for y in r for x in y[1]]
        raise No

    def code(p, t, ind):
        s = "    " * ind
        i = name()
        if isinstance(t, TBool):
            save.append(f"{s}keep_put_(if {p} {{ 1 }} else {{ 0 }}, 1)")
            load.append(f"{s}{p} = keep_get_(1) == 1")
        elif isinstance(t, TInt):
            d = t.hi - t.lo
            b = bytes_of(d)
            save.append(f"{s}keep_put_(wrap({p} - ({t.lo}), u64), {b})")
            if d == (1 << 8 * b) - 1:
                load.append(
                    f"{s}{p} = (keep_get_({b}) & {d}) + ({t.lo})"
                    if d < M
                    else f"{s}{p} = wrap(keep_get_(8) + ({t.lo}), {'i64' if t.lo else 'u64'})"
                )
            else:
                load.append(f"{s}if let {i} = fit(keep_get_({b}) + ({t.lo}), {t.lo}..={t.hi}) {{ {p} = {i} }}")
        elif isinstance(t, TEnum):
            b = bytes_of(len(t.variants) - 1)
            vs = [v[0] for v in t.variants]
            save.append(
                f"{s}keep_put_(match {p} {{\n"
                + "".join(f"{s}    {t.name}.{v} => {k}\n" for k, v in enumerate(vs))
                + f"{s}}}, {b})"
            )
            load.append(
                f"{s}match keep_get_({b}) {{\n"
                + "".join(f"{s}    {k} => {p} = {t.name}.{v}\n" for k, v in enumerate(vs))
                + f"{s}    else => {{ }}\n{s}}}"
            )
        elif isinstance(t, TArr):
            for o in (save, load):
                o.append(f"{s}for {i} in 0..{t.n} {{")
            code(f"{p}[{i}]", t.t, ind + 1)
            for o in (save, load):
                o.append(s + "}")
        else:
            for f in t.fields:
                code(f"{p}.{f[0]}", f[1], ind)

    for d in gen.decls:
        if d.k != "global" or not d.keep or d.name not in gen.globals or not gen.globals[d.name].t:
            continue
        t = gen.globals[d.name].t
        try:
            size, k = shape(t)
        except No:
            gen.report(
                gen.E(
                    "E430",
                    "this type cannot be kept",
                    d,
                    "keep accepts integers, bool, enums without data, and arrays or structs of these",
                )
            )
            continue
        if size > 60000:
            gen.report(gen.E("E430", f"{size} bytes to keep, limit 60000", d))
            continue
        h = 0xCBF29CE484222325
        for c in list(d.name.encode()) + k:
            h = (h ^ c) * P & M
        save += [f"    keep_put_({h}, 8)", f"    keep_put_({size}, 4)"]
        load.append(f"    if keep_seek_({h}, {size}) {{")
        code(d.name, t, 1)
        load.append("    }")
    src = (
        "// Written by the compiler\nfn keep_save_() {\n    keep_at = 0\n"
        + "\n".join(save)
        + "\n}\nfn keep_load_() {\n"
        + "\n".join(load)
        + "\n}\n"
    )
    return Parser(lex(src, "keep")).program(), src
