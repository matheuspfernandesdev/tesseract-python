# syntax=docker/dockerfile:1

# ---------------------------------------------------------------------------
# Stage 1: builder -- instala as dependências em um virtualenv isolado.
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS builder

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Ferramentas de build apenas no builder (não vão para a imagem final).
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

# Virtualenv dedicado, copiado inteiro para o estágio final.
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /app

# Instala só as dependências de runtime (sem o extra "dev").
COPY pyproject.toml README.md ./
COPY app ./app
RUN pip install .

# ---------------------------------------------------------------------------
# Stage 2: final -- runtime enxuto com Tesseract e libs do OpenCV headless.
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS final

# Idiomas do Tesseract instalados na imagem (configurável no build).
ARG TESSERACT_LANGS="eng por"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH" \
    TESSERACT_CMD=/usr/bin/tesseract

# tesseract-ocr + idiomas; libgl1/libglib2.0-0 são exigidos pelo OpenCV headless.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        tesseract-ocr \
        libgl1 \
        libglib2.0-0 \
    && for lang in $TESSERACT_LANGS; do \
         apt-get install -y --no-install-recommends "tesseract-ocr-$lang"; \
       done \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

# Usuário não-root (RNF-01).
RUN useradd --create-home --uid 1000 appuser

# Copia o virtualenv pronto e o código da aplicação.
COPY --from=builder /opt/venv /opt/venv
WORKDIR /app
COPY app ./app
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

USER appuser

EXPOSE 8000

# Healthcheck aponta para o readiness (binário do Tesseract acessível).
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health/ready').status==200 else 1)"

ENTRYPOINT ["entrypoint.sh"]
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${WEB_CONCURRENCY:-2}"]
