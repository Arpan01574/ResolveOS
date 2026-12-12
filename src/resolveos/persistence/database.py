from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from resolveos.core.config import Settings


def engine_for(settings: Settings) -> AsyncEngine:
    return create_async_engine(
        settings.database_url.get_secret_value(),
        pool_size=settings.pool_size,
        max_overflow=0,
        pool_timeout=5,
        pool_pre_ping=True,
        hide_parameters=True,
        # Numeric UTC works even on portable builds without the IANA zone files.
        connect_args={"timeout": 4, "command_timeout": 10, "server_settings": {"timezone": "0"}},
    )
