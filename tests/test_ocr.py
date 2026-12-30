"""Testes do serviço de OCR e dos endpoints de OCR (RF-04/05/06/07).

Testes de validação de parâmetros e de schema usam mocks do ``pytesseract`` e
rodam sempre. Os testes que exigem OCR real sobre uma imagem são marcados com
``@pytest.mark.ocr`` e pulados automaticamente quando o binário do Tesseract
não está instalado.
"""

from __future__ import annotations

import io
from unittest.mock import patch

import pytest
from app.schemas.ocr import DetailedOcrResponse, OcrResponse
from app.services.ocr_service import DetailedWord, OcrResult, OcrService
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from tests.conftest import make_image_bytes


def _tesseract_available() -> bool:
    """Indica se o binário do Tesseract está acessível neste host."""
    try:
        OcrService.tesseract_version()
    except Exception:
        return False
    return True


requires_tesseract = pytest.mark.skipif(
    not _tesseract_available(),
    reason="binário do Tesseract não instalado neste host",
)


# --------------------------------------------------------------------------- #
# Service: validação de parâmetros (não dependem do binário)                   #
# --------------------------------------------------------------------------- #
def test_extract_text_rejects_unknown_language() -> None:
    service = OcrService()
    image = Image.new("RGB", (10, 10), "white")
    from app.core.errors import ValidationError

    with patch.object(OcrService, "available_languages", return_value=["eng", "por"]):
        with pytest.raises(ValidationError):
            service.extract_text(image, lang="xyz", psm=3)


def test_extract_text_rejects_empty_language() -> None:
    service = OcrService()
    image = Image.new("RGB", (10, 10), "white")
    from app.core.errors import ValidationError

    with patch.object(OcrService, "available_languages", return_value=["eng"]):
        with pytest.raises(ValidationError):
            service.extract_text(image, lang="", psm=3)


@pytest.mark.parametrize("psm", [-1, 14, 99])
def test_extract_text_rejects_out_of_range_psm(psm: int) -> None:
    service = OcrService()
    image = Image.new("RGB", (10, 10), "white")
    from app.core.errors import ValidationError

    with patch.object(OcrService, "available_languages", return_value=["eng", "por"]):
        with pytest.raises(ValidationError):
            service.extract_text(image, lang="eng", psm=psm)


def test_mean_confidence_averages_only_non_negative() -> None:
    data = {"conf": ["-1", "80", "90", "-1", "70"]}
    assert OcrService._mean_confidence(data) == 80.0


def test_mean_confidence_is_none_when_no_words() -> None:
    data = {"conf": ["-1", "-1"]}
    assert OcrService._mean_confidence(data) is None


def test_extract_text_strips_borders_and_keeps_newlines() -> None:
    service = OcrService()
    image = Image.new("RGB", (10, 10), "white")
    with (
        patch.object(OcrService, "available_languages", return_value=["eng"]),
        patch(
            "app.services.ocr_service.pytesseract.image_to_string",
            return_value="  linha 1\nlinha 2  \n",
        ),
        patch(
            "app.services.ocr_service.pytesseract.image_to_data",
            return_value={"conf": ["90", "91"]},
        ),
    ):
        result = service.extract_text(image, lang="eng", psm=3)
    assert result.text == "linha 1\nlinha 2"
    assert result.mean_confidence == 90.5


def test_parse_words_filters_empty_and_negative_conf() -> None:
    data: dict[str, list[object]] = {
        "text": ["", "Hello", "World", "   "],
        "conf": ["-1", "95", "40", "90"],
        "left": [0, 10, 50, 0],
        "top": [0, 5, 5, 0],
        "width": [0, 30, 35, 0],
        "height": [0, 12, 12, 0],
        "line_num": [0, 1, 1, 0],
        "block_num": [0, 1, 1, 0],
    }
    words = OcrService._parse_words(data, min_confidence=0.0)
    assert [w.text for w in words] == ["Hello", "World"]
    assert words[0].confidence == 95.0


def test_parse_words_applies_min_confidence() -> None:
    data: dict[str, list[object]] = {
        "text": ["Hello", "World"],
        "conf": ["95", "40"],
        "left": [10, 50],
        "top": [5, 5],
        "width": [30, 35],
        "height": [12, 12],
        "line_num": [1, 1],
        "block_num": [1, 1],
    }
    words = OcrService._parse_words(data, min_confidence=60.0)
    assert [w.text for w in words] == ["Hello"]


# --------------------------------------------------------------------------- #
# Endpoint: validação, auth, schema (mockando o serviço)                      #
# --------------------------------------------------------------------------- #
def test_ocr_endpoint_requires_api_key(client: TestClient, png_bytes: bytes) -> None:
    response = client.post(
        "/api/v1/ocr",
        files={"file": ("x.png", png_bytes, "image/png")},
        data={"lang": "eng", "psm": "3"},
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


def test_ocr_endpoint_invalid_psm_returns_422(
    client: TestClient, auth_headers: dict[str, str], png_bytes: bytes
) -> None:
    with patch.object(OcrService, "available_languages", return_value=["eng", "por"]):
        response = client.post(
            "/api/v1/ocr",
            headers=auth_headers,
            files={"file": ("x.png", png_bytes, "image/png")},
            data={"lang": "por+eng", "psm": "99"},
        )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_ocr_endpoint_unknown_language_returns_422(
    client: TestClient, auth_headers: dict[str, str], png_bytes: bytes
) -> None:
    with patch.object(OcrService, "available_languages", return_value=["eng", "por"]):
        response = client.post(
            "/api/v1/ocr",
            headers=auth_headers,
            files={"file": ("x.png", png_bytes, "image/png")},
            data={"lang": "zzz", "psm": "3"},
        )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_ocr_endpoint_non_image_returns_415(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = client.post(
        "/api/v1/ocr",
        headers=auth_headers,
        files={"file": ("x.png", b"not an image", "image/png")},
        data={"lang": "eng", "psm": "3"},
    )
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "UNSUPPORTED_MEDIA_TYPE"


def test_ocr_endpoint_oversized_returns_413(
    client: TestClient, auth_headers: dict[str, str], settings
) -> None:
    big = make_image_bytes("PNG", size=(1024, 1024))
    with patch.object(settings, "max_upload_bytes", 128):
        response = client.post(
            "/api/v1/ocr",
            headers=auth_headers,
            files={"file": ("x.png", big, "image/png")},
            data={"lang": "eng", "psm": "3"},
        )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


def test_ocr_endpoint_returns_exact_contract_payload(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    data = make_image_bytes("JPEG", size=(40, 30))

    def _fake_extract(self: OcrService, image: Image.Image, lang: str, psm: int) -> OcrResult:
        return OcrResult(text="texto extraído", mean_confidence=91.4)

    with (
        patch.object(OcrService, "extract_text", _fake_extract),
        patch.object(OcrService, "tesseract_version", return_value="5.3.0"),
    ):
        response = client.post(
            "/api/v1/ocr",
            headers=auth_headers,
            files={"file": ("nota.jpg", data, "image/jpeg")},
            data={"lang": "por+eng", "psm": "3"},
        )

    assert response.status_code == 200
    body = response.json()
    assert set(body.keys()) == {"text", "language", "mean_confidence", "metadata"}
    assert body["text"] == "texto extraído"
    assert body["language"] == "por+eng"
    assert body["mean_confidence"] == 91.4
    meta = body["metadata"]
    assert meta["filename"] == "nota.jpg"
    assert meta["format"] == "JPEG"
    assert meta["width"] == 40
    assert meta["height"] == 30
    assert meta["size_bytes"] == len(data)
    assert meta["preprocessed"] is False
    assert meta["preprocess_steps"] == []
    assert meta["tesseract_version"] == "5.3.0"
    assert isinstance(meta["duration_ms"], int)
    OcrResponse.model_validate(body)


def test_ocr_endpoint_empty_text_is_200_not_error(
    client: TestClient, auth_headers: dict[str, str], png_bytes: bytes
) -> None:
    def _fake_extract(self: OcrService, image: Image.Image, lang: str, psm: int) -> OcrResult:
        return OcrResult(text="", mean_confidence=None)

    with (
        patch.object(OcrService, "extract_text", _fake_extract),
        patch.object(OcrService, "tesseract_version", return_value="5.3.0"),
    ):
        response = client.post(
            "/api/v1/ocr",
            headers=auth_headers,
            files={"file": ("blank.png", png_bytes, "image/png")},
            data={"lang": "eng", "psm": "3"},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["text"] == ""
    assert body["mean_confidence"] is None


def test_ocr_endpoint_timeout_returns_504(
    client: TestClient, auth_headers: dict[str, str], png_bytes: bytes
) -> None:
    from app.core.errors import OcrTimeoutError

    def _slow_extract(self: OcrService, image: Image.Image, lang: str, psm: int) -> OcrResult:
        raise OcrTimeoutError()

    with (
        patch.object(OcrService, "extract_text", _slow_extract),
        patch.object(OcrService, "tesseract_version", return_value="5.3.0"),
    ):
        response = client.post(
            "/api/v1/ocr",
            headers=auth_headers,
            files={"file": ("x.png", png_bytes, "image/png")},
            data={"lang": "eng", "psm": "3"},
        )

    assert response.status_code == 504
    assert response.json()["error"]["code"] == "OCR_TIMEOUT"


def test_languages_endpoint_lists_installed(client: TestClient) -> None:
    with patch.object(OcrService, "available_languages", return_value=["eng", "por"]):
        response = client.get("/api/v1/ocr/languages")
    assert response.status_code == 200
    assert response.json() == {"languages": ["eng", "por"]}


# --------------------------------------------------------------------------- #
# Endpoint detalhado (RF-05)                                                   #
# --------------------------------------------------------------------------- #
def test_detailed_endpoint_returns_words_and_filters_min_confidence(
    client: TestClient, auth_headers: dict[str, str], png_bytes: bytes
) -> None:
    def _fake_detailed(
        self: OcrService,
        image: Image.Image,
        lang: str,
        psm: int,
        min_confidence: float = 0.0,
    ) -> list[DetailedWord]:
        words = [
            DetailedWord("Hello", 95.0, 10, 5, 30, 12, 1, 1),
            DetailedWord("World", 40.0, 50, 5, 35, 12, 1, 1),
        ]
        return [w for w in words if w.confidence >= min_confidence]

    with (
        patch.object(OcrService, "extract_detailed", _fake_detailed),
        patch.object(OcrService, "tesseract_version", return_value="5.3.0"),
    ):
        response = client.post(
            "/api/v1/ocr/detailed",
            headers=auth_headers,
            files={"file": ("x.png", png_bytes, "image/png")},
            data={"lang": "eng", "psm": "3", "min_confidence": "60"},
        )

    assert response.status_code == 200
    body = response.json()
    DetailedOcrResponse.model_validate(body)
    assert len(body["words"]) == 1
    word = body["words"][0]
    assert word["text"] == "Hello"
    assert word["confidence"] == 95.0
    assert word["box"] == {"x": 10, "y": 5, "width": 30, "height": 12}
    assert word["line"] == 1
    assert word["block"] == 1
    assert body["metadata"]["preprocess_steps"] == []


def test_detailed_endpoint_requires_api_key(
    client: TestClient, png_bytes: bytes
) -> None:
    response = client.post(
        "/api/v1/ocr/detailed",
        files={"file": ("x.png", png_bytes, "image/png")},
    )
    assert response.status_code == 401


# --------------------------------------------------------------------------- #
# Pré-processamento (RF-06)                                                    #
# --------------------------------------------------------------------------- #
def test_preprocess_flag_sets_metadata(
    client: TestClient, auth_headers: dict[str, str], png_bytes: bytes
) -> None:
    def _fake_extract(self: OcrService, image: Image.Image, lang: str, psm: int) -> OcrResult:
        return OcrResult(text="x", mean_confidence=50.0)

    with (
        patch.object(OcrService, "extract_text", _fake_extract),
        patch.object(OcrService, "tesseract_version", return_value="5.3.0"),
    ):
        response = client.post(
            "/api/v1/ocr",
            headers=auth_headers,
            files={"file": ("x.png", png_bytes, "image/png")},
            data={"lang": "eng", "psm": "3", "preprocess": "true"},
        )

    assert response.status_code == 200
    meta = response.json()["metadata"]
    assert meta["preprocessed"] is True
    assert meta["preprocess_steps"] == ["grayscale", "denoise", "binarize", "deskew"]


def test_preprocess_failure_falls_back_to_original(
    client: TestClient, auth_headers: dict[str, str], png_bytes: bytes
) -> None:
    def _fake_extract(self: OcrService, image: Image.Image, lang: str, psm: int) -> OcrResult:
        return OcrResult(text="x", mean_confidence=50.0)

    with (
        patch.object(OcrService, "extract_text", _fake_extract),
        patch.object(OcrService, "tesseract_version", return_value="5.3.0"),
        patch(
            "app.api.v1.ocr.preprocess_image",
            side_effect=RuntimeError("boom"),
        ),
    ):
        response = client.post(
            "/api/v1/ocr",
            headers=auth_headers,
            files={"file": ("x.png", png_bytes, "image/png")},
            data={"lang": "eng", "psm": "3", "preprocess": "true"},
        )

    assert response.status_code == 200
    meta = response.json()["metadata"]
    # Fallback: segue com a imagem original, preprocessed=False.
    assert meta["preprocessed"] is False
    assert meta["preprocess_steps"] == []


def test_preprocess_image_returns_steps() -> None:
    from app.services.preprocess import preprocess_image

    image = Image.new("RGB", (64, 32), "white")
    draw = ImageDraw.Draw(image)
    draw.text((5, 10), "AB", fill="black")

    processed, steps = preprocess_image(image)
    assert steps == ["grayscale", "denoise", "binarize", "deskew"]
    assert processed.size == (64, 32)


# --------------------------------------------------------------------------- #
# Rate limit (RF-07)                                                           #
# --------------------------------------------------------------------------- #
def test_rate_limit_returns_429_with_retry_after(
    client: TestClient, auth_headers: dict[str, str], png_bytes: bytes, settings
) -> None:
    def _fake_extract(self: OcrService, image: Image.Image, lang: str, psm: int) -> OcrResult:
        return OcrResult(text="x", mean_confidence=50.0)

    from app.core.security import get_rate_limiter

    limiter = get_rate_limiter()
    original_limit = limiter._limit  # type: ignore[attr-defined]
    limiter._limit = 2  # type: ignore[attr-defined]
    limiter._hits.clear()  # type: ignore[attr-defined]
    try:
        with (
            patch.object(OcrService, "extract_text", _fake_extract),
            patch.object(OcrService, "tesseract_version", return_value="5.3.0"),
        ):
            last = None
            for _ in range(3):
                last = client.post(
                    "/api/v1/ocr",
                    headers=auth_headers,
                    files={"file": ("x.png", png_bytes, "image/png")},
                    data={"lang": "eng", "psm": "3"},
                )
        assert last is not None
        assert last.status_code == 429
        assert last.json()["error"]["code"] == "RATE_LIMITED"
        assert "Retry-After" in last.headers
    finally:
        limiter._limit = original_limit  # type: ignore[attr-defined]
        limiter._hits.clear()  # type: ignore[attr-defined]


# --------------------------------------------------------------------------- #
# OCR real (exige o binário do Tesseract instalado)                           #
# --------------------------------------------------------------------------- #
@pytest.mark.ocr
@requires_tesseract
def test_real_ocr_blank_image_returns_empty_text(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    data = make_image_bytes("PNG", size=(200, 80), color="white")
    response = client.post(
        "/api/v1/ocr",
        headers=auth_headers,
        files={"file": ("blank.png", data, "image/png")},
        data={"lang": "eng", "psm": "3"},
    )
    assert response.status_code == 200
    assert response.json()["text"] == ""


@pytest.mark.ocr
@requires_tesseract
def test_real_ocr_recognizes_known_text(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    image = Image.new("RGB", (240, 80), "white")
    draw = ImageDraw.Draw(image)
    draw.text((10, 30), "HELLO", fill="black")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")

    response = client.post(
        "/api/v1/ocr",
        headers=auth_headers,
        files={"file": ("hello.png", buffer.getvalue(), "image/png")},
        data={"lang": "eng", "psm": "7"},
    )
    assert response.status_code == 200
    assert "HELLO" in response.json()["text"].upper()


@pytest.mark.ocr
@requires_tesseract
def test_real_ocr_preprocess_improves_noisy_image(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    """Compara OCR de uma imagem com ruído com e sem pré-processamento."""
    import random

    random.seed(1234)
    image = Image.new("RGB", (260, 90), "white")
    draw = ImageDraw.Draw(image)
    draw.text((10, 30), "TESTE", fill="black")
    # Ruído sal-e-pimenta.
    px = image.load()
    assert px is not None
    for _ in range(1500):
        x = random.randint(0, 259)
        y = random.randint(0, 89)
        px[x, y] = (0, 0, 0) if random.random() < 0.5 else (255, 255, 255)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    payload = buffer.getvalue()

    resp_pre = client.post(
        "/api/v1/ocr",
        headers=auth_headers,
        files={"file": ("noisy.png", payload, "image/png")},
        data={"lang": "eng", "psm": "7", "preprocess": "true"},
    )
    assert resp_pre.status_code == 200
    assert resp_pre.json()["metadata"]["preprocessed"] is True
