"""Borne's cryptography: Wycheproof vectors (known attacks) and random comparison with OpenSSL."""

import json
import os
import random
import struct
import subprocess
import sys
import tempfile
from cryptography.hazmat.primitives import hashes, hmac as H
from cryptography.hazmat.primitives.asymmetric import ec, rsa, padding, x25519, utils
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDFExpand

here = os.path.dirname(os.path.abspath(__file__))
W = sys.argv[1] if len(sys.argv) > 1 else "/tmp/wyche"
R = random.Random(5)
rb = R.randbytes
exe = tempfile.mktemp()
subprocess.run(
    [here + "/../borne", "build", here + "/crypto_bridge.bn", "-o", exe] + [a for a in sys.argv[2:]], check=True
)
q = []


def ask(op, want, name, *f):
    f = list(f) + [b""] * (8 - len(f))
    q.append((bytes([op, 0]) + b"".join(struct.pack("<H", len(x)) for x in f) + b"".join(f), want, name))


def run():
    out = subprocess.run([exe], input=b"".join(x[0] for x in q), capture_output=True).stdout.decode().split("\n")
    bad = {}
    tot = {}
    for (_, w, n), o in zip(q, out + ["<nothing>"] * len(q)):
        g = n.split(":")[0]
        tot[g] = tot.get(g, 0) + 1
        if o not in w if isinstance(w, tuple) else o != w:
            bad.setdefault(g, []).append((n, o[:80], str(w)[:80]))
    for g in tot:
        print(
            f"{'ok  ' if g not in bad else 'BAD '} {g:28} {tot[g]:5} cases"
            + (f"  {len(bad[g])} differences, e.g. {bad[g][:3]}" if g in bad else "")
        )
    return not bad


hx = lambda b: b.hex()


def dig(a, d):
    h = hashes.Hash(a)
    h.update(d)
    return h.finalize()


for i in range(150):
    a, b = rb(R.randint(0, 300)), rb(R.randint(0, 130))
    ask(1, hx(dig(hashes.SHA256(), a + b)), "SHA-256", a, b)
    ask(2, hx(dig(hashes.SHA384(), a + b)), "SHA-384", a, b)
    ask(3, hx(dig(hashes.SHA512(), a + b)), "SHA-512", a, b)
    k = rb(32)
    h = H.HMAC(k, hashes.SHA256())
    h.update(a + b + b)
    ask(4, hx(h.finalize()), "HMAC", k, a, b + b)
    c = rb(32)
    info = b"\0\x20" + bytes([6 + 12]) + b"tls13 c hs traffic" + b"\x20" + c
    ask(5, hx(HKDFExpand(hashes.SHA256(), 32, info).derive(k)), "HKDF TLS 1.3", k, c)
    n, ad, pt = rb(12), rb(R.randint(0, 40)), rb(R.choice([0, 1, 15, 16, 17, 63, 64, 65, 255, 256, 257, 1000, 16384]))
    ct = ChaCha20Poly1305(k).encrypt(n, pt, ad)
    ask(6, hx(ct), "ChaCha20-Poly1305 chiffre", k, n, ad, pt)
    ask(7, hx(pt), "ChaCha20-Poly1305 dechiffre", k, n, ad, ct[:-16], ct[-16:])
    if ct:
        j = R.randrange(len(ct))
        x = bytearray(ct)
        x[j] ^= 1 << R.randrange(8)
        ask(7, "FORGED", "ChaCha20-Poly1305 forged", k, n, ad, bytes(x[:-16]), bytes(x[-16:]))
    s = x25519.X25519PrivateKey.from_private_bytes(k)
    p = x25519.X25519PrivateKey.from_private_bytes(c).public_key()
    ask(8, hx(s.exchange(p)), "X25519", k, p.public_bytes_raw())
alg = [hashes.SHA256(), hashes.SHA384(), hashes.SHA512()]
for bits in (2048, 3072, 4096):
    key = rsa.generate_private_key(65537, bits)
    n = key.public_key().public_numbers().n.to_bytes(bits // 8, "big")
    for i in range(9):
        m = rb(50)
        a = alg[i % 3]
        h = bytes([i % 3])
        s = key.sign(m, padding.PKCS1v15(), a)
        ask(9, "true", "RSA PKCS1 valid", n, h, m, s)
        x = bytearray(s)
        x[R.randrange(len(s))] ^= 4
        ask(9, "false", "RSA PKCS1 forged", n, h, m, bytes(x))
        ask(9, "false", "RSA PKCS1 forged", n, h, m + b"x", s)
        s = key.sign(m, padding.PSS(padding.MGF1(a), a.digest_size), a)
        ask(10, "true", "RSA PSS valid", n, h, m, s)
        x = bytearray(s)
        x[-R.randrange(1, 99)] ^= 1
        ask(10, "false", "RSA PSS forged", n, h, m, bytes(x))
for op, cv, a, nb in ((11, ec.SECP256R1(), hashes.SHA256(), 32), (12, ec.SECP384R1(), hashes.SHA384(), 48)):
    for i in range(40):
        key = ec.generate_private_key(cv)
        pn = key.public_key().public_numbers()
        X, Y = pn.x.to_bytes(nb, "big"), pn.y.to_bytes(nb, "big")
        m = rb(40)
        r, s = utils.decode_dss_signature(key.sign(m, ec.ECDSA(a)))
        f = lambda v: v.to_bytes(nb, "big")
        d = dig(a, m)
        ask(op, "true", f"ECDSA P-{nb*8} valid", X, Y, d, f(r), f(s))
        ask(op, "false", f"ECDSA P-{nb*8} forged", X, Y, d, f(r), f(s ^ 2))
        ask(op, "false", f"ECDSA P-{nb*8} off the curve", X, f(pn.y ^ 1), d, f(r), f(s))


# ---- Wycheproof
def W_(n):
    try:
        return json.load(open(f"{W}/{n}_test.json"))["testGroups"]
    except OSError:
        return []


B = bytes.fromhex
for g in W_("x25519"):
    for t in g["tests"]:
        if len(B(t["public"])) == 32:
            ask(8, t["shared"], "Wycheproof X25519", B(t["private"]), B(t["public"]))
for g in W_("chacha20_poly1305"):
    for t in g["tests"]:
        if g["ivSize"] == 96:
            ask(
                7,
                t["msg"] if t["result"] == "valid" else "FORGED",
                "Wycheproof AEAD",
                B(t["key"]),
                B(t["iv"]),
                B(t["aad"]),
                B(t["ct"]),
                B(t["tag"]),
            )


def der(sig):
    """Strict DER: only what the browser's X.509 parser would accept."""
    try:
        r, s = utils.decode_dss_signature(sig)
        return (r, s) if r >= 0 and s >= 0 else None
    except Exception:
        return None


for op, n, nb, a in (
    (11, "ecdsa_secp256r1_sha256", 32, hashes.SHA256()),
    (12, "ecdsa_secp384r1_sha384", 48, hashes.SHA384()),
):
    for g in W_(n):
        k = B(g["publicKey"]["uncompressed"]) if "publicKey" in g else B(g["key"]["uncompressed"])
        for t in g["tests"]:
            v = der(B(t["sig"]))
            if v is None:
                continue
            f = lambda x: x.to_bytes(max(nb, (x.bit_length() + 7) // 8), "big")
            ask(
                op,
                {"valid": "true", "invalid": "false", "acceptable": ("true", "false")}[t["result"]],
                "Wycheproof " + n,
                k[1 : 1 + nb],
                k[1 + nb :],
                dig(a, B(t["msg"])),
                f(v[0]),
                f(v[1]),
            )
for n, op, h in (
    ("rsa_signature_2048_sha256", 9, 0),
    ("rsa_signature_4096_sha512", 9, 2),
    ("rsa_pss_2048_sha256_mgf1_32", 10, 0),
):
    for g in W_(n):
        pk = g.get("publicKey") or g.get("keyJwk")
        mod = B(pk["modulus"]) if "modulus" in pk else B(g["n"])
        if int(pk.get("publicExponent", g.get("e", "010001")), 16) != 65537:
            continue
        for t in g["tests"]:
            ask(
                op,
                {"valid": "true", "invalid": "false", "acceptable": ("true", "false")}[t["result"]],
                "Wycheproof " + n,
                mod,
                bytes([h]),
                B(t["msg"]),
                B(t["sig"]),
            )
ok = run()
os.remove(exe)
print(len(q), "cases")
sys.exit(not ok)
