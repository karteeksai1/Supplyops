from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/supplyops"

    model_config = SettingsConfigDict(env_file=".env", env_prefix="SUPPLYOPS_", extra="ignore")


settings = Settings()
