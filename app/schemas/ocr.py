"""Schemas (Pydantic) de request/response do OCR (RF-04).

O contrato segue exatamente a seção 4 do PRD. Os parâmetros do multipart
(``file``, ``lang``, ``psm``, ``preprocess``) são declarados diretamente na
assinatura da rota via ``Form``/``UploadFile``; aqui ficam apenas os modelos de
resposta.
"""

from __future__ import annotations

from pydantic import BaseModel


class OcrMetadata(BaseModel):
    """Bloco ``metadata`` da resposta de OCR."""

    filename: str
    format: str
    width: int
    height: int
    size_bytes: int
    preprocessed: bool
    duration_ms: int
    tesseract_version: str
    preprocess_steps: list[str] = []


class OcrResponse(BaseModel):
    """Payload de resposta de ``POST /api/v1/ocr`` (seção 4 do PRD)."""

    text: str
    language: str
    mean_confidence: float | None
    metadata: OcrMetadata


class WordBox(BaseModel):
    """Bounding box de uma palavra reconhecida (RF-05)."""

    x: int
    y: int
    width: int
    height: int


class Word(BaseModel):
    """Palavra reconhecida com confiança e posição (RF-05)."""

    text: str
    confidence: float
    box: WordBox
    line: int
    block: int


class DetailedOcrResponse(BaseModel):
    """Payload de resposta de ``POST /api/v1/ocr/detailed`` (RF-05)."""

    words: list[Word]
    language: str
    metadata: OcrMetadata


class LanguagesResponse(BaseModel):
    """Payload de resposta de ``GET /api/v1/ocr/languages``."""

    languages: list[str]
