from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker

from resolveos.api.middleware import install
from resolveos.api.router import router
from resolveos.auth.service import LoginWindow
from resolveos.core.config import Settings
from resolveos.persistence.database import engine_for


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = engine_for(config)
        app.state.sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            yield
        finally:
            await engine.dispose()

    app = FastAPI(
        title=config.app_name,
        version=config.app_version,
        lifespan=lifespan,
        docs_url=None if config.environment == "production" else "/docs",
        redoc_url=None,
        openapi_url=None if config.environment == "production" else "/openapi.json",
        redirect_slashes=False,
    )
    app.state.settings = config
    app.state.logins = LoginWindow()
    install(app, "DEBUG" if config.debug else config.log_level)
    app.include_router(router)
    return app
