"""Application configuration loaded from environment variables."""

from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    """Runtime settings shared by the backend and database layer."""

    database_url: str | None = None
    postgres_db: str | None = None
    postgres_user: str | None = None
    postgres_password: SecretStr | None = None
    database_host: str = "localhost"
    database_port: int = 5432
    llm_service_url: str = "http://localhost:8001"
    ai_provider: Literal["gemini", "qwen"] = "gemini"
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_api_key: SecretStr | None = None
    confidence_service_url: str = "http://localhost:8002"
    upload_dir: str = "uploads"
    max_upload_size_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)
    service_timeout_seconds: float = Field(default=5.0, gt=0)
    answer_evaluation_timeout_seconds: float = Field(default=60.0, gt=0, le=300)
    max_follow_ups_per_question: int = Field(default=1, ge=0, le=2)
    answer_evaluation_lease_seconds: int = Field(default=120, ge=60, le=600)
    auth_session_ttl_seconds: int = Field(default=604800, ge=300, le=2592000)
    auth_cookie_secure: bool = False
    app_origin: str = "http://localhost:5173"

    @model_validator(mode="after")
    def build_database_url(self) -> "Settings":
        """Use an explicit URL when supplied, otherwise safely assemble Compose PG settings."""
        if self.database_url:
            return self
        if not all((self.postgres_db, self.postgres_user, self.postgres_password)):
            raise ValueError(
                "Configure DATABASE_URL or POSTGRES_DB, POSTGRES_USER, and POSTGRES_PASSWORD"
            )
        self.database_url = URL.create(
            drivername="postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.database_host,
            port=self.database_port,
            database=self.postgres_db,
        ).render_as_string(hide_password=False)
        return self

    @model_validator(mode="after")
    def normalize_empty_gemini_key(self) -> "Settings":
        if self.gemini_api_key and not self.gemini_api_key.get_secret_value().strip():
            self.gemini_api_key = None
        return self

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
