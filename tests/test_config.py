import pytest

from app.config import ConfigError, load_settings

STRONG_KEY = "x" * 48


def test_development_defaults_are_accepted():
    s = load_settings({})
    assert s.app_env == "development"
    assert s.ai_daily_quota == 10
    assert not s.is_production


def test_production_refuses_the_example_secret_key():
    with pytest.raises(ConfigError):
        load_settings({"APP_ENV": "production", "SECRET_KEY": "change-me"})


def test_production_refuses_a_short_secret_key():
    with pytest.raises(ConfigError):
        load_settings({"APP_ENV": "production", "SECRET_KEY": "x" * 47})


def test_production_accepts_a_strong_secret_key():
    s = load_settings({"APP_ENV": "production", "SECRET_KEY": STRONG_KEY})
    assert s.is_production


def test_unknown_app_env_is_rejected():
    with pytest.raises(ConfigError):
        load_settings({"APP_ENV": "staging"})


def test_non_integer_quota_is_rejected():
    with pytest.raises(ConfigError):
        load_settings({"AI_DAILY_QUOTA": "ten"})
