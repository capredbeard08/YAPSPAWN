from pydantic_settings import BaseSettings, SettingsConfigDict
class Settings(BaseSettings):
    app_name: str = "YAPSPAWN"
    database_url: str = "postgresql+asyncpg://yapspawn:yapspawn@localhost:5432/yapspawn"
    app_token: str = ""
    worker_token: str = ""
    peakcut_base_url: str = ""
    peakcut_cookie: str = ""
    youtube_api_key: str = ""
    ai_base_url: str = ""
    ai_api_key: str = ""
    ai_model: str = ""
    job_lease_seconds: int = 1200
    worker_poll_seconds: int = 5
    peakcut_poll_seconds: int = 5
    peakcut_job_timeout_seconds: int = 21600
    auto_monitor_rising: bool = False
    rising_monitor_seconds: int = 900
    auto_discover: bool = True
    discovery_interval_seconds: int = 43200
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
settings = Settings()
