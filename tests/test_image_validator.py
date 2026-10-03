"""Testes do serviço de validação de upload de imagens (RF-03).

As imagens são geradas sinteticamente com Pillow em tempo de execução; nenhum
binário é baixado da internet ou versionado.
"""

from __future__ import annotations

import io

import pytest
from app.core.config import get_settings
from app.core.errors import (
    InvalidImageError,
    PayloadTooLargeError,
    UnsupportedMediaTypeError,
)
from app.services import image_validator
from app.services.image_validator import ValidatedImage, validate_image
from PIL import Image


def _make_image(fmt: str, size: tuple[int, int] = (32, 24), color: str = "white") -> bytes:
    """Gera os bytes de uma imagem válida no formato pedido."""
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format=fmt)
    return buffer.getvalue()


def test_valid_jpeg_returns_metadata() -> None:
    data = _make_image("JPEG", size=(40, 30))
    result = validate_image(io.BytesIO(data))

    assert isinstance(result, ValidatedImage)
    assert result.format == "JPEG"
    assert result.width == 40
    assert result.height == 30
    assert result.size_bytes == len(data)
    assert result.bytes == data


def test_valid_png_returns_metadata() -> None:
    data = _make_image("PNG", size=(20, 10))
    result = validate_image(io.BytesIO(data))

    assert result.format == "PNG"
    assert result.width == 20
    assert result.height == 10
    assert result.size_bytes == len(data)


def test_oversized_upload_raises_payload_too_large(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "max_upload_bytes", 128)

    data = _make_image("PNG", size=(256, 256))
    assert len(data) > 128

    with pytest.raises(PayloadTooLargeError):
        validate_image(io.BytesIO(data))


def test_size_limit_applied_without_reading_everything(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """O limite de tamanho deve abortar a leitura sem consumir o stream inteiro."""
    settings = get_settings()
    monkeypatch.setattr(settings, "max_upload_bytes", 1024)

    total = 10 * 1024 * 1024  # 10 MB

    class _ExplodingStream:
        def __init__(self, size: int) -> None:
            self._remaining = size

        def read(self, n: int = -1) -> bytes:
            if self._remaining <= 0:
                raise AssertionError("stream lido além do limite de tamanho")
            take = self._remaining if n < 0 else min(n, self._remaining)
            self._remaining -= take
            return b"\x00" * take

    with pytest.raises(PayloadTooLargeError):
        validate_image(_ExplodingStream(total))


def test_rejects_non_image_bytes_via_magic_bytes() -> None:
    with pytest.raises(UnsupportedMediaTypeError):
        validate_image(io.BytesIO(b"this is definitely not an image"))


def test_magic_bytes_ignore_fake_extension_and_content_type() -> None:
    """Um GIF válido (não aceito) deve cair em 415, mesmo sendo imagem real."""
    buffer = io.BytesIO()
    Image.new("RGB", (10, 10), "red").save(buffer, format="GIF")

    with pytest.raises(UnsupportedMediaTypeError):
        validate_image(io.BytesIO(buffer.getvalue()))


def test_corrupted_image_with_valid_magic_raises_invalid_image() -> None:
    """Magic bytes de PNG, mas conteúdo truncado/corrompido -> 400."""
    corrupted = b"\x89PNG\r\n\x1a\n" + b"\x00\x01\x02\x03corrupted-rest"

    with pytest.raises(InvalidImageError):
        validate_image(io.BytesIO(corrupted))


def test_pixel_limit_raises_payload_too_large(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    # Pillow dispara DecompressionBombError acima de ~2x MAX_IMAGE_PIXELS, então
    # usamos um limite baixo e uma imagem que o excede sem disparar o bomb guard.
    monkeypatch.setattr(settings, "max_image_pixels", 100)
    monkeypatch.setattr(image_validator.Image, "MAX_IMAGE_PIXELS", 100)

    data = _make_image("PNG", size=(64, 64))  # 4096 pixels > 100

    with pytest.raises(PayloadTooLargeError):
        validate_image(io.BytesIO(data))


def test_validation_order_size_before_format(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mesmo com bytes não-imagem, o tamanho é checado primeiro."""
    settings = get_settings()
    monkeypatch.setattr(settings, "max_upload_bytes", 4)

    with pytest.raises(PayloadTooLargeError):
        validate_image(io.BytesIO(b"not an image and too large"))
