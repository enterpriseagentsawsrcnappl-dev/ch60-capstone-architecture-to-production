"""Runtime settings, read from environment variables (12-factor)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CAPSTONE_", extra="ignore")

    database_url: str | None = None           # None: in-memory store (tests, local demo)
    model_provider: str = "offline"           # "offline" or "bedrock"
    bedrock_model_id: str = "anthropic.claude-3-5-haiku-20241022-v1:0"
    aws_region: str = "us-east-1"
    memory_retention_days: int = 30           # conversation memory is deleted after this many days
    eval_threshold: float = 0.8               # evaluation gate: minimum share of labelled questions answered right
    cost_budget_per_1000: float = 5.0         # cost gate: projected USD per 1000 conversations
    rollback_budget_seconds: float = 300.0    # rollback drill must finish within this budget
    max_steps: int = 6                        # bound on supervisor hops per turn


@lru_cache
def get_settings() -> Settings:
    return Settings()
