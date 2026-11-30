import secrets

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    database_url: str = "sqlite:///./supplyops.db"
    mcp_organization_id: str = "ORG-DEMO"
    jwt_secret_key: str = Field(default_factory=lambda: secrets.token_urlsafe(32))
    access_token_expire_minutes: int = 30

    model_config = SettingsConfigDict(env_file=".env", env_prefix="SUPPLYOPS_", extra="ignore")


settings = Settings()
