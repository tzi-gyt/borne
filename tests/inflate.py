import gzip
import os
import random
import subprocess
import sys
import zlib

R = random.Random(3)
exe = sys.argv[1]
bad = 0


def go(z):
    r = subprocess.run([exe], input=z, capture_output=True, timeout=20)
    return r.stdout, r.returncode


src = [
    b"",
    b"a",
    b"abc" * 1000,
    os.urandom(70000),
    bytes(300000),
    open("README.md", "rb").read(),
    open("compiler/gen.py", "rb").read() * 8,
]
src += [bytes(R.choices(range(R.randint(1, 256)), k=R.randint(1, 5000))) for _ in range(40)]
n = 0
for s in src:
    for lv in (0, 1, 6, 9):
        for st in (zlib.Z_DEFAULT_STRATEGY, zlib.Z_FIXED, zlib.Z_HUFFMAN_ONLY):
            c = zlib.compressobj(lv, zlib.DEFLATED, 31, 9, st)
            z = c.compress(s) + c.flush()
            o, rc = go(z)
            n += 1
            if o != s or rc:
                bad += 1
                print("DIFFERENCE", len(s), lv, st, rc, o[:20])
crash = 0
z = gzip.compress(open("README.md", "rb").read())
for i in range(400):  # damaged archives: a clean failure, never a crash
    b = bytearray(z if i % 2 else gzip.compress(R.randbytes(200) * 3))
    for _ in range(R.randint(1, 8)):
        b[R.randrange(10, len(b))] = R.randrange(256)
    o, rc = go(bytes(b[: R.randint(20, len(b))] if R.random() < 0.3 else b))
    crash += rc != 0
print(n, "valid archives,", bad, "difference(s); 400 damaged,", crash, "crash(es)")
