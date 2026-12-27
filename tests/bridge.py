"""What the tests of the studio share: the compiler written in Borne, seen through studio_bridge.bn, and programs to feed it."""

import json
import os
import re
import subprocess
import sys
import tempfile

import refusals

HERE = os.path.dirname(os.path.abspath(__file__))
BORNE = HERE + "/../borne"
EXAMPLES = HERE + "/../examples/"
# hardware, 128-bit integers and very large arrays only exist in the reference compiler
BEYOND_STUDIO = re.compile(r"trusted|secret|atomic|interrupt|extern|mem_|port_|asm|reveal|embed|u128|i128|3000000")


def run(bridge, mode, source):
    """(exit status, output) of one program; the status is "stuck" after a minute. studio_bridge.bn lists the modes."""
    try:
        done = subprocess.run([bridge], input=(mode + source).encode(), capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        return "stuck", ""
    return done.returncode, done.stdout.decode("utf-8", "replace")


def studio(bridge, source):
    """([(code, line)], output) according to the studio, every proof being rechecked."""
    status, output = run(bridge, "v", source)
    if status != 0:
        return [("CRASH", status)], output
    errors = re.findall(r"^E(\d+) (\d+):", output, re.M) if re.match(r"E\d+ \d+:", output) else []
    return [(f"E{int(code):03}", int(line)) for code, line in errors], output


def reference(source):
    """The same, according to the reference compiler."""
    path = tempfile.mktemp(".bn")
    with open(path, "w") as f:
        f.write(source)
    done = subprocess.run([BORNE, "check", path, "--json"], capture_output=True, text=True)
    errors = json.loads(done.stdout) if done.returncode else []
    output = b"" if errors else subprocess.run([BORNE, "run", path], capture_output=True).stdout
    os.remove(path)
    return [(e["code"], e["line"]) for e in errors], output.decode("utf-8", "replace")


def trim(bridge, source):
    """(program, removed lines): random programs lose the lines the studio refuses, as its proofs are slightly weaker."""
    lines, removed = source.split("\n"), 0
    for _ in range(25):
        errors, _output = studio(bridge, "\n".join(lines))
        if not errors or errors[0][0] == "CRASH":
            break
        for _code, number in errors:
            line = lines[number - 1].strip()
            removed += 1
            if line.startswith("if fuel") or line.startswith(("}", "fn")) and not line.startswith("} else"):
                continue
            if line.startswith("} else"):
                lines[number - 1] = "} else {"
            elif line.endswith("{"):
                loop = line.startswith(("while", "for"))
                lines[number - 1] = f"  for z{number} in 0..3 {{" if loop else "  if gj > 1 {"
            else:
                lines[number - 1] = ""
    return "\n".join(lines), removed


def generate(script, seed, size):
    """The program a fuzzer draws from this seed, or None if it did not manage to finish one."""
    path = tempfile.mktemp(".bn")
    command = ["timeout", "-k", "1", "40", sys.executable, f"{HERE}/{script}", str(seed), str(size)]
    subprocess.run(command, capture_output=True, start_new_session=True, env={**os.environ, "FUZZ_SAVE": path})
    if not os.path.exists(path):
        return None
    with open(path) as f:
        source = f.read()
    os.remove(path)
    return source


def corpus():
    """{title: [(name, program)]}: hand-written programs, without what only the kernel can use."""
    complete = lambda source: source if "fn main" in source else source + "\nfn main() { }"
    with open(HERE + "/../README.md", encoding="utf-8") as f:
        documented = re.findall(r"```borne[^\n]*\n(.*?)```", f.read(), re.S)
    sets = {
        "traps": [(name, complete(source)) for _code, name, source in refusals.TRAPS],
        "sound programs": [(name, complete(source)) for name, source in refusals.SOUND],
        "documentation": [(f"example {i}", complete(source)) for i, source in enumerate(documented)],
        "examples": [(name, open(EXAMPLES + name).read()) for name in sorted(os.listdir(EXAMPLES))],
    }
    return {title: [p for p in programs if not BEYOND_STUDIO.search(p[1])] for title, programs in sets.items()}
