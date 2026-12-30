"""Pré-processamento opcional de imagem para OCR (RF-06).

Pipeline aplicado quando ``preprocess=true``:

1. **grayscale** -- conversão para tons de cinza;
2. **denoise** -- remoção de ruído com *median blur*;
3. **binarize** -- binarização adaptativa de Otsu;
4. **deskew** -- correção de inclinação via ``cv2.minAreaRect``.

O pipeline opera inteiramente em memória sobre uma imagem Pillow e devolve
uma nova imagem Pillow pronta para o OCR, junto da lista de etapas aplicadas.

Falhas no pré-processamento **não** derrubam a requisição: a camada de API
captura a exceção, registra um warning e segue com a imagem original. Ainda
assim, as etapas internas são defensivas para maximizar a chance de produzir
uma imagem utilizável.
"""

from __future__ import annotations

import cv2
import numpy as np
import structlog
from PIL import Image

logger = structlog.get_logger(__name__)

# Etapas do pipeline, na ordem de aplicação (expostas em metadata.preprocess_steps).
PREPROCESS_STEPS: list[str] = ["grayscale", "denoise", "binarize", "deskew"]


def _deskew(binary: np.ndarray) -> np.ndarray:
    """Corrige a inclinação de uma imagem binária usando ``cv2.minAreaRect``.

    Trabalha sobre os pixels de primeiro plano (texto). Se não houver pixels
    suficientes para estimar um ângulo, devolve a imagem inalterada.
    """
    # Pixels de texto: assume texto escuro sobre fundo claro após binarização.
    coords = np.column_stack(np.where(binary < 128))
    if coords.shape[0] < 2:
        return binary

    angle = cv2.minAreaRect(coords.astype(np.float32))[-1]
    # minAreaRect devolve ângulos em (-90, 0]; normaliza para um giro pequeno.
    if angle < -45:
        angle = 90 + angle
    # Ângulo desprezível: evita reamostrar sem necessidade.
    if abs(angle) < 0.1:
        return binary

    height, width = binary.shape[:2]
    center = (width / 2, height / 2)
    matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
    rotated: np.ndarray = cv2.warpAffine(
        binary,
        matrix,
        (width, height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )
    return rotated


def preprocess_image(image: Image.Image) -> tuple[Image.Image, list[str]]:
    """Aplica o pipeline de pré-processamento a uma imagem Pillow.

    Args:
        image: Imagem Pillow de entrada (qualquer modo).

    Returns:
        Uma tupla ``(imagem_processada, etapas_aplicadas)``.

    Raises:
        Exception: Qualquer falha do OpenCV/NumPy é propagada para que a camada
            de API registre o warning e caia no fallback com a imagem original.
    """
    # Pillow -> ndarray RGB -> OpenCV.
    rgb = np.array(image.convert("RGB"))

    # 1. grayscale
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)

    # 2. denoise (median blur; kernel ímpar).
    denoised = cv2.medianBlur(gray, 3)

    # 3. binarização de Otsu.
    _, binary = cv2.threshold(denoised, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

    # 4. deskew.
    deskewed = _deskew(binary)

    processed = Image.fromarray(deskewed)
    return processed, list(PREPROCESS_STEPS)
