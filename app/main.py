"""Criação da aplicação FastAPI.

`create_app()` configura o log estruturado, registra o middleware de
`request_id`/log de acesso, os routers e os exception handlers globais.
"""

from __future__ import annotations

from fastapi import FastAPI

from app.api.router import api_router, health_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestIDMiddleware


def create_app() -> FastAPI:
    """Monta e devolve a instância da aplicação FastAPI."""
    settings = get_settings()
    configure_logging(settings)

    app = FastAPI(
        title="tesseract-python",
        description="API HTTP de OCR de imagens via Tesseract.",
        version="0.1.0",
    )

    app.add_middleware(RequestIDMiddleware)

    register_exception_handlers(app)

    app.include_router(health_router)
    app.include_router(api_router)

    return app


app = create_app()
