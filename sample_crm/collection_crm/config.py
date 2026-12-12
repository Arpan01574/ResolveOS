from typing import Annotated, ClassVar

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

Secret = Annotated[SecretStr, Field(min_length=32, max_length=128)]


class Database(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env.crm", env_prefix="CRM_", extra="ignore", hide_input_in_errors=True
    )
    host: str = Field(default="127.0.0.1", pattern=r"^(127\.0\.0\.1|crm-db|store)$")
    port: int = Field(default=55434, ge=1, le=65535)
    database: str = Field(default="collectcrm", pattern="^collectcrm(_[a-f0-9]{32})?$")
    role: ClassVar[str]

    def engine(self) -> AsyncEngine:
        password: SecretStr = getattr(self, self.role + "_password")
        url = URL.create(
            "postgresql+asyncpg",
            "crm_" + self.role,
            password.get_secret_value(),
            self.host,
            self.port,
            self.database,
        )
        return create_async_engine(
            url,
            hide_parameters=True,
            pool_size=4,
            max_overflow=1,
            connect_args={
                "timeout": 3,
                "command_timeout": 5,
                "server_settings": {"timezone": "0", "statement_timeout": "4000"},
            },
        )


class Owner(Database):
    role = "owner"
    owner_password: Secret


class Provision(Owner):
    api_password: Secret
    diagnostic_password: Secret


class Runtime(Database):
    role = "api"
    api_password: Secret
    api_key: Secret


class Diagnostic(Database):
    role = "diagnostic"
    diagnostic_password: Secret
