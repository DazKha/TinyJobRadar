from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    tinyfish_api_key: str = ""
    jev_api_key: str = ""
    deepseek_api_key: str = ""
    deepseek_model: str = "deepseek-flash"
    jev_model: str = "jev-latest"
    database_path: Path = ROOT / "runtime" / "tinyjobradar.db"
    live_validation_mode: bool = False
    detail_fetch_budget: int = 20
    jev_evaluation_budget: int = 30
    max_posting_age_days: int = 30
    active_revalidation_days: int = 3
    sync_concurrency: int = 4
    tinyagent_max_steps: int = Field(default=10, ge=1, le=10)
    tinyagent_max_duration_seconds: int = Field(default=300, ge=300, le=300)
    # TinyFish only accepts the API max_steps bound for accounts with the beta
    # capability. Never omit the bound on a paid run; an unbounded default can
    # exceed this app's per-run and cumulative validation ceilings.
    tinyagent_step_budget_enabled: bool = False
    tinyagent_daily_run_limit: int = Field(default=1, ge=0, le=2)
    timezone: str = "Asia/Ho_Chi_Minh"
    api_base_url: str = "http://localhost:8000"

    model_config = SettingsConfigDict(
        env_file=ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )


settings = Settings()
