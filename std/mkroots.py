"""Converts Mozilla's certificate authorities (package ca-certificates) into a compact table."""

import datetime
import glob
import hashlib
import os
import struct
import sys
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import rsa, ec

here = os.path.dirname(os.path.abspath(__file__))
out = b""
n = 0
skip = []
now = datetime.datetime.now(datetime.timezone.utc)
src = sorted(glob.glob("/usr/share/ca-certificates/mozilla/*.crt")) + sys.argv[2:]
for f in src:
    c = x509.load_pem_x509_certificate(open(f, "rb").read())
    k = c.public_key()
    if c.not_valid_after_utc < now:
        skip.append((os.path.basename(f), "expired"))
        continue
    if isinstance(k, rsa.RSAPublicKey):
        p = k.public_numbers()
        if p.e != 65537 or not 2048 <= k.key_size <= 4096 or k.key_size % 64:
            skip.append((os.path.basename(f), "unsupported RSA key"))
            continue
        kind, key = 1, p.n.to_bytes(k.key_size // 8, "big")
    elif isinstance(k, ec.EllipticCurvePublicKey) and k.key_size in (256, 384):
        p = k.public_numbers()
        z = k.key_size // 8
        kind, key = (2 if z == 32 else 3), p.x.to_bytes(z, "big") + p.y.to_bytes(z, "big")
    else:
        skip.append((os.path.basename(f), "algorithm"))
        continue
    out += hashlib.sha256(c.subject.public_bytes()).digest() + bytes([kind]) + struct.pack("<H", len(key)) + key
    n += 1
open(sys.argv[1] if len(sys.argv) > 1 else here + "/roots.bin", "wb").write(out)
print(n, "authorities,", len(out), "bytes; left out:", skip)
