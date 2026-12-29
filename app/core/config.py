from functools import lru_cache
from pathlib import Path
from typing import ClassVar

from cachetools import TTLCache
from fastapi_mail import ConnectionConfig
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    debug: bool = False

    # Database
    postgres_db: str = Field(default="bookpulse", repr=False)
    postgres_user: str = Field(default="bookpulse", repr=False)
    postgres_password: str = Field(default="bookpulse", repr=False)
    postgres_port: int = Field(default=5433, repr=False)
    postgres_host: str = Field(default="localhost", repr=False)

    # Redis
    redis_max_connections: int = 20
    redis_host: str = Field(default="localhost", repr=False)
    redis_port: int = Field(default=6379, repr=False)
    redis_db: int = Field(default=0, repr=False)
    redis_password: str | None = Field(default=None, repr=False)

    # JWT Auth settings
    jwt_secret_key: str = Field(
        default="change-this-secret-key-in-production",
        repr=False,
    )
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    email_token_expire_days: int = 1
    password_reset_token_ttl_seconds: int = 30 * 60
    login_attempt_limit: int = 5
    login_attempt_window_seconds: int = 15 * 60
    request_limit: int = 120
    request_window_seconds: int = 60

    login_attempts_cache: ClassVar[TTLCache[tuple[str, str], list[float]]] = TTLCache(
        maxsize=10_000,
        ttl=15 * 60,
    )

    # SMTP
    mail_username: str = Field(default="", repr=False)
    mail_password: SecretStr = Field(default=SecretStr(""), repr=False)
    mail_from: str = Field(default="", repr=False)
    mail_port: int = Field(default=587, repr=False)
    mail_server: str = Field(default="", repr=False)
    mail_from_name: str = "BookPulse"
    mail_starttls: bool = True
    mail_ssl_tls: bool = False
    mail_use_credentials: bool = True
    mail_validate_certs: bool = True

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def sync_database_url(self) -> str:
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def redis_url(self) -> str:
        return f"redis://:{self.redis_password}@{self.redis_host}:{self.redis_port}/{self.redis_db}"

    @property
    def email_configuration(self):
        return ConnectionConfig(
            MAIL_USERNAME=self.mail_username,
            MAIL_PASSWORD=self.mail_password,
            MAIL_FROM=self.mail_from,
            MAIL_PORT=self.mail_port,
            MAIL_SERVER=self.mail_server,
            MAIL_FROM_NAME=self.mail_from_name,
            MAIL_STARTTLS=self.mail_starttls,
            MAIL_SSL_TLS=self.mail_ssl_tls,
            USE_CREDENTIALS=self.mail_use_credentials,
            VALIDATE_CERTS=self.mail_validate_certs,
            TEMPLATE_FOLDER=Path(__file__).parent.parent / "services" / "templates",
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
