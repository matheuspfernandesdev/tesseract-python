"""Endpoints de healthcheck.

- `GET /health/live`: liveness, não toca em dependências.
- `GET /health/ready`: readiness, verifica o binário do Tesseract.
"""

from __future__ import annotations

import pytesseract
import structlog
from fastapi import APIRouter

from app.core.config import get_settings
from app.core.errors import DependencyUnavailableError

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
async def live() -> dict[str, str]:
    """Liveness: responde sempre que o processo está no ar."""
    return {"status": "ok"}


@router.get("/ready")
async def ready() -> dict[str, str]:
    """Readiness: confirma que o binário do Tesseract responde.

    Retorna `200` com a versão do Tesseract ou lança
    `DependencyUnavailableError` (503, `DEPENDENCY_UNAVAILABLE`) se o binário
    não estiver instalado/acessível.
    """
    settings = get_settings()
    pytesseract.pytesseract.tesseract_cmd = settings.tesseract_cmd
    try:
        version = str(pytesseract.get_tesseract_version())
    except Exception as exc:  # TesseractNotFoundError e quaisquer outras falhas
        logger.warning("tesseract_unavailable", error=str(exc))
        raise DependencyUnavailableError(
            "Binário do Tesseract indisponível."
        ) from exc

    return {"status": "ok", "tesseract_version": version}
