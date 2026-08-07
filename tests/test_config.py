"""Configuration safety checks."""

import pytest

from appointment_api.config import (
    DEV_JWT_SECRET,
    MIN_JWT_SECRET_BYTES,
    InsecureConfigurationError,
    Settings,
    assert_production_ready,
)


def test_default_secret_is_rejected():
    """Shipping the built-in development secret must fail loudly at startup.

    Passed explicitly: the test environment sets JWT_SECRET, so a bare
    `Settings()` would pick that up instead of the default.
    """
    with pytest.raises(InsecureConfigurationError, match="development value"):
        assert_production_ready(Settings(jwt_secret=DEV_JWT_SECRET))


def test_short_secret_is_rejected():
    """RFC 7518 section 3.2: an HS256 key must be at least 32 bytes."""
    short = Settings(jwt_secret="x" * (MIN_JWT_SECRET_BYTES - 1))
    with pytest.raises(InsecureConfigurationError, match="at least 32 bytes"):
        assert_production_ready(short)


def test_sufficiently_long_custom_secret_accepted():
    assert_production_ready(Settings(jwt_secret="y" * MIN_JWT_SECRET_BYTES))


def test_multibyte_secret_measured_in_bytes_not_characters():
    """31 three-byte characters is 93 bytes — long enough, despite the count."""
    assert_production_ready(Settings(jwt_secret="漢" * 31))
