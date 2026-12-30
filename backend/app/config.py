from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Syncral"
    database_url: str = "postgresql+asyncpg://yapspawn:yapspawn@localhost:5432/yapspawn"
    app_token: str = ""
    syncral_owner_email: str = ""
    google_signin_redirect_uri: str = ""
    worker_token: str = ""
    youtube_api_key: str = ""
    youtube_oauth_client_id: str = ""
    youtube_oauth_client_secret: str = ""
    youtube_oauth_redirect_uri: str = ""
    youtube_oauth_state_secret: str = ""
    youtube_token_encryption_key: str = ""
    twitch_client_id: str = ""
    twitch_client_secret: str = ""
    ai_base_url: str = ""
    ai_api_key: str = ""
    ai_model: str = ""
    media_storage_dir: str = "/data/media"
    ytdlp_executable: str = "yt-dlp"
    youtube_cookies: str = ""
    youtube_cookies_b64: str = ""
    acquisition_timeout_seconds: int = 1800
    postiz_base_url: str = "https://api.postiz.com/public/v1"
    postiz_api_key: str = ""
    job_lease_seconds: int = 1200
    worker_poll_seconds: int = 5
    auto_monitor_rising: bool = True
    rising_monitor_seconds: int = 900
    auto_discover: bool = True
    discovery_interval_seconds: int = 43200
    aws_endpoint_url_s3: str = ""
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    aws_region: str = "us-east-2"
    aws_s3_bucket: str = "yapspawn-media"
    transcription_base_url: str = ""
    transcription_api_key: str = ""
    transcription_model: str = ""
    github_engine2_token: str = ""
    github_engine2_repo: str = "capredbeard08/YAPSPAWN"
    github_engine2_ref: str = "feature/engine2-generator-app"
    github_engine2_workflow: str = "engine2-render.yml"
    # Engine 3 worker runs on GitHub Actions too and reuses GITHUB_ENGINE2_TOKEN.
    github_engine3_workflow: str = "engine3-worker.yml"
    github_engine3_ref: str = "feature/engine2-generator-app"
    engine2_cache_dir: str = "/tmp/syncral-engine2"
    engine2_tick_token: str = ""
    # Engine 3 (stick studio): Gemini primary writer, Cerebras and Groq fallback.
    gemini_api_key: str = ""
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    # Strongest free-tier Gemini text model (December 2026). Change if Google moves it.
    gemini_model: str = "gemini-helium"
    # Cerebras fallback. Set CEREBRAS_MODEL=inkling-2-small to use the stronger
    # free Cerebras model when it is offered on the free tier.
    cerebras_api_key: str = ""
    cerebras_model: str = "gpt-oss-120b"
    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "openai/gpt-oss-120b"
    groq_fallback_model: str = "openai/gpt-oss-20b"
    engine3_handle: str = ""
    engine3_voice_dir: str = ""
    # Engine 3 voice provider: chatterbox (default), kokoro or piper.
    engine3_tts: str = "chatterbox"
    engine3_tts_model: str = "nano"
    engine3_tts_exaggeration: float = 0.7
    engine3_tts_reference: str = ""
    # Kokoro voice for Engine 3 when STICK_TTS=kokoro (am_michael, af_heart or bm_george).
    engine3_kokoro_voice: str = "am_michael"
    engine3_cache_dir: str = "/tmp/syncral-engine3"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
