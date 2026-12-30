"""Endpoints de OCR (RF-04, RF-05, RF-06, RF-07).

- ``POST /api/v1/ocr``: extrai o texto plano de uma imagem JPEG/PNG.
- ``POST /api/v1/ocr/detailed``: palavras com bounding box e confiança.
- ``GET  /api/v1/ocr/languages``: lista os idiomas instalados no Tesseract.

A regra de camadas do PRD (seção 3) é respeitada: a rota valida o upload
(RF-03), opcionalmente pré-processa (RF-06), delega o OCR ao ``OcrService`` e
nunca chama o ``pytesseract`` diretamente. O OCR, que é bloqueante, roda em
threadpool com um timeout de ``OCR_TIMEOUT_SECONDS``. As rotas de OCR exigem
API key quando ``REQUIRE_API_KEY=true`` e passam pelo rate limit (RF-07).
"""

from __future__ import annotations

import io
import time
from dataclasses import dataclass

import anyio
import anyio.to_thread
import structlog
from fastapi import APIRouter, Depends, File, Form, UploadFile
from PIL import Image, UnidentifiedImageError

from app.core.config import get_settings
from app.core.errors import InvalidImageError, OcrTimeoutError
from app.core.security import require_api_key
from app.schemas.ocr import (
    DetailedOcrResponse,
    LanguagesResponse,
    OcrMetadata,
    OcrResponse,
    Word,
    WordBox,
)
from app.services.image_validator import ValidatedImage, validate_image
from app.services.ocr_service import DetailedWord, OcrResult, OcrService
from app.services.preprocess import preprocess_image

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/ocr", tags=["ocr"])


@dataclass(slots=True)
class _PreparedImage:
    """Imagem pronta para OCR, com metadados de pré-processamento."""

    image: Image.Image
    preprocessed: bool
    preprocess_steps: list[str]


def _open_image(validated: ValidatedImage) -> Image.Image:
    """Abre a imagem já validada a partir dos bytes em memória."""
    try:
        image = Image.open(io.BytesIO(validated.bytes))
        image.load()
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise InvalidImageError() from exc
    return image


def _prepare_image(validated: ValidatedImage, preprocess: bool) -> _PreparedImage:
    """Abre e, se pedido, pré-processa a imagem (RF-06).

    Falha no pré-processamento não derruba a requisição: registra warning e
    segue com a imagem original (``preprocessed=False``).
    """
    image = _open_image(validated)
    if not preprocess:
        return _PreparedImage(image=image, preprocessed=False, preprocess_steps=[])

    try:
        processed, steps = preprocess_image(image)
    except Exception as exc:  # noqa: BLE001 -- fallback resiliente (RF-06)
        logger.warning("preprocess_failed", error=str(exc))
        return _PreparedImage(image=image, preprocessed=False, preprocess_steps=[])

    image.close()
    return _PreparedImage(image=processed, preprocessed=True, preprocess_steps=steps)


def _build_metadata(
    validated: ValidatedImage,
    filename: str,
    prepared: _PreparedImage,
    duration_ms: int,
    tesseract_version: str,
) -> OcrMetadata:
    """Monta o bloco ``metadata`` comum aos dois endpoints de OCR."""
    return OcrMetadata(
        filename=filename,
        format=validated.format,
        width=validated.width,
        height=validated.height,
        size_bytes=validated.size_bytes,
        preprocessed=prepared.preprocessed,
        duration_ms=duration_ms,
        tesseract_version=tesseract_version,
        preprocess_steps=prepared.preprocess_steps,
    )


@router.get("/languages", response_model=LanguagesResponse)
async def list_languages() -> LanguagesResponse:
    """Lista os idiomas instalados no Tesseract."""
    service = OcrService()
    return LanguagesResponse(languages=service.available_languages())


@router.post("", response_model=OcrResponse, dependencies=[Depends(require_api_key)])
async def ocr(
    file: UploadFile = File(...),  # noqa: B008
    lang: str = Form("por+eng"),  # noqa: B008
    psm: int = Form(3),  # noqa: B008
    preprocess: bool = Form(False),  # noqa: B008
) -> OcrResponse:
    """Extrai o texto plano de uma imagem JPEG/PNG.

    Fluxo:
        1. Valida e sanitiza o upload (RF-03).
        2. Opcionalmente aplica o pré-processamento (RF-06).
        3. Valida ``lang``/``psm`` e roda o OCR em threadpool com timeout
           ``OCR_TIMEOUT_SECONDS``.
        4. Monta o payload da seção 4 do PRD.
    """
    settings = get_settings()
    service = OcrService()

    validated = validate_image(file.file)
    prepared = _prepare_image(validated, preprocess)

    started = time.perf_counter()
    try:
        with anyio.fail_after(settings.ocr_timeout_seconds):
            result: OcrResult = await anyio.to_thread.run_sync(
                service.extract_text, prepared.image, lang, psm
            )
    except TimeoutError as exc:
        logger.warning("ocr_timeout", timeout_seconds=settings.ocr_timeout_seconds)
        raise OcrTimeoutError() from exc
    finally:
        prepared.image.close()

    duration_ms = int((time.perf_counter() - started) * 1000)

    # RNF-03: o texto extraído nunca vai para o log, apenas métricas.
    logger.info(
        "ocr_completed",
        language=lang,
        psm=psm,
        preprocessed=prepared.preprocessed,
        duration_ms=duration_ms,
        mean_confidence=result.mean_confidence,
    )

    return OcrResponse(
        text=result.text,
        language=lang,
        mean_confidence=result.mean_confidence,
        metadata=_build_metadata(
            validated,
            file.filename or "",
            prepared,
            duration_ms,
            service.tesseract_version(),
        ),
    )


@router.post(
    "/detailed",
    response_model=DetailedOcrResponse,
    dependencies=[Depends(require_api_key)],
)
async def ocr_detailed(
    file: UploadFile = File(...),  # noqa: B008
    lang: str = Form("por+eng"),  # noqa: B008
    psm: int = Form(3),  # noqa: B008
    preprocess: bool = Form(False),  # noqa: B008
    min_confidence: float = Form(0.0),  # noqa: B008
) -> DetailedOcrResponse:
    """Extrai palavras com bounding box e confiança (RF-05).

    Mesma validação de upload e os mesmos códigos de erro do RF-04. Palavras
    com ``conf == -1`` são descartadas; ``min_confidence`` filtra o restante.
    """
    settings = get_settings()
    service = OcrService()

    validated = validate_image(file.file)
    prepared = _prepare_image(validated, preprocess)

    started = time.perf_counter()
    try:
        with anyio.fail_after(settings.ocr_timeout_seconds):
            words: list[DetailedWord] = await anyio.to_thread.run_sync(
                service.extract_detailed, prepared.image, lang, psm, min_confidence
            )
    except TimeoutError as exc:
        logger.warning("ocr_timeout", timeout_seconds=settings.ocr_timeout_seconds)
        raise OcrTimeoutError() from exc
    finally:
        prepared.image.close()

    duration_ms = int((time.perf_counter() - started) * 1000)

    logger.info(
        "ocr_detailed_completed",
        language=lang,
        psm=psm,
        preprocessed=prepared.preprocessed,
        duration_ms=duration_ms,
        word_count=len(words),
    )

    return DetailedOcrResponse(
        words=[
            Word(
                text=w.text,
                confidence=w.confidence,
                box=WordBox(x=w.x, y=w.y, width=w.width, height=w.height),
                line=w.line,
                block=w.block,
            )
            for w in words
        ],
        language=lang,
        metadata=_build_metadata(
            validated,
            file.filename or "",
            prepared,
            duration_ms,
            service.tesseract_version(),
        ),
    )
