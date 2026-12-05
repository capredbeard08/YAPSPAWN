from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "YAPSPAWN API"
    database_url: str = "postgresql+asyncpg://yapspawn:yapspawn@localhost:5432/yapspawn"
    worker_token: str = ""
    job_lease_seconds: int = 900

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
