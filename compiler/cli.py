"""borne: the command line of the Borne compiler."""

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from backend import Backend, find_driver
from gen import Gen
from syntax import BorneError, Parser, lex

VERSION = "0.1.0"
OK, REFUSED, BAD_USAGE, NO_BACKEND, INTERRUPTED = 0, 1, 2, 3, 130
COMPILER_STACK = 256 << 20  # the compiler recurses as deep as the programs it reads

COMMANDS = {
    "check": "check every proof, without producing a binary",
    "build": "compile (-o output)",
    "run": "compile and run",
    "fix": "remove the `else` clauses the compiler knows are useless",
    "audit": "list trusted functions, proofs and maximum stack",
}


# ---------------------------------------------------------------- reading the program


def load(path, sources, decls, pos=("?", 0, 0)):
    """Adds the declarations of `path` and of everything it imports. `sources` maps each file to its lines."""
    path = os.path.realpath(path)
    if path in sources:
        return
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        raise BorneError("E100", f"file not found: {path}", pos)
    sources[path] = text.split("\n")
    for d in Parser(lex(text, path)).program():
        if d.k == "import":
            load(find_import(path, d.path), sources, decls, d.pos)
        else:
            decls.append(d)


def find_import(importer, name):
    """Next to the importing file first, then in the library, the self-hosted compiler and the root."""
    places = [os.path.dirname(importer), os.path.join(ROOT, "std"), os.path.join(ROOT, "self"), ROOT]
    for place in places:
        if os.path.exists(os.path.join(place, name)):
            return os.path.join(place, name)
    return os.path.join(places[0], name)


def analyse(path, sources, options):
    """Parses and proves the program. Returns the generator and its LLVM IR; proof failures are in generator.errors."""
    decls, std = [], os.path.join(ROOT, "std")
    load(os.path.join(std, "core.bn" if options.freestanding else "host.bn"), sources, decls)
    load(path, sources, decls)
    if any(d.k == "global" and d.keep for d in decls):
        load(os.path.join(std, "keep.bn"), sources, decls)
        if not options.freestanding:
            load(os.path.join(std, "keep_host.bn"), sources, decls)
    gen = Gen(decls, verify=options.verify, freestanding=options.freestanding)
    return gen, gen.run()


# ---------------------------------------------------------------- reporting


def print_diagnostics(errors, sources, as_json, kind="error"):
    errors = sorted(errors, key=lambda e: e.pos)
    if as_json:
        print(
            json.dumps(
                [
                    {
                        "code": e.code,
                        "message": e.msg,
                        "file": os.path.relpath(e.pos[0]),
                        "line": e.pos[1],
                        "column": e.pos[2],
                        "help": e.help,
                    }
                    for e in errors
                ],
                ensure_ascii=False,
                indent=1,
            )
        )
        return
    for e in errors:
        path, line, column = e.pos
        lines = sources.get(path) or []
        shown = path if path == "?" else os.path.relpath(path)
        print(f"{kind}[{e.code}] {e.msg}\n  --> {shown}:{line}:{column}", file=sys.stderr)
        if 0 < line <= len(lines):
            print(f"   {line} | {lines[line - 1]}\n   {' ' * len(str(line))} | {' ' * (column - 1)}^", file=sys.stderr)
        if e.help:
            print(f"   help: {e.help}", file=sys.stderr)
        print(file=sys.stderr)
    print(f"{len(errors)} {kind}{'s' if len(errors) != 1 else ''}", file=sys.stderr)


def max_stack(gen, usage_file):
    """Deepest stack below each function: longest path in the call graph, where `decreases` bounds each cycle."""
    frame = {}
    with open(usage_file) as f:
        for line in f:
            cells = line.rstrip().split("\t")
            if len(cells) >= 2:
                frame[cells[0].split(":")[-1].replace("bn.main", "main")] = int(cells[1])

    def frame_of(name):  # generic functions have one frame per instance
        return max([size for f, size in frame.items() if f == name or f.startswith(name + "[")] or [0]) + 8

    def turns(cycle):  # how many times the measure can decrease
        measures = [gen.fns[f] for f in cycle if gen.fns[f].dec]
        if not measures:
            return 1
        types = [next(p[1] for p in gen.sig(f)[0] if p[0] == f.dec) for f in measures]
        return max(t.hi for t in types) - min(t.lo for t in types) + 1

    depth = {}

    def depth_of(name):
        if name in depth:
            return depth[name]
        cycle = gen.scc[name]
        group = cycle or {name}
        for f in group:
            depth[f] = 0
        own = max(frame_of(f) for f in group) * (turns(group) if cycle else 1)
        total = own + max([depth_of(callee) for f in group for callee in gen.calls[f] if callee not in group] or [0])
        for f in group:
            depth[f] = total
        return total

    return {f: depth_of(f) for f in gen.fns}


def print_audit(gen, sources, usage_file):
    functions = list(gen.fns.values())
    trusted = sorted((f for f in functions if "trusted" in f.flags), key=lambda f: f.pos)
    length = lambda f: f.endpos[1] - f.pos[1] + 1
    code_lines = sum(1 for lines in sources.values() for l in lines if l.strip() and not l.strip().startswith("//"))
    trusted_lines = sum(map(length, trusted))
    row = lambda title, text: print(f"{title:<16}: {text}")

    row("Proofs", ", ".join(f"{n} {kind}" for kind, n in gen.proofs.items()))
    row("Code", f"{code_lines} lines, {len(functions)} functions")
    row("Trusted zone", f"{len(trusted)} functions, {trusted_lines} lines ({100 * trusted_lines / code_lines:.1f} %)")
    for f in trusted:
        print(f"    {os.path.relpath(f.pos[0])}:{f.pos[1]}  {f.name} ({length(f)} lines)")
    capabilities = {}
    for f in trusted:
        for c in f.caps:
            capabilities.setdefault(c, []).append(f.name)
    for c in sorted(capabilities):
        row(f"Capability {c}", ", ".join(capabilities[c]))
    for f in functions:
        if f.denies:
            row("Isolated", f"{f.name} never reaches {', '.join(f.denies)}")
    for f in functions:
        if f.within is not None and f.name in gen.insts:
            row("Proven time", f"{f.name}, at most {gen.duration(f.name)[0]} steps (limit {gen.cint(f.within)})")
    for f in functions:
        if f.from_:
            row("Dependencies", f"{f.name} depends only on {', '.join(f.from_)}")
    reveals = sorted(set(gen.reveals))
    row("Declassified", f"{len(reveals)} (reveal)")
    for p in reveals:
        print(f"    {os.path.relpath(p[0])}:{p[1]}")
    depth = max_stack(gen, usage_file)
    for f in functions:
        if f.name == "main" or f.flags & {"interrupt", "export"}:
            row("Maximum stack", f"{depth[f.name]} bytes from {f.name}")


# ---------------------------------------------------------------- commands

USELESS_ELSE = re.compile(r"else (?:return(?: \w+)?|break|continue|-?'?[\w]+'?)")


def fix(gen, sources):
    removed, touched = 0, set()
    for w in sorted(gen.warnings, key=lambda w: w.pos, reverse=True):  # from the end, so positions stay valid
        path, line, column = w.pos
        text = sources[path][line - 1]
        found = USELESS_ELSE.match(text[column - 1 :])
        if not found or "else" not in w.msg:
            continue
        sources[path][line - 1] = text[: column - 1].rstrip() + text[column - 1 + found.end() :]
        removed += 1
        touched.add(path)
    for path in touched:
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(sources[path]))
    print(f"{removed} `else` removed")
    return OK


def compile_program(gen, ir, sources, options):
    """build, run and audit: everything that needs LLVM."""
    driver = find_driver()
    if not driver:
        print("clang not found. Install it, or: pip install ziglang", file=sys.stderr)
        return NO_BACKEND
    backend = Backend(driver, options.target, options.cpu, options.freestanding)
    name = os.path.splitext(os.path.basename(options.file))[0]
    with tempfile.TemporaryDirectory(prefix="borne") as workdir:
        ir_path = os.path.join(workdir, "m.ll")
        with open(ir_path, "w", encoding="utf-8") as f:
            f.write(ir)
        if options.command == "build":
            out = options.output or name + (".o" if options.freestanding else backend.exe_suffix)
        elif options.command == "run":
            out = os.path.join(workdir, "a" + (backend.exe_suffix or ".out"))
        else:
            out = os.path.join(workdir, "a.o")
        failure = backend.compile(ir_path, out, name, workdir, stack_usage=options.command == "audit")
        if failure:
            print(f"internal compiler error (LLVM):\n{failure[:3000]}", file=sys.stderr)
            return NO_BACKEND
        if options.command == "run":
            return subprocess.run([out]).returncode
        if options.command == "audit":
            print_audit(gen, sources, os.path.splitext(out)[0] + ".su")
    return OK


def run_command(options):
    sources, here = {}, (os.path.realpath(options.file), 1, 1)
    try:
        gen, ir = analyse(options.file, sources, options)
    except BorneError as e:
        print_diagnostics([e], sources, options.json)
        return REFUSED
    except RecursionError:
        print_diagnostics(
            [BorneError("E010", "expression nested too deep", here, "split it into steps")], sources, options.json
        )
        return REFUSED
    if options.command in ("build", "run") and not options.freestanding and "main" not in gen.fns:
        gen.errors.append(BorneError("E100", "missing main function", here, "add: fn main() { ... }"))
    if options.command == "fix":
        return fix(gen, sources)
    if gen.errors:
        print_diagnostics(gen.errors, sources, options.json)
        return REFUSED
    if gen.warnings and not options.json:
        print_diagnostics(gen.warnings, sources, False, "warning")
    if options.emit_ir:
        print(ir)
        return OK
    if options.command == "check":
        checks = gen.proofs["runtime checks"]
        print(
            "[]"
            if options.json
            else f"OK: {sum(gen.proofs.values()) - checks} proofs, {checks} runtime checks requested by `else`"
        )
        return OK
    return compile_program(gen, ir, sources, options)


def version():
    driver = find_driver()
    return (
        f"borne {VERSION}\n{platform.system()} {platform.machine()}, Python {platform.python_version()}, "
        f"{' '.join(driver) if driver else 'no clang found'}"
    )


def parse_arguments(argv):
    p = argparse.ArgumentParser(
        prog="borne",
        description="The Borne compiler.",
        allow_abbrev=False,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="commands:\n" + "\n".join(f"  {c:<7} {d}" for c, d in COMMANDS.items()),
    )
    p.add_argument("--version", action="version", version=version())
    p.add_argument("command", choices=COMMANDS, metavar="command")
    p.add_argument("file", help="the program, a .bn file")
    p.add_argument("-o", dest="output", help="output file (build)")
    p.add_argument("--json", action="store_true", help="errors as JSON, for tools")
    p.add_argument("--emit-ir", action="store_true", help="print the LLVM IR and stop")
    p.add_argument("--verify", action="store_true", help="recheck every proof at run time (tests the compiler)")
    p.add_argument("--freestanding", action="store_true", help="no host system: a kernel, as a .o")
    p.add_argument("--target", help="another system, through zig (aarch64-linux-musl, x86_64-windows-gnu...)")
    p.add_argument("--cpu", help="target CPU (default: native, or x86-64-v2 when freestanding)")
    return p.parse_args(argv)


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles
    options = parse_arguments(sys.argv[1:])
    # A thread of its own gives the compiler the same large stack on every system.
    sys.setrecursionlimit(20000)
    threading.stack_size(COMPILER_STACK)
    status = [NO_BACKEND]

    def work():
        status[0] = run_command(options)

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    try:
        while worker.is_alive():
            worker.join(0.5)
    except KeyboardInterrupt:
        return INTERRUPTED
    return status[0]


if __name__ == "__main__":
    sys.exit(main())
