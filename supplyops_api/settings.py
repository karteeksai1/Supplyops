import secrets

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "sqlite:///./supplyops.db"
    mcp_organization_id: str = "ORG-DEMO"
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret_key: str = Field(default_factory=lambda: secrets.token_urlsafe(32))
    access_token_expire_minutes: int = 30
    rate_limit_per_minute: int = Field(default=60, ge=1, le=100_000)
    groq_api_key: SecretStr | None = Field(default=None, validation_alias="GROQ_API_KEY")
    groq_model: str = Field(default="openai/gpt-oss-20b", validation_alias="GROQ_MODEL")

    model_config = SettingsConfigDict(env_file=".env", env_prefix="SUPPLYOPS_", extra="ignore")


settings = Settings()
