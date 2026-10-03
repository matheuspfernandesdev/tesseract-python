"""Validação e sanitização de uploads de imagem (RF-03).

O validador aplica, nesta ordem, as seguintes checagens:

1. **Tamanho** -- a leitura é feita em chunks e o limite `MAX_UPLOAD_BYTES` é
   aplicado durante a leitura, de modo que um upload gigante nunca é carregado
   inteiro em memória antes de ser rejeitado (-> ``PayloadTooLargeError`` / 413).
2. **Magic bytes** -- o formato real é detectado pelos primeiros bytes do
   arquivo; nunca confiamos em ``content_type`` nem na extensão informada
   (-> ``UnsupportedMediaTypeError`` / 415).
3. **Decodificação** -- a imagem é verificada via Pillow ``Image.open().verify()``
   (-> ``InvalidImageError`` / 400).
4. **Limite de pixels** -- ``width * height`` é comparado com `MAX_IMAGE_PIXELS`
   para proteger contra *decompression bombs* (-> ``PayloadTooLargeError`` / 413).

Nenhum nome de arquivo recebido é usado para montar caminhos em disco: o serviço
opera inteiramente em memória sobre os bytes do upload.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import BinaryIO, Final

from PIL import Image, UnidentifiedImageError

from app.core.config import get_settings
from app.core.errors import (
    InvalidImageError,
    PayloadTooLargeError,
    UnsupportedMediaTypeError,
)

# Configura o limite global de pixels do Pillow a partir das Settings, protegendo
# contra decompression bombs já na própria decodificação.
Image.MAX_IMAGE_PIXELS = get_settings().max_image_pixels

_CHUNK_SIZE: Final[int] = 64 * 1024

# Magic bytes reais de cada formato aceito.
_JPEG_MAGIC: Final[bytes] = b"\xff\xd8\xff"
_PNG_MAGIC: Final[bytes] = b"\x89PNG\r\n\x1a\n"
# Quantidade de bytes do início do arquivo necessária para detectar o formato.
_MAGIC_PREFIX_LEN: Final[int] = len(_PNG_MAGIC)


@dataclass(frozen=True, slots=True)
class ValidatedImage:
    """Resultado de uma validação de upload bem-sucedida.

    Attributes:
        bytes: Conteúdo bruto completo do upload, já validado.
        format: Formato detectado pelo Pillow (``"JPEG"`` ou ``"PNG"``).
        width: Largura em pixels.
        height: Altura em pixels.
        size_bytes: Tamanho total do upload em bytes.
    """

    bytes: bytes
    format: str
    width: int
    height: int
    size_bytes: int


def _read_within_limit(stream: BinaryIO, max_bytes: int) -> bytes:
    """Lê ``stream`` em chunks, abortando assim que ``max_bytes`` for excedido.

    Nunca materializa mais do que ``max_bytes + _CHUNK_SIZE`` em memória antes de
    rejeitar um upload grande demais.
    """
    buffer = io.BytesIO()
    total = 0
    while True:
        chunk = stream.read(_CHUNK_SIZE)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise PayloadTooLargeError(
                f"Arquivo acima do tamanho máximo permitido ({max_bytes} bytes)."
            )
        buffer.write(chunk)
    return buffer.getvalue()


def _detect_format(data: bytes) -> str:
    """Detecta o formato pelos magic bytes reais (JPEG ou PNG)."""
    if data.startswith(_JPEG_MAGIC):
        return "JPEG"
    if data.startswith(_PNG_MAGIC):
        return "PNG"
    raise UnsupportedMediaTypeError()


def validate_image(stream: BinaryIO) -> ValidatedImage:
    """Valida e sanitiza um upload de imagem a partir de um stream binário.

    Args:
        stream: Objeto file-like aberto em modo binário (ex.: ``UploadFile.file``).

    Returns:
        ValidatedImage: Metadados e bytes validados do upload.

    Raises:
        PayloadTooLargeError: Upload acima de ``MAX_UPLOAD_BYTES`` ou com número
            de pixels acima de ``MAX_IMAGE_PIXELS``.
        UnsupportedMediaTypeError: Magic bytes fora de JPEG/PNG.
        InvalidImageError: Conteúdo não decodificável pelo Pillow.
    """
    settings = get_settings()

    # 1. Tamanho (leitura em chunks, limite aplicado durante a leitura).
    data = _read_within_limit(stream, settings.max_upload_bytes)

    # 2. Magic bytes reais -- não confia em content_type nem na extensão.
    fmt = _detect_format(data)

    # 3. Decodificação via Pillow verify() -- detecta arquivos corrompidos.
    try:
        with Image.open(io.BytesIO(data)) as verifier:
            verifier.verify()
    except Image.DecompressionBombError as exc:
        # verify() pode disparar o guard de decompression bomb do Pillow.
        raise PayloadTooLargeError(
            f"Imagem acima do limite de pixels permitido ({settings.max_image_pixels})."
        ) from exc
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise InvalidImageError() from exc

    # verify() invalida o objeto para leituras futuras; reabrir para ler dimensões.
    try:
        with Image.open(io.BytesIO(data)) as image:
            width, height = image.size
            detected_format = image.format or fmt
    except Image.DecompressionBombError as exc:
        raise PayloadTooLargeError(
            f"Imagem acima do limite de pixels permitido ({settings.max_image_pixels})."
        ) from exc
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise InvalidImageError() from exc

    # 4. Limite de pixels (proteção explícita contra decompression bomb).
    if width * height > settings.max_image_pixels:
        raise PayloadTooLargeError(
            f"Imagem acima do limite de pixels permitido ({settings.max_image_pixels})."
        )

    return ValidatedImage(
        bytes=data,
        format=detected_format,
        width=width,
        height=height,
        size_bytes=len(data),
    )
