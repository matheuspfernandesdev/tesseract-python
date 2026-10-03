"""Configuração do log estruturado (structlog) e contexto de request_id.

- JSON quando `APP_ENV=production`; console colorido caso contrário.
- Nível de log vem de `LOG_LEVEL`.
- O `request_id` da requisição corrente é mantido em um `ContextVar` e
  injetado em todos os eventos de log via `contextvars.merge_contextvars`.
"""

from __future__ import annotations

import logging
from contextvars import ContextVar

import structlog

from app.core.config import Settings

# Armazena o request_id da requisição corrente para injeção automática no log.
_request_id_ctx: ContextVar[str] = ContextVar("request_id", default="")


def set_request_id(request_id: str) -> None:
    """Define o request_id da requisição corrente."""
    _request_id_ctx.set(request_id)


def get_request_id() -> str:
    """Retorna o request_id da requisição corrente (string vazia se ausente)."""
    return _request_id_ctx.get()


def configure_logging(settings: Settings) -> None:
    """Configura o structlog de acordo com o ambiente e o nível de log.

    JSON em produção; console colorido em dev/test. Idempotente.
    """
    level = logging.getLevelNamesMapping().get(settings.log_level.upper(), logging.INFO)

    shared_processors: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
    ]

    renderer: structlog.types.Processor
    if settings.app_env == "production":
        renderer = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer(colors=True)

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )
