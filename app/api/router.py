"""Agrega as rotas da API.

Os healthchecks ficam na raiz (`/health/*`), fora do base path `/api/v1`,
conforme a tabela da seção 4 do PRD. Rotas de negócio v1 serão agregadas aqui
pelos RFs seguintes sob o prefixo `/api/v1`.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import health, ocr

# Router dos healthchecks (sem o prefixo /api/v1).
health_router = APIRouter()
health_router.include_router(health.router)

# Router das rotas de negócio v1 (consumido pelos RFs 04/05).
api_router = APIRouter(prefix="/api/v1")
api_router.include_router(ocr.router)
