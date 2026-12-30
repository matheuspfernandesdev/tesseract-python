"""Serviço de OCR -- wrapper fino em volta do ``pytesseract`` (RF-04).

A regra de camadas do PRD (seção 3) determina que apenas os serviços conhecem o
``pytesseract``; as rotas chamam este serviço. O serviço:

- aponta o ``pytesseract`` para o binário definido em ``TESSERACT_CMD``;
- valida ``lang`` (contra os idiomas instalados) e ``psm`` (0--13);
- extrai o texto com ``image_to_string`` e a confiança média com
  ``image_to_data``;
- expõe a lista de idiomas instalados.

A execução pesada (chamada ao binário do Tesseract) é bloqueante; o agendamento
em threadpool com timeout fica a cargo da camada de API (RF-04), que usa
``anyio.to_thread.run_sync`` com ``OCR_TIMEOUT_SECONDS``.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytesseract
import structlog
from PIL import Image

from app.core.config import get_settings
from app.core.errors import ValidationError

logger = structlog.get_logger(__name__)

# Faixa válida de Page Segmentation Mode do Tesseract.
_PSM_MIN = 0
_PSM_MAX = 13


@dataclass(frozen=True, slots=True)
class OcrResult:
    """Resultado de uma extração de texto.

    Attributes:
        text: Texto reconhecido, com ``\\n`` preservado e bordas sem espaços.
        mean_confidence: Média das confianças das palavras reconhecidas
            (``>= 0``), ou ``None`` quando nenhuma palavra foi reconhecida.
    """

    text: str
    mean_confidence: float | None


@dataclass(frozen=True, slots=True)
class DetailedWord:
    """Uma palavra reconhecida com confiança e posição (RF-05).

    Attributes:
        text: Texto da palavra.
        confidence: Confiança reportada pelo Tesseract (``>= 0``).
        x: Coordenada X do canto superior esquerdo do bounding box.
        y: Coordenada Y do canto superior esquerdo do bounding box.
        width: Largura do bounding box.
        height: Altura do bounding box.
        line: Índice da linha (``line_num``) do Tesseract.
        block: Índice do bloco (``block_num``) do Tesseract.
    """

    text: str
    confidence: float
    x: int
    y: int
    width: int
    height: int
    line: int
    block: int


class OcrService:
    """Wrapper de OCR sobre o ``pytesseract``."""

    def __init__(self) -> None:
        settings = get_settings()
        # Aponta o pytesseract para o binário configurado nas Settings.
        pytesseract.pytesseract.tesseract_cmd = settings.tesseract_cmd

    def available_languages(self) -> list[str]:
        """Lista os idiomas instalados no Tesseract."""
        return list(pytesseract.get_languages())

    def _validate_lang(self, lang: str) -> None:
        """Valida ``lang`` contra os idiomas instalados.

        ``lang`` pode combinar idiomas com ``+`` (ex.: ``por+eng``); todos os
        componentes precisam estar instalados.
        """
        installed = set(self.available_languages())
        requested = [part for part in lang.split("+") if part]
        if not requested:
            raise ValidationError("Parâmetro 'lang' não pode ser vazio.")
        missing = [part for part in requested if part not in installed]
        if missing:
            raise ValidationError(
                f"Idioma(s) não instalado(s): {', '.join(missing)}."
            )

    @staticmethod
    def _validate_psm(psm: int) -> None:
        """Valida ``psm`` dentro da faixa 0--13."""
        if psm < _PSM_MIN or psm > _PSM_MAX:
            raise ValidationError(
                f"Parâmetro 'psm' deve estar entre {_PSM_MIN} e {_PSM_MAX}."
            )

    @staticmethod
    def _mean_confidence(data: dict[str, list[object]]) -> float | None:
        """Calcula a média das confianças das palavras reconhecidas.

        Considera apenas palavras com confiança ``>= 0`` (o Tesseract usa ``-1``
        para entradas sem texto). Retorna ``None`` quando nenhuma palavra é
        reconhecida.
        """
        confidences: list[float] = []
        for raw in data.get("conf", []):
            if isinstance(raw, int | float | str):
                try:
                    conf = float(raw)
                except (TypeError, ValueError):
                    continue
                if conf >= 0:
                    confidences.append(conf)
        if not confidences:
            return None
        return round(sum(confidences) / len(confidences), 1)

    def extract_text(self, image: Image.Image, lang: str, psm: int) -> OcrResult:
        """Extrai texto de uma imagem já decodificada (Pillow).

        Esta chamada é bloqueante (invoca o binário do Tesseract) e deve ser
        agendada em threadpool pela camada de API.

        Args:
            image: Imagem Pillow já aberta.
            lang: Idioma(s) do Tesseract (ex.: ``por+eng``).
            psm: Page Segmentation Mode (0--13).

        Returns:
            OcrResult: Texto reconhecido e confiança média.

        Raises:
            ValidationError: ``lang`` não instalado ou ``psm`` fora da faixa.
        """
        self._validate_lang(lang)
        self._validate_psm(psm)

        config = f"--psm {psm}"
        text = pytesseract.image_to_string(image, lang=lang, config=config)
        data = pytesseract.image_to_data(
            image,
            lang=lang,
            config=config,
            output_type=pytesseract.Output.DICT,
        )
        return OcrResult(text=text.strip(), mean_confidence=self._mean_confidence(data))

    def extract_detailed(
        self, image: Image.Image, lang: str, psm: int, min_confidence: float = 0.0
    ) -> list[DetailedWord]:
        """Extrai palavras com bounding box e confiança (RF-05).

        Baseado em ``image_to_data``. Entradas vazias (sem texto) ou com
        ``conf == -1`` são descartadas. Palavras com confiança abaixo de
        ``min_confidence`` são filtradas.

        Esta chamada é bloqueante (invoca o binário do Tesseract) e deve ser
        agendada em threadpool pela camada de API.

        Args:
            image: Imagem Pillow já aberta.
            lang: Idioma(s) do Tesseract (ex.: ``por+eng``).
            psm: Page Segmentation Mode (0--13).
            min_confidence: Confiança mínima para incluir a palavra.

        Returns:
            Lista de palavras reconhecidas.

        Raises:
            ValidationError: ``lang`` não instalado ou ``psm`` fora da faixa.
        """
        self._validate_lang(lang)
        self._validate_psm(psm)

        config = f"--psm {psm}"
        data = pytesseract.image_to_data(
            image,
            lang=lang,
            config=config,
            output_type=pytesseract.Output.DICT,
        )
        return self._parse_words(data, min_confidence)

    @staticmethod
    def _as_int(value: object, default: int = 0) -> int:
        """Converte um valor do dict do Tesseract para ``int`` com segurança."""
        if isinstance(value, int | float | str):
            try:
                return int(float(value))
            except (TypeError, ValueError):
                return default
        return default

    @classmethod
    def _parse_words(
        cls, data: dict[str, list[object]], min_confidence: float
    ) -> list[DetailedWord]:
        """Converte o dict de ``image_to_data`` em uma lista de palavras.

        Descarta entradas vazias ou com ``conf == -1`` e aplica o filtro de
        confiança mínima.
        """
        texts = data.get("text", [])
        confs = data.get("conf", [])
        lefts = data.get("left", [])
        tops = data.get("top", [])
        widths = data.get("width", [])
        heights = data.get("height", [])
        lines = data.get("line_num", [])
        blocks = data.get("block_num", [])

        words: list[DetailedWord] = []
        for idx, raw_text in enumerate(texts):
            text = str(raw_text).strip()
            if not text:
                continue
            conf_raw = confs[idx] if idx < len(confs) else -1
            try:
                conf = float(conf_raw)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                continue
            if conf < 0 or conf < min_confidence:
                continue
            words.append(
                DetailedWord(
                    text=text,
                    confidence=conf,
                    x=cls._as_int(lefts[idx]) if idx < len(lefts) else 0,
                    y=cls._as_int(tops[idx]) if idx < len(tops) else 0,
                    width=cls._as_int(widths[idx]) if idx < len(widths) else 0,
                    height=cls._as_int(heights[idx]) if idx < len(heights) else 0,
                    line=cls._as_int(lines[idx]) if idx < len(lines) else 0,
                    block=cls._as_int(blocks[idx]) if idx < len(blocks) else 0,
                )
            )
        return words

    @staticmethod
    def tesseract_version() -> str:
        """Versão do binário do Tesseract instalado."""
        return str(pytesseract.get_tesseract_version())
