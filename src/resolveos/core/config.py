from importlib.metadata import version
from typing import Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


class DatabaseSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    database_url: SecretStr

    @field_validator("database_url")
    @classmethod
    def postgres(cls, value: SecretStr) -> SecretStr:
        try:
            url = make_url(value.get_secret_value())
        except (ArgumentError, ValueError):
            raise ValueError("Invalid database URL") from None
        if url.drivername != "postgresql+asyncpg" or not url.host or not url.database:
            raise ValueError("Expected postgresql+asyncpg with host and database")
        return value


class Settings(DatabaseSettings):
    app_name: str = "ResolveOS"
    app_version: str = version("resolveos")
    environment: Literal["development", "testing", "production"] = "development"
    debug: bool = False
    host: str = "127.0.0.1"
    port: int = Field(8000, ge=1, le=65535)
    request_bytes: int = Field(524288, ge=1024, le=4194304)
    read_seconds: float = Field(10, ge=0.1, le=60)
    http_concurrency: int = Field(32, ge=1, le=128)
    login_concurrency: int = Field(2, ge=1, le=8)
    pool_size: int = Field(5, ge=1, le=50)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    jwt_secret: SecretStr
    jwt_issuer: str = Field("resolveos", pattern=r"\S")
    jwt_audience: str = Field("resolveos-api", pattern=r"\S")
    jwt_minutes: int = Field(15, ge=1, le=60)

    @field_validator("jwt_secret")
    @classmethod
    def strong_key(cls, value: SecretStr) -> SecretStr:
        key = value.get_secret_value()
        normalized = "".join(c for c in key.lower() if c.isalnum())
        if (
            len(key.strip()) < 32
            or len(set(key)) < 12
            or any(
                term in normalized
                for term in (
                    "changeme",
                    "replace",
                    "example",
                    "placeholder",
                    "yourjwt",
                    "insecure",
                    "defaultsecret",
                )
            )
        ):
            raise ValueError("Generate JWT_SECRET with secrets.token_urlsafe(48)")
        return value

    @model_validator(mode="after")
    def safe_debug(self) -> Self:
        if self.debug and self.environment != "development":
            raise ValueError("Debug requires development")
        return self
