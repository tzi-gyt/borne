"""Randomly damaged programs: the studio compiler must neither crash, nor loop, nor let a false proof through.
Usage: mutants.py bridge [count] [seed] [compare]   (`compare`: also checks the verdict of the reference compiler)"""

import glob
import os
import random
import re
import subprocess
import sys
import tempfile

H = os.path.dirname(os.path.abspath(__file__))
exe = sys.argv[1]
n = int(sys.argv[2]) if len(sys.argv) > 2 else 5000
seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1
both = len(sys.argv) > 4
R = random.Random(seed)
doc = open(H + "/../README.md", encoding="utf-8").read()
base = [
    open(f, encoding="utf-8").read()
    for f in glob.glob(H + "/../programs/*.bn") + glob.glob(H + "/../examples/*.bn")
    if "sort.bn" not in f
]
base += [c for c in re.findall(r"```borne[^\n]*\n(.*?)```", doc, re.S) if "trusted" not in c and "secret" not in c]
if both:
    base = [b for b in base if "draw_" not in b and "next_frame" not in b]
words = re.findall(r"\w+|[^\w\s]+", "\n".join(base))
tok = re.compile(r"\s+|\w+|[^\w\s]")


def mutate(s):
    t = tok.findall(s)
    for _ in range(R.choice([1, 1, 1, 2, 3, 8])):
        i = R.randrange(len(t))
        k = R.randrange(9)
        if k == 0:
            del t[i]
        elif k == 1:
            t[i] = R.choice(words)
        elif k == 2:
            t.insert(i, t[i])
        elif k == 3:
            j = R.randrange(len(t))
            t[i], t[j] = t[j], t[i]
        elif k == 4:
            t[i] = R.choice(
                [
                    "0",
                    "1",
                    "-1",
                    "255",
                    "256",
                    "4294967296",
                    "9223372036854775807",
                    "18446744073709551615",
                    "99999999999999999999999999999999999999999",
                    "0..0",
                    "''",
                    "'",
                    '"',
                    "{{",
                    "\\",
                    "é",
                    "\x00",
                    "«",
                ]
            )
        elif k == 5:
            del t[i:]
        elif k == 6:
            t.insert(i, R.choice(["(", "[", "{", "not ", "-", "?", "else ", "clamp("]) * R.choice([1, 3, 300]))
        elif k == 7:  # nudge a number
            c = [q for q, x in enumerate(t) if x.isdigit()]
            if c:
                q = R.choice(c)
                t[q] = str(max(int(t[q]) + R.choice([-1, 1, 2]), 0))
        else:  # change a comparison or an operation
            c = [q for q, x in enumerate(t) if x in "<>+-*/%"]
            if c:
                t[R.choice(c)] = R.choice(["<", ">", "+", "-", "*", "/", "%"])
        if not t:
            t = ["x"]
    return "".join(t)


bad = ok = lax = strict = 0
for k in range(n):
    s = mutate(R.choice(base))
    m = R.choice("cv") if not both else "v"
    try:
        p = subprocess.run([exe], input=(m + s).encode("utf-8", "replace"), capture_output=True, timeout=60)
        out = p.stdout.decode("utf-8", "replace")
        err = p.returncode != 0 or "false proof" in out
    except subprocess.TimeoutExpired:
        err, out = True, "stuck"
    if err:
        bad += 1
        open(f"/tmp/mutant_{seed}_{k}.bn", "w").write(m + s)
        print("PROBLEM", k, out[-200:])
    refused = bool(re.match(r"E\d+ ", out))
    ok += not refused
    if both and not err and "file not found" not in out:
        f = tempfile.mktemp(".bn")
        open(f, "w").write(s)
        q = subprocess.run([H + "/../borne", "check", f], capture_output=True, text=True)
        os.remove(f)
        theirs = q.returncode != 0
        if theirs and not refused and "no main" not in out:
            lax += 1
            open(f"/tmp/lax_{seed}_{k}.bn", "w").write(s)
            print("TOO LAX", k, q.stdout[:300])
        if refused and not theirs:
            strict += 1
            open(f"/tmp/strict_{seed}_{k}.bn", "w").write(s)
            print("TOO STRICT", k, out[:160])
print(
    f"{n} damaged programs: {ok} accepted, {bad} problem(s)"
    + (f", {lax} wrongly accepted, {strict} wrongly refused" if both else "")
)
sys.exit(bad > 0)
