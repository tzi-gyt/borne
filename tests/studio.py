"""Compares the compiler written in Borne (the studio's) with the reference compiler: same refusals, same results.
Usage: studio.py bridge [fuzz seeds] [lines per seed] [first seed]"""

import sys

from bridge import BEYOND_STUDIO, corpus, generate, reference, studio, trim


def difference(name, program, bridge):
    """None when both compilers agree, otherwise a sentence that says how they differ."""
    errors, output = reference(program)
    studio_errors, studio_output = studio(bridge, program)
    if bool(errors) != bool(studio_errors):
        return (
            f"{name}: reference {errors[:3]}; studio {studio_errors[:3]} {studio_output[:200] if studio_errors else ''}"
        )
    if errors and errors[0][0] != studio_errors[0][0]:
        return f"{name}: different codes, reference {errors[:3]}; studio {studio_errors[:3]}"
    if not errors and output != studio_output:
        a, b = output.split("\n"), studio_output.split("\n")
        d = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        return f"{name}: different output, line {d + 1}: {a[d:d + 1]} against {b[d:d + 1]}"
    return None


def main():
    bridge = sys.argv[1]
    seeds, size, first = (int(sys.argv[i]) if len(sys.argv) > i else d for i, d in ((2, 0), (3, 25), (4, 70000)))
    sets = corpus()
    for script in ("fuzz.py", "fuzz_flow.py") if seeds else ():
        drawn = [(f"seed {i}", generate(script, first + i, size)) for i in range(1, seeds + 1)]
        sets[script] = [(name, p) for name, p in drawn if p and not BEYOND_STUDIO.search(p)]
    total = 0
    for title, programs in sets.items():
        if title == "fuzz_flow.py":
            programs = [(name, trim(bridge, program)[0]) for name, program in programs]
        found = [d for d in (difference(name, program, bridge) for name, program in programs) if d]
        print(f"{title}: {len(programs) - len(found)}/{len(programs)} identical", *found[:40], sep="\n  ", flush=True)
        total += len(found)
    print(total, "difference(s)")
    sys.exit(total > 0)


if __name__ == "__main__":
    main()
