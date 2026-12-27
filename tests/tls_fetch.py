"""Runs Borne's TLS client over a socket: python3 tls_fetch.py host[:port] [path]"""

import os
import select
import socket
import subprocess
import sys

here = os.path.dirname(os.path.abspath(__file__))
EXE = "/tmp/borne_tls_client"


def build(*a):
    subprocess.run([here + "/../borne", "build", here + "/tls_client.bn", "-o", EXE, *a], check=True)


def talk(sock, host, path="/", limit=10, tamper=None):
    p = subprocess.Popen([EXE], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
    p.stdin.write(bytes([len(host)]) + host.encode() + bytes([len(path)]) + path.encode())
    err = b""
    n = 0
    fds = [sock, p.stdout, p.stderr]
    while True:
        r, _, _ = select.select(fds, [], [], limit)
        if not r:
            p.kill()
            return err + b"[TIMEOUT]"
        for f in r:
            if f is sock:
                try:
                    d = sock.recv(65536)
                except OSError:
                    d = b""
                if tamper and d:
                    d = tamper(d, n)
                n += len(d)
                try:
                    if d:
                        p.stdin.write(d)
                    else:
                        fds.remove(sock)
                        p.stdin.close()
                except OSError:
                    pass
            elif f is p.stdout:
                d = os.read(p.stdout.fileno(), 65536)
                if d:
                    try:
                        sock.sendall(d)
                    except OSError:
                        pass
                else:
                    fds.remove(p.stdout)
            else:
                d = os.read(p.stderr.fileno(), 65536)
                if not d:
                    p.wait()
                    return err
                err += d


def dial(host, port=443, via=True):
    if not via:
        return socket.create_connection((host, port), 10)
    ph, pp = os.environ["HTTPS_PROXY"].split("//")[-1].split("@")[-1].split(":")
    s = socket.create_connection((ph, int(pp)), 10)
    s.sendall(f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode())
    b = b""
    while b"\r\n\r\n" not in b:
        b += s.recv(1)
    if b" 200 " not in b.split(b"\r\n")[0]:
        raise OSError(b.split(b"\r\n")[0].decode())
    return s


if __name__ == "__main__":
    build()
    h, _, p = sys.argv[1].partition(":")
    o = talk(dial(h, int(p or 443)), h, sys.argv[2] if len(sys.argv) > 2 else "/")
    sys.stdout.write(o.decode("utf8", "replace")[:900] + "\n...\n" + o.decode("utf8", "replace")[-120:])
