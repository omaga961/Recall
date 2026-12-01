"""Application settings, read from the environment exactly once.

Every other module imports `settings` from here instead of calling os.environ itself, so there
is a single place that knows the variable names, their defaults and their safety rules.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass

from dotenv import load_dotenv

# Loads .env for local development. It never overrides variables that are already set, and it
# is a no-op when the file is missing (CI and production set real environment variables).
load_dotenv()

INSECURE_SECRET_KEY = "change-me"  # noqa: S105 — the placeholder we refuse in production
MIN_SECRET_KEY_LENGTH = 48
VALID_ENVS = frozenset({"development", "test", "production"})


class ConfigError(RuntimeError):
    """Raised at startup when the environment is unsafe or malformed."""


@dataclass(frozen=True)
class Settings:
    app_env: str
    database_url: str
    test_database_url: str
    secret_key: str
    llm_api_key: str
    llm_model: str
    ai_daily_quota: int
    log_level: str

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


def _int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name, str(default))
    try:
        return int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from None


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Build and validate Settings. `env` is injectable so tests never touch os.environ."""
    env = os.environ if env is None else env
    settings = Settings(
        app_env=env.get("APP_ENV", "development"),
        database_url=env.get("DATABASE_URL", "postgresql://recall:recall@localhost:5432/recall"),
        test_database_url=env.get(
            "TEST_DATABASE_URL", "postgresql://recall:recall@localhost:5432/recall_test"
        ),
        secret_key=env.get("SECRET_KEY", INSECURE_SECRET_KEY),
        llm_api_key=env.get("LLM_API_KEY", ""),
        llm_model=env.get("LLM_MODEL", "claude-haiku-5-5"),
        ai_daily_quota=_int(env, "AI_DAILY_QUOTA", 10),
        log_level=env.get("LOG_LEVEL", "INFO").upper(),
    )
    _validate(settings)
    return settings


def _validate(s: Settings) -> None:
    if s.app_env not in VALID_ENVS:
        raise ConfigError(f"APP_ENV must be one of {sorted(VALID_ENVS)}, got {s.app_env!r}")
    if s.ai_daily_quota < 0:
        raise ConfigError("AI_DAILY_QUOTA cannot be negative")
    # A guessable key lets anyone forge a session cookie and log in as any user, so production
    # refuses to start rather than run insecurely.
    if s.is_production and (
        s.secret_key == INSECURE_SECRET_KEY or len(s.secret_key) < MIN_SECRET_KEY_LENGTH
    ):
        raise ConfigError(
            f"SECRET_KEY must be set to {MIN_SECRET_KEY_LENGTH}+ random characters in production"
        )


settings = load_settings()
