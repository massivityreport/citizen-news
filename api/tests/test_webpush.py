"""Web Push primitives: RFC 8291 encryption (official test vector + round trip), VAPID JWT, subscription checks."""

import json

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from app.services.webpush import InvalidSubscription, Vapid, b64url_decode, b64url_encode, check_subscription, encrypt, push_request

# RFC 8291, Appendix A.
PLAINTEXT = b"When I grow up, I want to be a watermelon"
AS_PRIVATE = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
UA_PUBLIC = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
SALT = "DGv6ra1nlYgDCS1FRnbzlw"
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
EXPECTED = (
    "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
)
FCM = "https://fcm.googleapis.com/fcm/send/abc:def"


def test_encrypt_matches_the_rfc_8291_test_vector():
    sender = ec.derive_private_key(int.from_bytes(b64url_decode(AS_PRIVATE), "big"), ec.SECP256R1())
    body = encrypt(PLAINTEXT, UA_PUBLIC, AUTH, salt=b64url_decode(SALT), sender_key=sender)
    assert b64url_encode(body) == EXPECTED


def test_encrypt_round_trip_with_random_salt_and_key():
    """Decrypt as the browser would (RFC 8291 from the receiver side)."""
    import hashlib
    import hmac

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    ua = ec.generate_private_key(ec.SECP256R1())
    ua_public = ua.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    auth = b"0123456789abcdef"
    body = encrypt(b'{"title":"La une"}', b64url_encode(ua_public), b64url_encode(auth))
    salt, rs, idlen = body[:16], int.from_bytes(body[16:20], "big"), body[20]
    as_public, ciphertext = body[21 : 21 + idlen], body[21 + idlen :]
    assert rs == 4096 and idlen == 65
    mac = lambda k, d: hmac.new(k, d, hashlib.sha256).digest()  # noqa: E731
    shared = ua.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public))
    ikm = mac(mac(auth, shared), b"WebPush: info\x00" + ua_public + as_public + b"\x01")
    prk = mac(salt, ikm)
    record = AESGCM(mac(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]).decrypt(mac(prk, b"Content-Encoding: nonce\x00\x01")[:12], ciphertext, None)
    assert record == b'{"title":"La une"}\x02'


def test_vapid_key_generation_and_jwt_signature():
    private = Vapid.generate()
    vapid = Vapid(private, "mailto:contact@example.org")
    assert len(b64url_decode(private)) == 32 and len(b64url_decode(vapid.public_key)) == 65
    header = vapid.authorization(FCM, now=1_800_000_000)
    assert header.startswith("vapid t=") and header.endswith(f", k={vapid.public_key}")
    token = header[len("vapid t=") : header.index(",")]
    head, claims, sig = token.split(".")
    assert json.loads(b64url_decode(head)) == {"typ": "JWT", "alg": "ES256"}
    assert json.loads(b64url_decode(claims)) == {"aud": "https://fcm.googleapis.com", "exp": 1_800_043_200, "sub": "mailto:contact@example.org"}
    raw = b64url_decode(sig)
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b64url_decode(vapid.public_key))
    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    public.verify(der, f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))  # raises if invalid


def test_invalid_vapid_key_is_refused():
    with pytest.raises(ValueError, match="VAPID_PRIVATE_KEY"):
        Vapid("pas-une-cle", "mailto:x@example.org")


@pytest.mark.parametrize(
    "endpoint",
    [
        FCM,
        "https://updates.push.services.mozilla.com/wpush/v2/gAAA",
        "https://web.push.apple.com/QGuQ",
        "https://wns2-par02p.notify.windows.com/w/?token=x",
    ],
)
def test_known_push_services_are_accepted(endpoint):
    assert check_subscription(endpoint, UA_PUBLIC, AUTH).endpoint == endpoint


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://fcm.googleapis.com/fcm/send/x",  # not https
        "https://evil.example.org/fcm.googleapis.com",
        "https://fcm.googleapis.com.evil.org/x",
        "https://notfcm.googleapis.com/x",
        "https://fcm.googleapis.com:8443/x",
        "https://user:pw@fcm.googleapis.com/x",
        "https://127.0.0.1/x",
    ],
)
def test_other_endpoints_are_refused(endpoint):
    with pytest.raises(InvalidSubscription):
        check_subscription(endpoint, UA_PUBLIC, AUTH)


@pytest.mark.parametrize("p256dh,auth", [("AAAA", AUTH), (UA_PUBLIC, "AAAA"), (UA_PUBLIC[:-4] + "AAAA", AUTH), ("!!!", AUTH)])
def test_malformed_keys_are_refused(p256dh, auth):
    with pytest.raises(InvalidSubscription):
        check_subscription(FCM, p256dh, auth)


def test_push_request_headers():
    vapid = Vapid(Vapid.generate(), "mailto:x@example.org")
    sub = check_subscription(FCM, UA_PUBLIC, AUTH)
    url, headers, body = push_request(vapid, sub, {"title": "La une"}, ttl=3600, topic="une")
    assert url == FCM
    assert headers["Content-Encoding"] == "aes128gcm" and headers["TTL"] == "3600" and headers["Topic"] == "une"
    assert headers["Authorization"].startswith("vapid t=")
    assert body[21:86] != b64url_decode(UA_PUBLIC) and len(body) > 86
