"""Web Push (RFC 8030 / 8291 / 8292) in plain Python — no extra packages on the server.

A client who added their Ritm page to the phone's home screen and tapped «خبرم کن» leaves a subscription
(endpoint + two keys). To notify them we:
  1. encrypt the little JSON message for their browser only (ECDH P-256 + HKDF + AES-128-GCM, «aes128gcm»),
  2. sign a short VAPID token with the server's own key, so the push service knows who is sending,
  3. POST it to the endpoint (Apple, Google or Mozilla). 404/410 = the subscription is gone.

The arithmetic is small and runs a few times per notification; speed is not a concern here.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import struct
import time
import urllib.error
import urllib.parse
import urllib.request

import pyaes  # bundled in vendor/ (Telethon's own dependency)

# ----------------------------------------------------------------- NIST P-256
_P = 0xffffffff00000001000000000000000000000000ffffffffffffffffffffffff
_A = _P - 3
_B = 0x5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b
_N = 0xffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551
_G = (0x6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296,
      0x4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5)


def _jdouble(X, Y, Z):
    if not Y:
        return 0, 1, 0
    S = 4 * X * Y * Y % _P
    M = (3 * (X - Z * Z) * (X + Z * Z)) % _P          # a = -3
    X3 = (M * M - 2 * S) % _P
    Y3 = (M * (S - X3) - 8 * pow(Y, 4, _P)) % _P
    Z3 = 2 * Y * Z % _P
    return X3, Y3, Z3


def _jadd(p, q):
    X1, Y1, Z1 = p
    X2, Y2, Z2 = q
    if not Z1:
        return q
    if not Z2:
        return p
    U1, U2 = X1 * Z2 * Z2 % _P, X2 * Z1 * Z1 % _P
    S1, S2 = Y1 * pow(Z2, 3, _P) % _P, Y2 * pow(Z1, 3, _P) % _P
    if U1 == U2:
        return _jdouble(X1, Y1, Z1) if S1 == S2 else (0, 1, 0)
    H, R = U2 - U1, S2 - S1
    H2 = H * H % _P
    H3 = H * H2 % _P
    X3 = (R * R - H3 - 2 * U1 * H2) % _P
    Y3 = (R * (U1 * H2 - X3) - S1 * H3) % _P
    Z3 = H * Z1 * Z2 % _P
    return X3, Y3, Z3


def _mul(k, pt):
    """k·pt (Montgomery ladder: the same steps whatever the bits are)."""
    r0, r1 = (0, 1, 0), (pt[0], pt[1], 1)
    for i in range(255, -1, -1):
        if (k >> i) & 1:
            r0, r1 = _jadd(r0, r1), _jdouble(*r1)
        else:
            r1, r0 = _jadd(r0, r1), _jdouble(*r0)
    X, Y, Z = r0
    if not Z:
        raise ValueError("point at infinity")
    zi = pow(Z, -1, _P)
    return X * zi * zi % _P, Y * pow(zi, 3, _P) % _P


def _on_curve(pt):
    x, y = pt
    return 0 <= x < _P and 0 <= y < _P and (y * y - (x * x * x + _A * x + _B)) % _P == 0


def _pub_bytes(pt):
    return b"\x04" + pt[0].to_bytes(32, "big") + pt[1].to_bytes(32, "big")


def _pub_point(raw):
    if len(raw) != 65 or raw[0] != 4:
        raise ValueError("bad public key")
    pt = (int.from_bytes(raw[1:33], "big"), int.from_bytes(raw[33:], "big"))
    if not _on_curve(pt):
        raise ValueError("public key is not on P-256")
    return pt


def new_key():
    d = secrets.randbelow(_N - 1) + 1
    return d, _pub_bytes(_mul(d, _G))


def b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64u(s):
    s = str(s or "")
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


# ----------------------------------------------------------------- VAPID (ES256 JWT)
def _sign(d, msg):
    e = int.from_bytes(hashlib.sha256(msg).digest(), "big")
    while True:
        k = secrets.randbelow(_N - 1) + 1
        r = _mul(k, _G)[0] % _N
        if not r:
            continue
        s = pow(k, -1, _N) * (e + r * d) % _N
        if s:
            return r.to_bytes(32, "big") + s.to_bytes(32, "big")


def vapid_header(endpoint, d, pub, subject):
    u = urllib.parse.urlsplit(endpoint)
    head = b64u(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    body = b64u(json.dumps({"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": subject},
                           separators=(",", ":")).encode())
    sig = b64u(_sign(d, f"{head}.{body}".encode()))
    return f"vapid t={head}.{body}.{sig}, k={b64u(pub)}"


# ----------------------------------------------------------------- AES-128-GCM on top of the bundled AES block
_R = 0xE1 << 120


def _gmul(x, y):
    z, v = 0, y
    for i in range(127, -1, -1):
        if (x >> i) & 1:
            z ^= v
        v = (v >> 1) ^ _R if v & 1 else v >> 1
    return z


def _ghash(h, data):
    y = 0
    for i in range(0, len(data), 16):
        y = _gmul(y ^ int.from_bytes(data[i:i + 16].ljust(16, b"\0"), "big"), h)
    return y


def gcm_encrypt(key, nonce, plain, aad=b""):
    aes = pyaes.AES(key)
    enc = lambda blk: bytes(aes.encrypt(list(blk)))
    h = int.from_bytes(enc(b"\0" * 16), "big")
    j0 = nonce + b"\0\0\0\1"
    out = bytearray()
    for i in range(0, len(plain), 16):
        ctr = nonce + struct.pack(">I", 2 + i // 16)
        ks = enc(ctr)
        out += bytes(a ^ b for a, b in zip(plain[i:i + 16], ks))
    c = bytes(out)
    pad = lambda b: b + b"\0" * (-len(b) % 16)
    s = _ghash(h, pad(aad) + pad(c) + struct.pack(">QQ", len(aad) * 8, len(c) * 8))
    tag = (s ^ int.from_bytes(enc(j0), "big")).to_bytes(16, "big")
    return c + tag


def _hmac(key, data):
    return hmac.new(key, data, hashlib.sha256).digest()


def encrypt(payload, ua_pub_b64, auth_b64, _eph=None, _salt=None):
    """RFC 8291 «aes128gcm» body for one subscription."""
    ua_pub = unb64u(ua_pub_b64)
    auth = unb64u(auth_b64)
    ua_pt = _pub_point(ua_pub)
    if len(auth) < 16:
        raise ValueError("bad auth secret")
    d, as_pub = _eph or new_key()
    shared = _mul(d, ua_pt)[0].to_bytes(32, "big")
    prk_key = _hmac(auth, shared)
    ikm = _hmac(prk_key, b"WebPush: info\0" + ua_pub + as_pub + b"\1")
    salt = _salt or os.urandom(16)
    prk = _hmac(salt, ikm)
    cek = _hmac(prk, b"Content-Encoding: aes128gcm\0\1")[:16]
    nonce = _hmac(prk, b"Content-Encoding: nonce\0\1")[:12]
    body = gcm_encrypt(cek, nonce, payload + b"\2")
    return salt + struct.pack(">I", 4096) + bytes([len(as_pub)]) + as_pub + body


# ----------------------------------------------------------------- send
class Gone(Exception):
    """The subscription no longer exists (the client removed the app or turned notifications off)."""


def send(sub, data, d, pub, subject, ttl=86400, urgency="normal", timeout=12):
    """sub: {endpoint, keys: {p256dh, auth}}; data: dict → JSON. Raises Gone (drop it) or RuntimeError (try later)."""
    ep = str(sub.get("endpoint") or "")
    if not ep.startswith("https://"):
        raise Gone("bad endpoint")
    keys = sub.get("keys") or {}
    try:
        body = encrypt(json.dumps(data, ensure_ascii=False).encode(), keys.get("p256dh"), keys.get("auth"))
    except (ValueError, TypeError) as e:
        raise Gone(f"bad keys: {e}") from e
    req = urllib.request.Request(ep, data=body, method="POST", headers={
        "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": str(int(ttl)),
        "Urgency": urgency, "Authorization": vapid_header(ep, d, pub, subject)})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            raise Gone(f"HTTP {e.code}") from e
        if e.code in (400, 403) and b"VapidPkHashMismatch" in (e.read() or b""):
            raise Gone("subscribed with another key") from e
        raise RuntimeError(f"HTTP {e.code}") from e
    except (urllib.error.URLError, OSError) as e:
        raise RuntimeError(str(getattr(e, "reason", e))) from e
