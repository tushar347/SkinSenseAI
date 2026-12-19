"""The TOTP implementation must match the RFCs, not itself.

The dangerous way to test this is to compute a code with `code_now` and check
`verify` accepts it: that passes even if both halves share the same wrong
truncation. So the vectors here come from RFC 4226 Appendix D and RFC 6238
Appendix B, which were computed by the authors of the standards.

The SHA-1 vectors use the RFC's own ASCII secret, "12345678901234567890".
"""

import importlib

import pytest

totp = importlib.import_module("backend.app.core.totp")


# RFC 4226 Appendix D: the 10 HOTP values for the secret below.
RFC4226_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # base32 of b"12345678901234567890"
RFC4226_VECTORS = [
    (0, "755224"),
    (1, "287082"),
    (2, "359152"),
    (3, "969429"),
    (4, "338314"),
    (5, "254676"),
    (6, "287922"),
    (7, "162583"),
    (8, "399871"),
    (9, "520489"),
]

# RFC 6238 Appendix B, SHA-1 rows only: (unix time, expected 8-digit code).
# The 8-digit values are truncated to 6 here, which is what the default emits.
RFC6238_VECTORS = [
    (59, "94287082"),
    (1111111109, "07081804"),
    (1111111111, "14050471"),
    (1234567890, "89005924"),
    (2000000000, "69279037"),
    (20000000000, "65353130"),
]


@pytest.mark.parametrize("counter,expected", RFC4226_VECTORS)
def test_hotp_matches_rfc4226(counter: int, expected: str) -> None:
    assert totp.code_at(RFC4226_SECRET, counter) == expected


@pytest.mark.parametrize("timestamp,expected", RFC6238_VECTORS)
def test_totp_matches_rfc6238(timestamp: int, expected: str) -> None:
    """The 6-digit value is the **last** six digits of the RFC's 8-digit one.

    Truncation is `value % 10**digits`, so a 6-digit code is the tail of the
    8-digit code, not its head.
    """
    assert totp.code_now(RFC4226_SECRET, at=float(timestamp)) == expected[-6:]


def test_the_rfc_secret_decodes_to_the_documented_bytes() -> None:
    """Guards the vectors above: a wrong base32 secret would fail them anyway."""
    assert totp._decode_secret(RFC4226_SECRET) == b"12345678901234567890"


def test_secrets_are_160_bits_and_unique() -> None:
    first, second = totp.generate_secret(), totp.generate_secret()
    assert first != second
    # 20 bytes -> 32 base32 characters with no padding.
    assert len(first) == 32
    assert len(totp._decode_secret(first)) == 20


def test_generated_secrets_are_valid_base32() -> None:
    assert totp.code_at(totp.generate_secret(), 1).isdigit()


def test_a_pasted_secret_is_normalised() -> None:
    """Users paste secrets with spaces, dashes and lower case."""
    secret = totp.generate_secret()
    pasted = f"  {secret.lower()[:8]}-{secret[8:]}  "
    assert totp.code_at(pasted, 5) == totp.code_at(secret, 5)


def test_verify_accepts_the_current_code() -> None:
    secret = totp.generate_secret()
    assert totp.verify(secret, totp.code_now(secret)) is True


def test_verify_accepts_the_previous_and_next_step() -> None:
    """±1 step absorbs clock drift between the server and the phone."""
    secret = totp.generate_secret()
    now = 1_700_000_000.0
    assert totp.verify(secret, totp.code_now(secret, at=now - totp.PERIOD), at=now) is True
    assert totp.verify(secret, totp.code_now(secret, at=now + totp.PERIOD), at=now) is True


def test_verify_rejects_a_code_from_outside_the_window() -> None:
    secret = totp.generate_secret()
    now = 1_700_000_000.0
    assert totp.verify(secret, totp.code_now(secret, at=now - 10 * totp.PERIOD), at=now) is False
    assert totp.verify(secret, totp.code_now(secret, at=now + 10 * totp.PERIOD), at=now) is False


def test_verify_rejects_malformed_codes_without_touching_the_secret() -> None:
    secret = totp.generate_secret()
    for candidate in ("", "   ", "abcdef", "12345", "1234567", "12 34 56"):
        assert totp.verify(secret, candidate) is False


def test_verify_tolerates_spaces_in_a_typed_code() -> None:
    secret = totp.generate_secret()
    code = totp.code_now(secret)
    assert totp.verify(secret, f"{code[:3]} {code[3:]}") is True


def test_a_secret_from_another_account_is_rejected() -> None:
    mine, theirs = totp.generate_secret(), totp.generate_secret()
    assert totp.verify(mine, totp.code_now(theirs)) is False


def test_an_invalid_base32_secret_raises() -> None:
    with pytest.raises(ValueError):
        totp.code_at("not base32 !!", 1)


def test_the_provisioning_uri_is_an_otpauth_totp_uri() -> None:
    secret = totp.generate_secret()
    uri = totp.provisioning_uri(secret, "user@example.com")
    assert uri.startswith("otpauth://totp/")
    assert f"secret={secret}" in uri
    assert "issuer=SkinSense%20AI" in uri
    assert "algorithm=SHA1" in uri
    assert "digits=6" in uri
    assert "period=30" in uri


def test_the_provisioning_uri_escapes_the_account_name() -> None:
    uri = totp.provisioning_uri(totp.generate_secret(), "a b+c@example.com")
    assert " " not in uri
    assert "a%20b%2Bc%40example.com" in uri


def test_the_defaults_are_what_authenticator_apps_assume() -> None:
    assert totp.DIGITS == 6
    assert totp.PERIOD == 30
    assert totp.DEFAULT_WINDOW == 1
