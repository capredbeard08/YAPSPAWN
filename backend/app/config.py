from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "YAPSPAWN"
    database_url: str = "postgresql+asyncpg://yapspawn:yapspawn@localhost:5432/yapspawn"
    app_token: str = ""
    worker_token: str = ""
    youtube_api_key: str = ""
    ai_base_url: str = ""
    ai_api_key: str = ""
    ai_model: str = ""
    media_storage_dir: str = "/data/media"
    ytdlp_executable: str = "yt-dlp"
    acquisition_timeout_seconds: int = 1800
    postiz_base_url: str = ""
    postiz_api_key: str = ""
    job_lease_seconds: int = 1200
    worker_poll_seconds: int = 5
    auto_monitor_rising: bool = True
    rising_monitor_seconds: int = 900
    auto_discover: bool = False
    discovery_interval_seconds: int = 43200
    r2_account_id: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket: str = ""
    r2_public_base_url: str = ""
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
