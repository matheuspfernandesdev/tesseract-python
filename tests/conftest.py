"""Configuração compartilhada dos testes (RF-10).

- Define o ambiente de teste **antes** de qualquer import da aplicação:
  ``APP_ENV=test``, ``REQUIRE_API_KEY=true`` e uma API key fixa.
- Expõe fixtures de ``TestClient`` e de imagens sintéticas (PNG/JPEG) geradas
  em tempo de execução com Pillow -- nenhum binário é versionado nem baixado.
"""

from __future__ import annotations

import io
import os

import pytest

# --------------------------------------------------------------------------- #
# Ambiente de teste -- precisa ser definido ANTES de importar app.*            #
# --------------------------------------------------------------------------- #
TEST_API_KEY = "test-key-123"

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("REQUIRE_API_KEY", "true")
os.environ.setdefault("API_KEYS", TEST_API_KEY)
os.environ.setdefault("RATE_LIMIT_PER_MINUTE", "60")
os.environ.setdefault("TESSERACT_CMD", "tesseract")

from app.core.config import get_settings  # noqa: E402
from app.core.security import get_rate_limiter  # noqa: E402
from app.main import create_app  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402


@pytest.fixture(scope="session")
def api_key() -> str:
    """API key fixa usada nos testes autenticados."""
    return TEST_API_KEY


@pytest.fixture(scope="session")
def auth_headers(api_key: str) -> dict[str, str]:
    """Headers com a API key de teste."""
    return {"X-API-Key": api_key}


@pytest.fixture
def client() -> TestClient:
    """``TestClient`` com o rate limiter zerado entre testes."""
    # Zera o estado do rate limiter em processo para isolar os testes.
    get_rate_limiter()._hits.clear()  # type: ignore[attr-defined]
    return TestClient(create_app())


@pytest.fixture(scope="session")
def settings():  # type: ignore[no-untyped-def]
    """Settings de teste (cacheadas)."""
    return get_settings()


# --------------------------------------------------------------------------- #
# Fixtures de imagem geradas em runtime                                        #
# --------------------------------------------------------------------------- #
def make_image_bytes(
    fmt: str,
    size: tuple[int, int] = (64, 32),
    color: str = "white",
    text: str | None = None,
) -> bytes:
    """Gera os bytes de uma imagem válida no formato pedido.

    Opcionalmente desenha ``text`` em preto para testes de OCR real.
    """
    image = Image.new("RGB", size, color)
    if text:
        draw = ImageDraw.Draw(image)
        draw.text((10, size[1] // 3), text, fill="black")
    buffer = io.BytesIO()
    image.save(buffer, format=fmt)
    return buffer.getvalue()


@pytest.fixture
def png_bytes() -> bytes:
    """PNG branco pequeno."""
    return make_image_bytes("PNG")


@pytest.fixture
def jpeg_bytes() -> bytes:
    """JPEG branco pequeno."""
    return make_image_bytes("JPEG", size=(48, 32))


@pytest.fixture
def png_hello_bytes() -> bytes:
    """PNG com o texto 'HELLO' desenhado (para OCR real)."""
    return make_image_bytes("PNG", size=(240, 80), text="HELLO")
