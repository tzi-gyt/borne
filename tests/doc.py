"""Compiles every ```borne example of README.md; `refused=CODE` must be refused with that code."""

import json
import os
import re
import subprocess
import sys

r = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
bad = n = 0
for info, code in re.findall(
    r"```borne([^\n]*)\n(.*?)```", open(os.path.join(r, "README.md"), encoding="utf-8").read(), re.S
):
    n += 1
    p = f"/tmp/doc{os.getpid()}.bn"
    open(p, "w").write(code)
    m = re.search(r"refused=(\w+)", info)
    if m:
        o = subprocess.run([r + "/borne", "check", p, "--json"], capture_output=True, text=True)
        ok = [e["code"] for e in json.loads(o.stdout)] == [m.group(1)]
        out = o.stdout
    else:
        o = subprocess.run([r + "/borne", "run", p, "--verify"], capture_output=True, text=True)
        ok = o.returncode == 0 and "error" not in o.stderr
        out = o.stdout + o.stderr
    if not ok or "-v" in sys.argv:
        print(f"--- example {n} {'ok' if ok else 'FAILED'}\n{out}")
    bad += not ok
    os.remove(p)
print(f"{n} examples, {bad} failure(s)")
sys.exit(bad > 0)
