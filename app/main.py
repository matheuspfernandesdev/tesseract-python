"""Criação da aplicação FastAPI.

`create_app()` configura o log estruturado, registra o middleware de
`request_id`/log de acesso, os routers e os exception handlers globais.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router, health_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestIDMiddleware
from app.core.security import validate_startup_security


def create_app() -> FastAPI:
    """Monta e devolve a instância da aplicação FastAPI."""
    settings = get_settings()
    configure_logging(settings)

    # RF-07: falha ao subir se produção exigir chave e nenhuma estiver configurada.
    validate_startup_security(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # Revalida no ciclo de vida (defensivo; create_app já validou).
        validate_startup_security(get_settings())
        yield

    app = FastAPI(
        title="tesseract-python",
        description="API HTTP de OCR de imagens via Tesseract.",
        version="0.1.0",
        lifespan=lifespan,
    )

    app.add_middleware(RequestIDMiddleware)

    # RF-07: CORS restrito às origens configuradas; nunca "*" com credenciais.
    cors_origins = settings.cors_origins_list
    if cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    register_exception_handlers(app)

    app.include_router(health_router)
    app.include_router(api_router)

    return app


app = create_app()
