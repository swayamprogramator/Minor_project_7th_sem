"""Database URL configuration tests, including reserved password characters."""

from pydantic import SecretStr
from sqlalchemy.engine import make_url

from app.core.config import Settings


def test_settings_build_safe_database_url_from_postgres_fields():
    settings = Settings(
        database_url=None,
        postgres_db="interview",
        postgres_user="interview_user",
        postgres_password=SecretStr("local@pass:with/slash%"),
        database_host="postgres",
        database_port=5432,
    )
    parsed = make_url(settings.database_url)
    assert parsed.host == "postgres"
    assert parsed.username == "interview_user"
    assert parsed.password == "local@pass:with/slash%"
    assert parsed.database == "interview"
