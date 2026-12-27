"""Lexer and parser (LL grammar, no dependency)."""

import re


class BorneError(Exception):
    def __init__(self, code, msg, pos, help=None):
        super().__init__(msg)
        self.code, self.msg, self.pos, self.help = code, msg, pos, help


class N:
    """Syntax tree node: k = kind, pos = (file, line, column)."""

    def __init__(self, k, pos, **kw):
        self.k, self.pos = k, pos
        self.__dict__.update(kw)

    def __repr__(self):
        return (
            f"N({self.k}, " + ", ".join(f"{a}={b!r}" for a, b in self.__dict__.items() if a not in ("k", "pos")) + ")"
        )


KEYWORDS = set("""import const type struct enum var let fn mut return if else while for in match break
continue and or not true false none zero trusted interrupt export extern atomic prove secret""".split())

TOK = re.compile(
    r"""
  (?P<ws>[ \t\r]+)|(?P<com>//[^\n]*)|(?P<nl>\n)
 |(?P<float>\d[\d_]*\.\d[\d_]*(?:[eE][+-]?\d+)?)
 |(?P<int>0x[0-9a-fA-F_]+|0b[01_]+|\d[\d_]*)
 |(?P<id>[A-Za-z_][A-Za-z_0-9]*)
 |(?P<str>"(?:\\.|[^"\\\n])*")
 |(?P<chr>'(?:\\.|[^'\\\n])')
 |(?P<op>\.\.=|<<=|>>=|\.\.|->|=>|==|!=|<=|>=|<<|>>|\+=|-=|\*=|/=|%=|&=|\|=|\^=|[-+*/%&|^~<>=(){}\[\],:.?])
""",
    re.X,
)
ESC = {"n": 10, "t": 9, "r": 13, "0": 0, "\\": 92, '"': 34, "'": 39, "e": 27, "b": 8}
CONT = set(
    "+ - * / % & | ^ ~ << >> == != < <= > >= = += -= *= /= %= &= |= ^= <<= >>= , -> => .. ..= . : and or not in".split()
)


class Tok:
    __slots__ = ("k", "v", "pos")

    def __init__(self, k, v, pos):
        self.k, self.v, self.pos = k, v, pos


def scan_str(src, i):
    """End of a text starting at i; texts nested in {...} are allowed."""
    j, n = i + 1, len(src)
    while j < n and src[j] != "\n":
        c = src[j]
        if c == "\\":
            j += 2
        elif c == '"':
            return j + 1
        elif src[j : j + 2] == "{{":
            j += 2
        elif c == "{":
            j = scan_brace(src, j)
        else:
            j += 1
        if j is None:
            return None
    return None


def scan_brace(src, i):
    j, d = i + 1, 1
    while j < len(src) and src[j] != "\n":
        c = src[j]
        if c == '"':
            j = scan_str(src, j)
            if j is None:
                return None
            continue
        if c == "\\":
            j += 2
            continue
        d += (c == "{") - (c == "}")
        j += 1
        if d == 0:
            return j
    return None


def lex(src, fname, line0=1, col0=1):
    out, i, line, ls, stack = [], 0, line0, 1 - col0, []
    n = len(src)
    while i < n:
        pos = (fname, line, i - ls + 1)
        if src[i] == '"':
            j = scan_str(src, i)
            if j is not None:
                out.append(Tok("str", src[i + 1 : j - 1], pos))
                i = j
                continue
        m = TOK.match(src, i)
        if not m:
            raise BorneError("E001", f"unexpected character {src[i]!r}", pos)
        k, s = m.lastgroup, m.group()
        i = m.end()
        if k in ("ws", "com"):
            continue
        if k == "nl":
            line += 1
            ls = i
            if stack and stack[-1] in "([":
                continue
            if out and out[-1].k != "nl" and not (out[-1].k in ("op", "kw") and out[-1].v in CONT):
                out.append(Tok("nl", "\n", pos))
            continue
        if k == "int":
            d = s.replace("_", "")
            if d[0] == "0" and d.isdigit() and d.strip("0") and len(d) > 1 or len(d) > 200 or d in ("0x", "0b"):
                raise BorneError("E001", "malformed number", pos, "a decimal number does not start with 0")
            v = int(d or "0", 0)
        elif k == "float":
            v = float(s.replace("_", ""))
        elif k == "id":
            v = s
            if s in KEYWORDS:
                k = "kw"
        elif k == "chr":
            c = s[1:-1]
            v = ESC.get(c[1]) if c[0] == "\\" else ord(c)
            if v is None:
                raise BorneError("E001", f"unknown escape {c}", pos)
            k = "int"
        elif k == "str":
            v = s[1:-1]
        else:
            v = s
            if s in "([{":
                stack.append(s)
            elif s in ")]}" and stack:
                stack.pop()
        out.append(Tok(k, v, pos))
    out.append(Tok("nl", "\n", (fname, line, 1)))
    out.append(Tok("eof", "", (fname, line, 1)))
    return out


BIN = [["|"], ["^"], ["&"], ["<<", ">>"], ["+", "-"], ["*", "/", "%"]]
CMP = {"==", "!=", "<", "<=", ">", ">="}


class Parser:
    def __init__(self, toks):
        self.t, self.i = toks, 0

    # -- helpers
    @property
    def cur(self):
        return self.t[self.i]

    def err(self, msg, help=None):
        raise BorneError("E010", msg, self.cur.pos, help)

    def at(self, *vs):
        return self.cur.k in ("op", "kw") and self.cur.v in vs

    def eat(self, v):
        if self.at(v):
            self.i += 1
            return True
        return False

    def need(self, v):
        if not self.at(v):
            self.err(f"`{v}` expected, found `{self.cur.v if self.cur.k != 'nl' else 'end of line'}`")
        self.i += 1
        return self.t[self.i - 1]

    def ident(self):
        if self.cur.k != "id":
            self.err(f"name expected, found `{str(self.cur.v).strip() or 'end of line'}`")
        self.i += 1
        return self.t[self.i - 1].v

    def nls(self):
        while self.cur.k == "nl":
            self.i += 1

    def end(self):
        if self.cur.k == "nl":
            self.i += 1
        elif not self.at("}") and self.cur.k != "eof":
            self.err(f"end of statement expected, found `{self.cur.v}`", "one statement per line")

    def peek(self, k=1):
        return self.t[min(self.i + k, len(self.t) - 1)]

    # -- program
    def program(self):
        out = []
        self.nls()
        while self.cur.k != "eof":
            out.append(self.decl())
            self.nls()
        return out

    def decl(self):
        p = self.cur.pos
        if self.eat("import"):
            if self.cur.k != "str":
                self.err("quoted path expected")
            v = self.cur.v
            self.i += 1
            self.end()
            return N("import", p, path=v)
        if self.eat("const"):
            name = self.ident()
            ty = self.type() if self.eat(":") else None
            self.need("=")
            e = self.expr()
            self.end()
            return N("const", p, name=name, ty=ty, e=e)
        if self.eat("type"):
            name = self.ident()
            self.need("=")
            ty = self.type()
            self.end()
            return N("type", p, name=name, ty=ty)
        if self.eat("struct"):
            name = self.ident()
            return N("struct", p, name=name, fields=self.fields("{", "}"))
        if self.eat("enum"):
            name = self.ident()
            self.need("{")
            vs = []
            self.nls()
            while not self.at("}"):
                vp = self.cur.pos
                vn = self.ident()
                fs = []
                if self.at("("):
                    fs = self.fields("(", ")")
                vs.append((vn, fs, vp))
                self.eat(",")
                self.nls()
            self.need("}")
            return N("enum", p, name=name, variants=vs)
        at = self.eat("atomic")
        durable = self.cur.k == "id" and self.cur.v == "keep" and self.peek().k == "kw" and self.peek().v == "var"
        if durable:
            self.i += 1
        if at or self.at("var"):
            self.need("var")
            name = self.ident()
            ty = self.type() if self.eat(":") else None
            self.need("=")
            e = self.expr()
            self.end()
            if ty is None:
                raise BorneError("E010", "a global variable must declare its type", p, f"write: var {name}: u32 = ...")
            return N("global", p, name=name, ty=ty, e=e, atomic=at, keep=durable)
        flags, caps, denies = set(), [], []
        while self.at("trusted", "interrupt", "export", "extern"):
            flags.add(self.cur.v)
            self.i += 1
            if self.t[self.i - 1].v == "trusted" and self.eat("("):
                while not self.at(")"):
                    caps.append(self.ident())
                    self.eat(",")
                self.need(")")
        if self.eat("fn"):
            name = self.ident()
            tps = []
            if self.eat("["):
                while not self.at("]"):
                    tps.append(self.ident())
                    self.eat(",")
                self.need("]")
            self.need("(")
            ps = []
            while not self.at(")"):
                pp = self.cur.pos
                m = self.eat("mut")
                pn = self.ident()
                self.need(":")
                ps.append((pn, self.type(), m, pp))
                if not self.at(")"):
                    self.need(",")
            self.need(")")
            ret = self.type() if self.eat("->") else None
            dec = None
            if self.cur.k == "id" and self.cur.v == "decreases":
                self.i += 1
                dec = self.ident()
            within = None
            if self.cur.k == "id" and self.cur.v == "within":
                self.i += 1
                within = self.expr()
            only = []
            if self.cur.k == "id" and self.cur.v == "from":
                self.i += 1
                only.append(self.ident())
                while self.eat(","):
                    only.append(self.ident())
            if self.cur.k == "id" and self.cur.v == "denies":
                self.i += 1
                denies.append(self.ident())
                while self.eat(","):
                    denies.append(self.ident())
            body = None
            if "extern" in flags:
                self.end()
            else:
                body = self.block()
            return N(
                "fn",
                p,
                name=name,
                params=ps,
                ret=ret,
                body=body,
                flags=flags,
                tparams=tps,
                dec=dec,
                within=within,
                from_=only,
                caps=caps,
                denies=denies,
                endpos=self.t[self.i - 1].pos,
            )
        self.err(
            f"declaration expected, found `{self.cur.v}`",
            "at file level: import, const, type, struct, enum, var, atomic var, fn",
        )

    def fields(self, o, c):
        self.need(o)
        fs = []
        self.nls()
        while not self.at(c):
            p = self.cur.pos
            if o == "(" and not (self.cur.k == "id" and self.peek().v == ":"):
                fs.append((f"_{len(fs)}", self.type(), p))
            else:
                fn = self.ident()
                self.need(":")
                fs.append((fn, self.type(), p))
            self.eat(",")
            self.nls()
        self.need(c)
        return fs

    # -- types
    def type(self):
        p = self.cur.pos
        if self.eat("?"):
            return N("topt", p, t=self.type())
        if self.eat("secret"):
            return N("tsecret", p, t=self.type())
        if self.eat("["):
            if self.eat("]"):
                return N("tslice", p, t=self.type())
            n = self.expr()
            self.need("]")
            return N("tarr", p, n=n, t=self.type())
        nx = self.peek()
        if self.cur.k == "id" and not (nx.k == "op" and nx.v in ("..", "..=", "+", "-", "*", "/")):
            return N("tname", p, name=self.ident())
        lo = self.binary(4)
        if self.at("..", "..="):
            inc = self.cur.v == "..="
            self.i += 1
            return N("trange", p, lo=lo, hi=self.binary(4), inc=inc)
        self.err("type expected", "examples: u8, 0..100, [16]u32, []u8, ?i32, str")

    # -- instructions
    def block(self):
        p = self.need("{").pos
        out = []
        self.nls()
        while not self.at("}"):
            if self.cur.k == "eof":
                self.err("missing `}`", f"block opened on line {p[1]}")
            out.append(self.stmt())
            self.nls()
        self.need("}")
        return N("block", p, body=out)

    def stmt(self):
        p = self.cur.pos
        if self.at("let", "var"):
            mut = self.cur.v == "var"
            self.i += 1
            name = self.ident()
            ty = self.type() if self.eat(":") else None
            self.need("=")
            e = self.expr()
            self.end()
            return N("let", p, name=name, ty=ty, e=e, mut=mut)
        if self.at("if"):
            return self.if_()
        if self.eat("while"):
            c = self.expr()
            return N("while", p, c=c, body=self.block())
        if self.eat("for"):
            a = self.ident()
            b = None
            if self.eat(","):
                b = self.ident()
            self.need("in")
            rev = False
            if self.cur.k == "id" and self.cur.v == "reversed":
                rev = True
                self.i += 1
            e = self.expr()
            hi = step = None
            inc = False
            if self.at("..", "..="):
                inc = self.cur.v == "..="
                self.i += 1
                hi = self.expr()
                if self.cur.k == "id" and self.cur.v == "step":
                    self.i += 1
                    step = self.expr()
            return N("for", p, a=a, b=b, e=e, hi=hi, inc=inc, step=step, rev=rev, body=self.block())
        if self.at("match"):
            m = self.match_()
            self.end()
            return m
        if self.at("return", "break", "continue"):
            s = self.jump()
            self.end()
            return s
        if self.eat("prove"):
            e = self.expr()
            self.end()
            return N("prove", p, e=e)
        if self.at("{"):
            return self.block()
        e = self.expr()
        if self.at("=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>="):
            op = self.cur.v[:-1]
            self.i += 1
            r = self.expr()
            self.end()
            return N("assign", p, lv=e, op=op, e=r)
        self.end()
        return N("expr", p, e=e)

    def jump(self):
        p = self.cur.pos
        k = self.cur.v
        self.i += 1
        if k == "return":
            e = None if (self.cur.k == "nl" or self.at("}", ")", ",", "]")) else self.expr()
            return N("return", p, e=e)
        return N(k, p)

    def if_(self):
        p = self.need("if").pos
        bind = None
        if self.eat("let"):
            bind = self.ident()
            self.need("=")
        c = self.expr(noelse=True)
        th = self.block()
        el = None
        j = self.i
        while self.t[j].k == "nl":
            j += 1
        if self.t[j].k == "kw" and self.t[j].v == "else":
            self.i = j + 1
            el = N("block", self.cur.pos, body=[self.if_()]) if self.at("if") else self.block()
        return N("if", p, bind=bind, c=c, th=th, el=el)

    def match_(self):
        p = self.need("match").pos
        e = self.expr(noelse=True)
        self.need("{")
        arms = []
        self.nls()
        while not self.at("}"):
            ap = self.cur.pos
            pats = []
            if self.eat("else"):
                pats = None
            else:
                while True:
                    pats.append(self.pattern())
                    if not self.eat(","):
                        break
            self.need("=>")
            if self.at("{"):
                b = self.block()
                self.eat(",")
            else:
                s = self.stmt()
                b = N("block", s.pos, body=[s])
            arms.append((pats, b, ap))
            self.nls()
        self.need("}")
        return N("match", p, e=e, arms=arms)

    def pattern(self):
        p = self.cur.pos
        if self.cur.k == "str":
            v = self.cur
            self.i += 1
            return N("pstr", p, v=unesc(v.v, p))
        if self.cur.k == "id" and self.peek().v == "." and self.peek(2).k == "id":
            en = self.ident()
            self.need(".")
            vn = self.ident()
            bs = None
            if self.eat("("):
                bs = []
                while not self.at(")"):
                    bs.append(self.ident())
                    self.eat(",")
                self.need(")")
            return N("pvar", p, enum=en, v=vn, binds=bs)
        lo = self.binary(4)
        hi = None
        inc = False
        if self.at("..", "..="):
            inc = self.cur.v == "..="
            self.i += 1
            hi = self.binary(4)
        return N("pint", p, lo=lo, hi=hi, inc=inc)

    # -- expressions
    def expr(self, noelse=False):
        e = self.or_()
        if not noelse and self.at("else"):
            p = self.need("else").pos
            if self.at("return", "break", "continue"):
                h = N("block", self.cur.pos, body=[self.jump()])
            elif self.at("{"):
                h = self.block()
            else:
                x = self.expr()
                h = N("block", x.pos, body=[N("expr", x.pos, e=x)])
            e = N("else", p, e=e, h=h)
        return e

    def or_(self):
        e = self.and_()
        while self.at("or"):
            p = self.need("or").pos
            e = N("or", p, a=e, b=self.and_())
        return e

    def and_(self):
        e = self.not_()
        while self.at("and"):
            p = self.need("and").pos
            e = N("and", p, a=e, b=self.not_())
        return e

    def not_(self):
        if self.at("not"):
            p = self.need("not").pos
            return N("not", p, e=self.not_())
        return self.cmp()

    def cmp(self):
        e = self.binary(0)
        out = None
        while self.at(*CMP):
            op = self.cur
            self.i += 1
            r = self.binary(0)
            c = N("cmp", op.pos, op=op.v, a=e, b=r)
            out = c if out is None else N("and", op.pos, a=out, b=c)
            e = r
        return out or e

    def binary(self, lv):
        if lv == len(BIN):
            return self.unary()
        e = self.binary(lv + 1)
        while self.at(*BIN[lv]):
            op = self.cur
            self.i += 1
            e = N("bin", op.pos, op=op.v, a=e, b=self.binary(lv + 1))
        return e

    def unary(self):
        p = self.cur.pos
        if self.eat("-"):
            e = self.unary()
            if e.k in ("int", "float"):
                return N(e.k, p, v=-e.v)
            return N("neg", p, e=e)
        if self.eat("~"):
            return N("inv", p, e=self.unary())
        return self.postfix()

    def postfix(self):
        e = self.atom()
        while True:
            p = self.cur.pos
            if self.eat("."):
                e = N("field", p, e=e, name=self.ident())
            elif self.at("["):
                self.i += 1
                lo = None
                if not self.at("..", "..="):
                    lo = self.expr()
                if self.at("..", "..="):
                    inc = self.cur.v == "..="
                    self.i += 1
                    hi = None if self.at("]") else self.expr()
                    self.need("]")
                    e = N("slice", p, e=e, lo=lo, hi=hi, inc=inc)
                else:
                    self.need("]")
                    e = N("index", p, e=e, i=lo)
            elif self.at("("):
                self.i += 1
                args = []
                while not self.at(")"):
                    nm = None
                    if self.cur.k == "id" and self.peek().k == "op" and self.peek().v == ":":
                        nm = self.ident()
                        self.need(":")
                    m = self.eat("mut")
                    if e.k == "name" and e.name in ("wrap", "clamp", "fit") and len(args) == 1:
                        a = self.type()
                    else:
                        a = self.expr()
                    args.append((nm, m, a))
                    if not self.at(")"):
                        self.need(",")
                self.need(")")
                e = N("call", p, f=e, args=args)
            else:
                return e

    def atom(self):
        t = self.cur
        p = t.pos
        if t.k in ("int", "float"):
            self.i += 1
            return N(t.k, p, v=t.v)
        if t.k == "str":
            self.i += 1
            return interp(t.v, p)
        if t.k == "id":
            self.i += 1
            return N("name", p, name=t.v)
        if self.eat("("):
            e = self.expr()
            self.need(")")
            return e
        if self.at("true", "false"):
            self.i += 1
            return N("bool", p, v=t.v == "true")
        if self.at("none", "zero"):
            self.i += 1
            return N(t.v, p)
        if self.at("if"):
            return self.if_()
        if self.at("match"):
            return self.match_()
        if self.eat("["):
            if self.at("]"):
                self.err("empty array not allowed")
            es = [self.expr()]
            if self.cur.k == "id" and self.cur.v == "repeat":
                self.i += 1
                n = self.expr()
                self.need("]")
                return N("repeat", p, e=es[0], n=n)
            while self.eat(","):
                if self.at("]"):
                    break
                es.append(self.expr())
            self.need("]")
            return N("array", p, es=es)
        self.err(f"expression expected, found `{str(t.v).strip() or 'end of line'}`")


def unesc(s, pos):
    out = bytearray()
    i = 0
    while i < len(s):
        c = s[i]
        if c == "\\":
            i += 1
            if s[i] == "x":
                out.append(int(s[i + 1 : i + 3], 16))
                i += 2
            elif s[i] in ESC:
                out.append(ESC[s[i]])
            else:
                raise BorneError("E001", f"unknown escape \\{s[i]}", pos)
        elif c in "{}" and s[i : i + 2] in ("{{", "}}"):
            out.append(ord(c))
            i += 1
        else:
            out += c.encode()
        i += 1
    return bytes(out)


def interp(s, pos):
    """ "x = {x}" -> an `interp` node; a text without braces -> a `str` node."""
    parts, i, last = [], 0, 0
    while i < len(s):
        if s[i] == "\\":
            i += 2
            continue
        if s[i : i + 2] in ("{{", "}}"):
            i += 2
            continue
        if s[i] == "{":
            if i > last:
                parts.append(N("str", pos, v=unesc(s[last:i], pos)))
            j = scan_brace(s, i)
            if j is None:
                raise BorneError("E001", "`{` is never closed in this text", pos, "write {{ for a literal brace")
            ps = Parser(lex(s[i + 1 : j - 1].replace('\\"', '"'), pos[0], pos[1], pos[2] + i + 2))
            parts.append(ps.expr())
            if ps.cur.k != "nl":
                ps.err("invalid expression inside the text")
            i = last = j
            continue
        i += 1
    if not parts:
        return N("str", pos, v=unesc(s, pos))
    if last < len(s):
        parts.append(N("str", pos, v=unesc(s[last:], pos)))
    return N("interp", pos, parts=parts)


def walk(n, f):
    """Walks a whole tree."""
    if isinstance(n, N):
        f(n)
        for a, b in n.__dict__.items():
            if a not in ("k", "pos"):
                walk(b, f)
    elif isinstance(n, (list, tuple)):
        for x in n:
            walk(x, f)
