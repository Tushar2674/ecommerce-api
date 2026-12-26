from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    redis_url: str = ""
    database_url: str
    jwt_secret: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    rate_limit_enabled: bool = True
    brevo_api_key: str = ""
    mail_from: str = ""
    mail_from_name: str = "Shopyholic"
    otp_ttl_minutes: int = 10
    otp_max_attempts: int = 5
    otp_max_requests_per_10min: int = 3
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = ""
    google_api_key: str = ""
    gemini_chat_model: str = "gemini-3.5-flash-lite"
    gemini_embed_model: str = "gemini-embedding-001"
    chroma_dir: str = "./chroma_data"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
