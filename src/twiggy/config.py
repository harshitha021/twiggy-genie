"""Central, typed configuration. Every tunable lives here and is overridable via env / .env."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    # core
    database_url: str = f"sqlite:///{(ROOT / 'twiggy.db').as_posix()}"
    data_dir: Path = ROOT / "data"
    log_level: str = "INFO"
    cors_origins: str = "*"

    # auth
    session_token_ttl_hours: int = 24 * 7
    eval_token_ttl_hours: int = 24
    enable_eval_token: bool = True
    seed_demo_users: bool = True  # the public test logins listed in the README

    # commerce rules
    confirmation_ttl_seconds: int = 300
    high_value_threshold: int = 2000  # strictly greater than this needs a second confirmation
    travel_speed_kmph: float = 25.0
    road_factor: float = 1.3  # road distance ~= straight-line * factor
    min_travel_minutes: int = 5
    delivery_fee: int = 0
    max_qty_per_line: int = 20
    max_lines_per_cart: int = 25

    # simulator: 1 simulated minute lasts 60 / sim_time_scale real seconds
    sim_time_scale: float = 30.0
    sim_tick_seconds: float = 1.0
    sim_enabled: bool = True

    # MCP
    mcp_allowed_hosts: str = "*"

    # Genie LLM (OpenAI-compatible). Empty key => deterministic rule engine.
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_api_key: str = ""
    llm_model: str = "llama-3.3-70b-versatile"
    llm_price_in_per_mtok: float = 0.0
    llm_price_out_per_mtok: float = 0.0
    llm_timeout_seconds: float = 45.0
    llm_max_tool_rounds: int = 8

    # abuse protection (per client IP, per minute) for unauthenticated endpoints
    auth_rate_limit_per_minute: int = Field(default=60, ge=1)

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_api_key.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
