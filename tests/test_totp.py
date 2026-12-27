"""Two-step codes: the arithmetic (RFC 6238's own test vectors) and the recovery codes."""

import base64
from urllib.parse import parse_qs, urlsplit

import pytest

from music_grabber import totp

RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()


@pytest.mark.parametrize("now,code", [(59, "287082"), (1111111109, "081804"), (1111111111, "050471"),
                                      (1234567890, "005924"), (2000000000, "279037"), (20000000000, "353130")])
def test_the_rfc_vectors(now, code):
    assert totp.code_at(RFC_SECRET, now // 30) == code
    assert totp.matching_step(RFC_SECRET, code, now=now) == now // 30


def test_a_code_is_good_for_a_step_either_side_and_only_once():
    code, now = totp.code_at(RFC_SECRET, 1000), 1000 * 30
    assert totp.matching_step(RFC_SECRET, code, now=now + 30) == 1000        # a clock a little ahead or behind
    assert totp.matching_step(RFC_SECRET, code, now=now - 30) == 1000
    assert totp.matching_step(RFC_SECRET, code, now=now + 61) is None
    assert totp.matching_step(RFC_SECRET, code, after=1000, now=now) is None        # used already
    assert totp.matching_step(RFC_SECRET, f" {code[:3]} {code[3:]} ", now=now) == 1000     # as Bitwarden shows it


@pytest.mark.parametrize("junk", [None, 123456, "", "12345", "1234567", "abcdef", "１２３４５６", "9" * 5000, ["1"]])
def test_junk_is_not_a_code(junk):
    assert totp.matching_step(RFC_SECRET, junk) is None
    assert totp.recovery_hash(junk) == ""


def test_the_address_for_the_qr_code():
    secret = totp.new_secret()
    u = urlsplit(totp.uri(secret, "paulo"))
    q = parse_qs(u.query)
    assert (u.scheme, u.netloc, u.path) == ("otpauth", "totp", "/Music%20Grabber%3Apaulo")
    assert q == {"secret": [secret], "issuer": ["Music Grabber"], "algorithm": ["SHA1"], "digits": ["6"], "period": ["30"]}
    assert len(base64.b32decode(secret)) == 20 and secret != totp.new_secret()


def test_recovery_codes_are_read_loosely_and_stored_hashed():
    codes = totp.new_recovery_codes()
    assert len(set(codes)) == 10
    h = totp.recovery_hash(codes[0])
    assert codes[0].replace("-", "") not in h and len(h) == 64
    assert totp.recovery_hash(" " + codes[0].upper().replace("-", " ")) == h
