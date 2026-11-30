from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "sqlite:///./supplyops.db"

    model_config = SettingsConfigDict(env_file=".env", env_prefix="SUPPLYOPS_", extra="ignore")


settings = Settings()
