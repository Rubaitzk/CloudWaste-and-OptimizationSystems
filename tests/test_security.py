"""API key hashing and two-step sign-in (TOTP, RFC 6238)."""
from __future__ import annotations

import base64

from libs import security as S

RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()  # secret-scan-allow: public RFC 6238 test vector


def test_totp_matches_rfc_6238_vectors():
    assert S.totp(RFC_SECRET, at=59, digits=8) == "94287082"
    assert S.totp(RFC_SECRET, at=1111111109, digits=8) == "07081804"


def test_verify_totp_accepts_one_step_of_clock_drift_only():
    code = S.totp(RFC_SECRET, at=1000)
    assert S.verify_totp(RFC_SECRET, code, at=1030) and S.verify_totp(RFC_SECRET, code, at=970)
    assert not S.verify_totp(RFC_SECRET, code, at=1100)
    assert not S.verify_totp(RFC_SECRET, "", at=1000)


def test_new_secret_round_trips():
    secret = S.new_totp_secret()
    assert S.verify_totp(secret, S.totp(secret))
    assert secret in S.otpauth_uri(secret, "a b")


def test_api_key_hash_depends_on_the_server_secret(monkeypatch):
    monkeypatch.setenv("KEY_PEPPER", "one")
    first = S.hash_api_key("cw_abc")
    monkeypatch.setenv("KEY_PEPPER", "two")
    assert S.hash_api_key("cw_abc") != first
    assert S.hash_api_key("cw_abc") != S.legacy_hash_api_key("cw_abc")
