from __future__ import annotations

import runpy
from pathlib import Path

import pytest

_module = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "scripts" / "validate_production_secrets.py")
)
SECRET_NAMES = _module["SECRET_NAMES"]
REQUIRED_DELIVERY_SECRET_NAMES = _module["REQUIRED_DELIVERY_SECRET_NAMES"]
validate_production_secrets = _module["validate_production_secrets"]


def valid_environment() -> dict[str, str]:
    return {
        SECRET_NAMES[0]: "state-key-0123456789abcdef-4f9c2a7e6b1d",
        SECRET_NAMES[1]: "report-key-fedcba9876543210-8a3e5c1d9b2f",
        REQUIRED_DELIVERY_SECRET_NAMES[0]: "123456789:abcdefghijklmnopqrstuvwxyzABCDE",
        REQUIRED_DELIVERY_SECRET_NAMES[1]: "-1001234567890",
    }


def test_production_secret_preflight_accepts_distinct_strong_single_line_keys():
    validate_production_secrets(valid_environment())


@pytest.mark.parametrize("name", SECRET_NAMES)
def test_production_secret_preflight_rejects_missing_key(name):
    environment = valid_environment()
    environment[name] = ""
    with pytest.raises(ValueError, match="is missing"):
        validate_production_secrets(environment)


@pytest.mark.parametrize("name", SECRET_NAMES)
def test_production_secret_preflight_rejects_short_key(name):
    environment = valid_environment()
    environment[name] = "x" * 31
    with pytest.raises(ValueError, match="at least 32 bytes"):
        validate_production_secrets(environment)


@pytest.mark.parametrize("bad_value", ["x" * 32 + "\n", "x" * 32 + "\r", "x" * 32 + "\x00"])
def test_production_secret_preflight_rejects_line_breaks_and_nul(bad_value):
    environment = valid_environment()
    environment[SECRET_NAMES[0]] = bad_value
    with pytest.raises(ValueError, match="single line"):
        validate_production_secrets(environment)


def test_production_secret_preflight_rejects_reused_keys():
    environment = valid_environment()
    environment[SECRET_NAMES[1]] = environment[SECRET_NAMES[0]]
    with pytest.raises(ValueError, match="two distinct values"):
        validate_production_secrets(environment)


@pytest.mark.parametrize(
    "weak_value",
    [
        "a" * 64,
        "ab" * 32,
        "abcd" * 16,
        "abcdefgh" * 8,
    ],
)
def test_production_secret_preflight_rejects_obviously_repetitive_values(weak_value):
    environment = valid_environment()
    environment[SECRET_NAMES[0]] = weak_value
    with pytest.raises(ValueError, match="obviously weak"):
        validate_production_secrets(environment)


@pytest.mark.parametrize("name", REQUIRED_DELIVERY_SECRET_NAMES)
def test_production_secret_preflight_rejects_missing_telegram_delivery_secret(name):
    environment = valid_environment()
    environment[name] = ""
    with pytest.raises(ValueError, match="Required Telegram delivery secret is missing"):
        validate_production_secrets(environment)


def test_production_secret_preflight_rejects_short_telegram_bot_token():
    environment = valid_environment()
    environment[REQUIRED_DELIVERY_SECRET_NAMES[0]] = "short"
    with pytest.raises(ValueError, match="appears too short"):
        validate_production_secrets(environment)


def test_production_secret_preflight_rejects_whitespace_in_telegram_secret():
    environment = valid_environment()
    environment[REQUIRED_DELIVERY_SECRET_NAMES[1]] = "@my channel"
    with pytest.raises(ValueError, match="single token"):
        validate_production_secrets(environment)
