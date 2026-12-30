"""Exceções de domínio e handlers globais de erro.

Cobre todos os códigos de erro da seção 4 do PRD. O envelope de erro é sempre:

    {"error": {"code": ..., "message": ..., "request_id": ...}}

As exceções `INTERNAL_ERROR` nunca vazam stack trace no corpo da resposta --
o detalhe técnico vai apenas para o log.
"""

from __future__ import annotations

from typing import Any

import structlog
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.logging import get_request_id

logger = structlog.get_logger(__name__)


class DomainError(Exception):
    """Erro de domínio mapeável para o envelope de erro da API.

    Subclasses definem o `code` e o `http_status`; a mensagem default pode ser
    sobrescrita ao instanciar.
    """

    code: str = "INTERNAL_ERROR"
    http_status: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    default_message: str = "Erro interno."

    def __init__(self, message: str | None = None) -> None:
        self.message = message or self.default_message
        super().__init__(self.message)


class InvalidImageError(DomainError):
    """Arquivo corrompido ou não decodificável (400)."""

    code = "INVALID_IMAGE"
    http_status = status.HTTP_400_BAD_REQUEST
    default_message = "Imagem corrompida ou não decodificável."


class UnauthorizedError(DomainError):
    """API key ausente ou inválida (401)."""

    code = "UNAUTHORIZED"
    http_status = status.HTTP_401_UNAUTHORIZED
    default_message = "Credenciais ausentes ou inválidas."


class PayloadTooLargeError(DomainError):
    """Upload acima de `MAX_UPLOAD_BYTES` (413)."""

    code = "PAYLOAD_TOO_LARGE"
    http_status = status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
    default_message = "Arquivo acima do tamanho máximo permitido."


class UnsupportedMediaTypeError(DomainError):
    """Extensão/magic bytes fora de JPEG/PNG (415)."""

    code = "UNSUPPORTED_MEDIA_TYPE"
    http_status = status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
    default_message = "Apenas JPEG e PNG são aceitos."


class ValidationError(DomainError):
    """Parâmetro inválido (`lang`, `psm`, etc.) (422)."""

    code = "VALIDATION_ERROR"
    http_status = status.HTTP_422_UNPROCESSABLE_ENTITY
    default_message = "Parâmetro de requisição inválido."


class RateLimitedError(DomainError):
    """Limite por IP/API key excedido (429)."""

    code = "RATE_LIMITED"
    http_status = status.HTTP_429_TOO_MANY_REQUESTS
    default_message = "Limite de requisições excedido."

    def __init__(self, message: str | None = None, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class InternalError(DomainError):
    """Falha não tratada (500). Sem detalhes técnicos no corpo."""

    code = "INTERNAL_ERROR"
    http_status = status.HTTP_500_INTERNAL_SERVER_ERROR
    default_message = "Erro interno."


class OcrTimeoutError(DomainError):
    """OCR excedeu `OCR_TIMEOUT_SECONDS` (504)."""

    code = "OCR_TIMEOUT"
    http_status = status.HTTP_504_GATEWAY_TIMEOUT
    default_message = "O processamento de OCR excedeu o tempo limite."


class DependencyUnavailableError(DomainError):
    """Dependência externa (ex.: binário do Tesseract) indisponível (503)."""

    code = "DEPENDENCY_UNAVAILABLE"
    http_status = status.HTTP_503_SERVICE_UNAVAILABLE
    default_message = "Dependência indisponível."


def _error_body(code: str, message: str, request_id: str) -> dict[str, Any]:
    """Monta o envelope de erro padronizado da seção 4 do PRD."""
    return {"error": {"code": code, "message": message, "request_id": request_id}}


async def _domain_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, DomainError)
    request_id = get_request_id()
    headers: dict[str, str] | None = None
    if isinstance(exc, RateLimitedError) and exc.retry_after is not None:
        headers = {"Retry-After": str(exc.retry_after)}
    return JSONResponse(
        status_code=exc.http_status,
        content=_error_body(exc.code, exc.message, request_id),
        headers=headers,
    )


async def _validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    request_id = get_request_id()
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content=_error_body(
            "VALIDATION_ERROR",
            "Parâmetro de requisição inválido.",
            request_id,
        ),
    )


async def _unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    request_id = get_request_id()
    # Stack trace vai só para o log, nunca para o corpo da resposta.
    logger.error(
        "unhandled_exception",
        request_id=request_id,
        exc_info=exc,
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=_error_body(
            "INTERNAL_ERROR",
            InternalError.default_message,
            request_id,
        ),
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Registra os handlers globais de erro no app FastAPI."""
    app.add_exception_handler(DomainError, _domain_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(Exception, _unhandled_error_handler)
