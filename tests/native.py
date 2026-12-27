"""The studio's machine code against its interpreter: same programs, same results.
Usage: native.py bridge [count] [first seed] [lines per seed]"""

import glob
import os
import re
import sys

from bridge import HERE, corpus, generate, run, trim


def programs(bridge, count, first, size):
    for path in sorted(glob.glob(HERE + "/../programs/*.bn")):
        yield os.path.basename(path), open(path).read()
    for several in corpus().values():
        yield from several
    for i in range(1, count + 1):
        for script in ("fuzz.py", "fuzz_flow.py"):
            program = generate(script, first + i, size)
            if program:
                yield f"{script} {i}", trim(bridge, program)[0]


def main():
    bridge = sys.argv[1]
    count, first, size = (int(sys.argv[i]) if len(sys.argv) > i else d for i, d in ((2, 20), (3, 90000), (4, 25)))
    bad = done = translated = functions = 0
    for name, program in programs(bridge, count, first, size):
        status, output = run(bridge, "r", program)
        native_status, native_output = run(bridge, "J", program)
        if re.match(r"E\d+ ", output) or "TOO LONG" in output + native_output:
            continue
        done += 1
        summary = re.search(r"NATIVE (\d+) functions out of (\d+), .*\n", native_output)
        if summary:
            translated += int(summary[1])
            functions += int(summary[2])
            native_output = native_output.replace(summary[0], "")
        if (status, output) != (native_status, native_output):
            bad += 1
            with open(f"/tmp/native_{bad}.bn", "w") as f:
                f.write(program)
            pairs = zip(output.split("\n"), native_output.split("\n"))
            print("DIFFERENCE", name, native_status, next((pair for pair in pairs if pair[0] != pair[1]), "length"))
    print(f"{done} programs, {bad} difference(s); {translated} functions out of {functions} translated to machine code")
    sys.exit(bad > 0)


if __name__ == "__main__":
    main()
