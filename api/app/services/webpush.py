"""Web Push without a third-party push library: message encryption (RFC 8291, aes128gcm) and VAPID (RFC 8292).

The browser gives us a subscription: an `endpoint` URL on its push service (Google, Mozilla, Apple, Microsoft) and
two keys, `p256dh` (its P-256 public key) and `auth` (16 random bytes). We encrypt the payload for those keys and
POST it to the endpoint, signed with our VAPID key so that the push service knows who sends. The push service never
sees the content.

The VAPID key is one P-256 private key (VAPID_PRIVATE_KEY: its 32-byte scalar, base64url); the public key the browser
needs (`applicationServerKey`) is derived from it. `python -m app.cli vapid-key` prints a new one.
"""

import base64
import hashlib
import hmac
import json
import os
import struct
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

RECORD_SIZE = 4096
# Push services of the browsers. The server POSTs to the endpoint the browser gave: only these hosts are accepted
# (no request to an arbitrary URL, no SSRF).
PUSH_HOST_SUFFIXES = (
    "fcm.googleapis.com",  # Chrome, Edge (Chromium), Android
    "push.services.mozilla.com",  # Firefox
    "push.apple.com",  # Safari (macOS, iOS 16.4+ home screen apps)
    "notify.windows.com",  # legacy Edge
)


class InvalidSubscription(ValueError):
    pass


def b64url_decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _public_bytes(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def _hmac(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha256).digest()


@dataclass(frozen=True)
class Subscription:
    endpoint: str
    p256dh: str  # base64url, 65-byte uncompressed P-256 point
    auth: str  # base64url, 16 bytes


def check_subscription(endpoint: str, p256dh: str, auth: str) -> Subscription:
    """Validate what the browser sent before storing it: https endpoint on a known push service, well-formed keys."""
    parts = urlsplit(endpoint)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or parts.port not in (None, 443) or parts.username or parts.password:
        raise InvalidSubscription("endpoint")
    if not any(host == s or host.endswith("." + s) for s in PUSH_HOST_SUFFIXES):
        raise InvalidSubscription("endpoint")
    try:
        key, secret = b64url_decode(p256dh), b64url_decode(auth)
    except (ValueError, TypeError):
        raise InvalidSubscription("keys")
    if len(key) != 65 or key[0] != 4 or len(secret) != 16:
        raise InvalidSubscription("keys")
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), key)
    except ValueError:
        raise InvalidSubscription("keys")
    return Subscription(endpoint, p256dh, auth)


def encrypt(plaintext: bytes, p256dh: str, auth: str, *, salt: bytes | None = None, sender_key: ec.EllipticCurvePrivateKey | None = None) -> bytes:
    """aes128gcm body for one subscription (RFC 8291 section 3 + RFC 8188), a single record.
    `salt` and `sender_key` are random; they are parameters only for the RFC test vector."""
    ua_public = b64url_decode(p256dh)
    auth_secret = b64url_decode(auth)
    salt = salt or os.urandom(16)
    sender_key = sender_key or ec.generate_private_key(ec.SECP256R1())
    as_public = _public_bytes(sender_key.public_key())
    shared = sender_key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public))
    # IKM = HKDF(salt=auth_secret, ikm=ecdh_secret, info="WebPush: info\0" || ua_public || as_public, 32)
    prk_key = _hmac(auth_secret, shared)
    ikm = _hmac(prk_key, b"WebPush: info\x00" + ua_public + as_public + b"\x01")
    prk = _hmac(salt, ikm)
    cek = _hmac(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
    nonce = _hmac(prk, b"Content-Encoding: nonce\x00\x01")[:12]
    if len(plaintext) + 1 + 16 > RECORD_SIZE:
        raise ValueError("payload too large for one record")
    ciphertext = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)  # 0x02: last (and only) record
    header = salt + struct.pack("!IB", RECORD_SIZE, len(as_public)) + as_public
    return header + ciphertext


class Vapid:
    """Our VAPID identity: signs a short-lived JWT per push service origin (RFC 8292)."""

    def __init__(self, private_key_b64: str, subject: str):
        try:
            raw = b64url_decode(private_key_b64.strip())
            if len(raw) != 32:
                raise ValueError("32 bytes expected")
            self._key = ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())
        except (ValueError, TypeError) as e:
            raise ValueError("VAPID_PRIVATE_KEY invalide (clé P-256 en base64url, voir `python -m app.cli vapid-key`)") from e
        self.subject = subject
        self.public_key = b64url_encode(_public_bytes(self._key.public_key()))

    @staticmethod
    def generate() -> str:
        key = ec.generate_private_key(ec.SECP256R1())
        return b64url_encode(key.private_numbers().private_value.to_bytes(32, "big"))

    def authorization(self, endpoint: str, now: float | None = None, ttl_seconds: int = 12 * 3600) -> str:
        parts = urlsplit(endpoint)
        claims = {"aud": f"{parts.scheme}://{parts.netloc}", "exp": int((now or time.time()) + ttl_seconds), "sub": self.subject}
        signing_input = (
            b64url_encode(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
            + "."
            + b64url_encode(json.dumps(claims, separators=(",", ":")).encode())
        )
        r, s = decode_dss_signature(self._key.sign(signing_input.encode(), ec.ECDSA(hashes.SHA256())))
        token = signing_input + "." + b64url_encode(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
        return f"vapid t={token}, k={self.public_key}"


def push_request(vapid: Vapid, sub: Subscription, payload: dict, ttl: int, topic: str | None = None) -> tuple[str, dict[str, str], bytes]:
    """(url, headers, body) of the POST that delivers `payload` (JSON) to one subscription."""
    body = encrypt(json.dumps(payload, ensure_ascii=False).encode(), sub.p256dh, sub.auth)
    headers = {
        "Authorization": vapid.authorization(sub.endpoint),
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "TTL": str(ttl),
        "Urgency": "normal",
    }
    if topic:  # replaces an undelivered message of the same topic (e.g. yesterday's reminder)
        headers["Topic"] = topic
    return sub.endpoint, headers, body
