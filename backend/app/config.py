from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Settings read from environment variables, so no password lives in the code."""

    # For example: postgresql+psycopg://office_hours:PASSWORD@localhost:5432/office_hours
    database_url: str = ""

    # Where people open the app. Sign-in links point here, and browsers may only send
    # changes (POST, PATCH, DELETE) from this origin. https:// also makes cookies Secure.
    app_url: str = "http://localhost:8080"

    # Email for sign-in links. With no SMTP_HOST, links are written to the API's log instead.
    # Gmail: smtp.gmail.com, port 587, your Gmail address and an app password.
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_starttls: bool = True
    smtp_username: str | None = None
    smtp_password: str | None = None
    mail_from: str = "Office Hours Queue <no-reply@localhost>"

    login_link_minutes: int = Field(15, gt=0)
    login_links_per_15_minutes: int = Field(5, gt=0)
    session_days: int = Field(14, gt=0)

    # A live queue connection with no changes gets a ping this often, so the page can tell
    # a quiet queue from a dead connection.
    live_ping_seconds: float = Field(25, gt=0)
    # After a change, every open page reads the course again. At most this many do it at
    # once, so they never take all the database connections (see loadtest/README.md).
    live_refreshes_at_once: int = Field(4, gt=0)

    # The instructor's stats page shows the busiest hours in this time zone.
    timezone: str = "America/Chicago"

    # The git commit being run. The deploy sets it; on a laptop it stays "dev".
    app_version: str = "dev"

    # Prometheus metrics are served on this port, apart from the API, so nginx never
    # passes them to the internet. 0 turns the metrics server off (tests).
    metrics_port: int = Field(0, ge=0, le=65535)
    # All addresses, so other containers (the metrics collector) can reach it.
    metrics_address: str = "0.0.0.0"

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, name: str) -> str:
        try:
            ZoneInfo(name)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError(f"{name!r} isn't a time zone, such as America/Chicago") from None
        return name

    @property
    def secure_cookies(self) -> bool:
        return self.app_url.startswith("https://")

    @property
    def app_origin(self) -> str:
        scheme, _, rest = self.app_url.partition("://")
        return f"{scheme}://{rest.split('/', 1)[0]}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
