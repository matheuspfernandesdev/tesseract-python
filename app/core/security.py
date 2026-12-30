"""Segurança da API: API key, rate limit e validação de startup (RF-07).

- ``require_api_key``: dependência do FastAPI que valida o header ``X-API-Key``
  contra ``API_KEYS`` usando ``secrets.compare_digest`` (comparação em tempo
  constante). Quando ``REQUIRE_API_KEY=false`` a autenticação é dispensada.
- ``RateLimiter``: contador em memória por API key (ou IP, quando a key não é
  exigida), ``RATE_LIMIT_PER_MINUTE`` requisições por janela de 60s. Responde
  429 com header ``Retry-After``. Limitação conhecida: o contador é por
  processo; com múltiplas réplicas, migrar para Redis.
- ``validate_startup_security``: faz a aplicação **falhar ao subir** se
  ``APP_ENV=production`` e ``REQUIRE_API_KEY=true`` sem nenhuma chave.

A API key nunca é registrada em log nem exposta em mensagem de erro.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections import defaultdict

from fastapi import Request, Security
from fastapi.security import APIKeyHeader

from app.core.config import Settings, get_settings
from app.core.errors import RateLimitedError, UnauthorizedError

API_KEY_HEADER_NAME = "X-API-Key"

# auto_error=False: tratamos a ausência da chave manualmente (401 padronizado).
api_key_header = APIKeyHeader(name=API_KEY_HEADER_NAME, auto_error=False)


class StartupSecurityError(RuntimeError):
    """A configuração de segurança impede a aplicação de subir com segurança."""


def validate_startup_security(settings: Settings) -> None:
    """Valida a configuração de segurança no startup.

    Em produção com ``REQUIRE_API_KEY=true``, exige ao menos uma API key.

    Raises:
        StartupSecurityError: Produção sem nenhuma chave configurada.
    """
    if (
        settings.app_env == "production"
        and settings.require_api_key
        and not settings.api_keys_list
    ):
        raise StartupSecurityError(
            "APP_ENV=production com REQUIRE_API_KEY=true exige ao menos uma "
            "chave em API_KEYS."
        )


def _is_valid_api_key(provided: str, configured: list[str]) -> bool:
    """Compara ``provided`` com as chaves configuradas em tempo constante."""
    # compare_digest para cada chave; o ``any`` abaixo não é early-exit sensível
    # porque cada comparação individual já é em tempo constante.
    return any(secrets.compare_digest(provided, key) for key in configured)


def _client_identity(request: Request, api_key: str | None) -> str:
    """Determina a identidade para o rate limit: a API key ou o IP do cliente."""
    if api_key:
        # Nunca usa a chave em claro como identidade persistida fora de memória;
        # aqui serve apenas como chave de bucket em processo.
        return f"key:{api_key}"
    client = request.client
    host = client.host if client is not None else "unknown"
    return f"ip:{host}"


class RateLimiter:
    """Rate limit em memória por identidade, com janela deslizante simples."""

    def __init__(self, limit_per_minute: int) -> None:
        self._limit = limit_per_minute
        self._window = 60.0
        self._hits: dict[str, list[float]] = defaultdict(list)
        self._lock = threading.Lock()

    def check(self, identity: str) -> None:
        """Registra um hit e valida o limite para ``identity``.

        Raises:
            RateLimitedError: Limite excedido; ``retry_after`` indica os
                segundos até liberar uma vaga.
        """
        if self._limit <= 0:
            return
        now = time.monotonic()
        with self._lock:
            hits = self._hits[identity]
            # Descarta hits fora da janela.
            cutoff = now - self._window
            hits[:] = [t for t in hits if t > cutoff]
            if len(hits) >= self._limit:
                retry_after = max(1, int(self._window - (now - hits[0])) + 1)
                raise RateLimitedError(retry_after=retry_after)
            hits.append(now)


# Instância singleton por processo, dimensionada pelas Settings.
_rate_limiter = RateLimiter(get_settings().rate_limit_per_minute)


def get_rate_limiter() -> RateLimiter:
    """Retorna o rate limiter singleton do processo."""
    return _rate_limiter


async def require_api_key(
    request: Request,
    api_key: str | None = Security(api_key_header),
) -> None:
    """Dependência que impõe autenticação e rate limit às rotas de OCR.

    Fluxo:
        1. Se ``REQUIRE_API_KEY=true``, valida a chave (``X-API-Key``);
           ausência/erro -> 401 ``UNAUTHORIZED`` (sem distinguir os dois casos).
        2. Aplica o rate limit por chave (ou IP, quando a key não é exigida).
    """
    settings = get_settings()
    header_value = api_key

    if settings.require_api_key:
        configured = settings.api_keys_list
        if (
            not header_value
            or not configured
            or not _is_valid_api_key(header_value, configured)
        ):
            # Mensagem genérica: não revela se a chave está ausente ou errada.
            raise UnauthorizedError()

    identity = _client_identity(
        request, header_value if settings.require_api_key else None
    )
    get_rate_limiter().check(identity)
