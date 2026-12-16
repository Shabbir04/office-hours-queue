from functools import lru_cache

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Settings read from environment variables, so no password lives in the code."""

    # For example: postgresql+psycopg://office_hours:PASSWORD@localhost:5432/office_hours
    database_url: str


@lru_cache
def get_settings() -> Settings:
    return Settings()
