"""Request signing (auth.py)."""
from __future__ import annotations

import hashlib
import hmac

import pytest

from conftest import KEY, OTHER_KEY
from syncscreen import auth

NOW = 1_800_000_000.0
BODY = b'{"session": "s1"}'


def sign(key=KEY, method="POST", path="/api/recording/start", body=BODY, now=NOW):
    return auth.sign(key, method, path, body, now=now)


def test_valid_signature_accepted():
    headers = sign()
    assert auth.Verifier(KEY).verify("POST", "/api/recording/start", BODY, headers, now=NOW) is None


def test_signature_headers_shape():
    headers = sign()
    assert set(headers) == {auth.HEADER_TIME, auth.HEADER_NONCE, auth.HEADER_SIGNATURE}
    assert headers[auth.HEADER_TIME] == f"{NOW:.3f}"
    assert len(headers[auth.HEADER_NONCE]) == 32
    assert len(headers[auth.HEADER_SIGNATURE]) == 64
    assert sign()[auth.HEADER_NONCE] != headers[auth.HEADER_NONCE]


def test_wrong_key_refused():
    reason = auth.Verifier(KEY).verify("POST", "/api/recording/start", BODY, sign(key=OTHER_KEY), now=NOW)
    assert reason is not None and "key" in reason


def test_modified_body_refused():
    headers = sign()
    reason = auth.Verifier(KEY).verify("POST", "/api/recording/start", b'{"session": "s2"}', headers, now=NOW)
    assert reason is not None


def test_modified_path_refused():
    headers = sign(path="/api/info", method="GET", body=b"")
    verifier = auth.Verifier(KEY)
    assert verifier.verify("GET", "/api/info?monitor=2", b"", headers, now=NOW) is not None
    assert verifier.verify("GET", "/api/clock", b"", headers, now=NOW) is not None


def test_modified_method_refused():
    headers = sign(method="POST")
    assert auth.Verifier(KEY).verify("GET", "/api/recording/start", BODY, headers, now=NOW) is not None


def test_method_is_case_insensitive():
    headers = sign(method="post")
    assert auth.Verifier(KEY).verify("POST", "/api/recording/start", BODY, headers, now=NOW) is None


def test_old_timestamp_refused_recent_accepted():
    verifier = auth.Verifier(KEY)
    old = sign(now=NOW - auth.MAX_SKEW - 1)
    reason = verifier.verify("POST", "/api/recording/start", BODY, old, now=NOW)
    assert reason is not None and "clock" in reason
    recent = sign(now=NOW - auth.MAX_SKEW + 1)
    assert verifier.verify("POST", "/api/recording/start", BODY, recent, now=NOW) is None


def test_future_timestamp_refused():
    future = sign(now=NOW + auth.MAX_SKEW + 5)
    assert auth.Verifier(KEY).verify("POST", "/api/recording/start", BODY, future, now=NOW) is not None


def test_custom_max_skew():
    headers = sign(now=NOW - 20)
    assert auth.Verifier(KEY, max_skew=10).verify("POST", "/api/recording/start", BODY, headers, now=NOW)


def test_replayed_nonce_refused():
    verifier = auth.Verifier(KEY)
    headers = sign()
    assert verifier.verify("POST", "/api/recording/start", BODY, headers, now=NOW) is None
    reason = verifier.verify("POST", "/api/recording/start", BODY, headers, now=NOW + 1)
    assert reason == "replayed request"
    # A new signature of the same request is still accepted.
    assert verifier.verify("POST", "/api/recording/start", BODY, sign(), now=NOW + 1) is None


def test_old_nonces_are_forgotten():
    verifier = auth.Verifier(KEY, max_skew=10)
    assert verifier.verify("POST", "/x", b"", auth.sign(KEY, "POST", "/x", now=NOW), now=NOW) is None
    later = NOW + 100
    assert verifier.verify("POST", "/x", b"", auth.sign(KEY, "POST", "/x", now=later), now=later) is None
    assert len(verifier._seen) == 1


@pytest.mark.parametrize("missing", [auth.HEADER_TIME, auth.HEADER_NONCE, auth.HEADER_SIGNATURE])
def test_missing_header_refused(missing):
    headers = sign()
    del headers[missing]
    assert auth.Verifier(KEY).verify("POST", "/api/recording/start", BODY, headers, now=NOW) == "missing signature"


def test_no_header_refused():
    assert auth.Verifier(KEY).verify("GET", "/api/info", b"", {}, now=NOW) == "missing signature"


def test_too_long_nonce_refused():
    headers = sign()
    headers[auth.HEADER_NONCE] = "a" * 65
    assert auth.Verifier(KEY).verify("POST", "/api/recording/start", BODY, headers, now=NOW) == "missing signature"


def test_invalid_timestamp_refused():
    timestamp, nonce = "not-a-number", "ab" * 8
    message = auth._message(timestamp, nonce, "GET", "/api/info", b"")
    signature = hmac.new(KEY.encode(), message, hashlib.sha256).hexdigest()
    headers = {auth.HEADER_TIME: timestamp, auth.HEADER_NONCE: nonce, auth.HEADER_SIGNATURE: signature}
    assert auth.Verifier(KEY).verify("GET", "/api/info", b"", headers, now=NOW) == "invalid timestamp"


def test_sign_without_now_uses_current_time():
    headers = auth.sign(KEY, "GET", "/api/info")
    assert auth.Verifier(KEY).verify("GET", "/api/info", b"", headers) is None


def test_proof_stable_and_depends_on_challenge_and_key():
    first = auth.proof(KEY, "00112233445566778899aabbccddeeff")
    assert first == auth.proof(KEY, "00112233445566778899aabbccddeeff")
    assert len(first) == 64 and int(first, 16) >= 0
    assert first != auth.proof(KEY, "00112233445566778899aabbccddeefe")
    assert first != auth.proof(OTHER_KEY, "00112233445566778899aabbccddeeff")
    assert KEY not in first
