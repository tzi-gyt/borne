# Security

Borne is experimental. It has had no external security review: do not rely on it to protect anything of value.

## What counts as a vulnerability

- A program the compiler accepts, without `trusted`, that breaks a guarantee of [section 15 of the README](README.md#15-safety-guarantees): out-of-bounds access, silent overflow, leaked `secret`, wrong `within`, `from` or `denies` proof.
- A flaw in `std/`: cryptography, certificates, TLS, decompression.

Mistakes inside your own `trusted` functions, and flaws in LLVM, are outside this scope.

## Reporting

Open a private security advisory on the GitHub repository, with the smallest program that shows the problem. `--verify` rechecks every proof at run time and often makes a wrong proof visible.

## Known weaknesses

- The compiler is not formally proven. Tests have found wrong proofs in the past; each one now has its trap in `tests/refusals.py`.
- `secret` is checked on Borne code, not on what LLVM makes of it. `tests/constant_time.sh` checks three functions of the binary, no more.
- `from` ignores execution time and termination.
