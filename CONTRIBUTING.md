# Contributing to Borne

The most useful reports, in order:

1. **An accepted program that does something Borne promises to prevent** ([README, section 15](README.md#15-safety-guarantees)). That is a flaw in the compiler.
2. **A correct program that is refused**, with the proof you expected.
3. **An error message that does not help.**

Please attach the smallest possible program and the output of `./borne check file.bn --json`.

## Before proposing a change

```sh
python3 tests/refusals.py
python3 tests/doc.py
python3 tests/fuzz.py 1 200                      # seed, number of expressions
python3 tests/fuzz_flow.py 1 40                  # seed, program size
./borne build tests/studio_bridge.bn -o studio
python3 tests/studio.py ./studio 3               # random programs in both compilers
python3 tests/durations.py ./studio 20
python3 tests/dependencies.py ./studio 12
python3 tests/native.py ./studio 10
./borne build tests/extensions_bridge.bn -o extensions
python3 tests/extensions.py ./extensions 100
```

`tests/crypto.py` also needs the Python package `cryptography` and a copy of the Wycheproof vectors.

## Rules

- A new or corrected rule comes with its trap in `tests/refusals.py`.
- Both compilers must agree: a change to the language touches `compiler/` and `self/`.
- Comments say why, not what. Python is formatted with `black -l 120`.
