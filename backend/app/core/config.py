"""Application configuration loaded from environment variables."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings shared by the backend and database layer."""

    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/interview"
    llm_service_url: str = "http://localhost:8001"
    confidence_service_url: str = "http://localhost:8002"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
