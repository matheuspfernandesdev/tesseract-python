# PRD — tesseract-python (MVP 1: OCR de imagens via API)

Documento de requisitos derivado de [IDM.md](IDM.md).

## 1. Objetivo do MVP

Entregar uma API HTTP em Python, empacotada em Docker, capaz de receber uma
imagem `.jpg`/`.jpeg`/`.png` e devolver o texto extraído dela via Tesseract OCR.

O MVP precisa ser **deployável em uma VPS** (container único atrás de um proxy
reverso) e **debugável localmente** (hot reload + debugger remoto).

Fora de escopo neste MVP: vídeo, detecção de objetos, PDF, fila assíncrona,
banco de dados, UI.

## 2. Stack escolhida

| Camada | Escolha | Motivo |
|---|---|---|
| Linguagem | Python 3.12 (slim) | suporte atual do ecossistema de visão computacional |
| Framework | FastAPI + Uvicorn | OpenAPI/Swagger automático, validação via Pydantic, async |
| OCR | `tesseract-ocr` (binário) + `pytesseract` | ponto de partida definido no IDM |
| Imagem | `Pillow` + `opencv-python-headless` | validação/decodificação e pré-processamento |
| Config | `pydantic-settings` (`.env`) | configuração tipada, 12-factor |
| Log | `structlog` (JSON em produção, console em dev) | log estruturado pesquisável na VPS |
| Testes | `pytest` + `httpx` + `pytest-cov` | padrão do ecossistema FastAPI |
| Qualidade | `ruff` (lint + format) + `mypy` | gate de build do projeto |
| Debug | `debugpy` | attach remoto de dentro do container |
| Container | Dockerfile multi-stage + Docker Compose | exigência do pedido |

Idiomas Tesseract instalados na imagem: `eng` + `por` (`tesseract-ocr-eng`,
`tesseract-ocr-por`), configuráveis por build arg.

## 3. Arquitetura de pastas

```
.
├── app/
│   ├── main.py                 # criação do app, lifespan, middlewares
│   ├── core/
│   │   ├── config.py           # Settings (pydantic-settings)
│   │   ├── logging.py          # structlog + request_id
│   │   ├── security.py         # API key
│   │   └── errors.py           # exceções de domínio + handlers
│   ├── api/
│   │   ├── router.py           # agrega as rotas v1
│   │   └── v1/
│   │       ├── health.py
│   │       └── ocr.py
│   ├── schemas/
│   │   └── ocr.py              # request/response models
│   └── services/
│       ├── image_validator.py  # formato, magic bytes, tamanho, dimensões
│       ├── preprocess.py       # grayscale, binarização, deskew
│       └── ocr_service.py      # wrapper do pytesseract
├── tests/
│   ├── conftest.py
│   ├── fixtures/               # imagens sintéticas geradas com Pillow
│   └── test_*.py
├── docker/
│   ├── Dockerfile
│   ├── docker-compose.yml      # produção (VPS)
│   └── docker-compose.dev.yml  # dev: hot reload + debugpy
├── docs/
├── .env.example
├── pyproject.toml
└── AGENTS.md
```

Regra de camadas: `api` → `services` → bibliotecas externas. Rotas não
chamam `pytesseract` diretamente; serviços não conhecem objetos HTTP.

## 4. Contrato da API

Base path: `/api/v1`. Documentação interativa em `/docs` (Swagger) e `/redoc`.

| Método | Rota | Descrição |
|---|---|---|
| GET | `/health/live` | processo vivo (sem dependências) |
| GET | `/health/ready` | binário do Tesseract acessível + versão |
| GET | `/api/v1/ocr/languages` | idiomas instalados |
| POST | `/api/v1/ocr` | texto plano extraído |
| POST | `/api/v1/ocr/detailed` | palavras com bounding box e confiança |

`POST /api/v1/ocr` — `multipart/form-data`:

| Campo | Tipo | Default | Regras |
|---|---|---|---|
| `file` | arquivo | obrigatório | JPEG ou PNG, ≤ 10 MB |
| `lang` | string | `por+eng` | apenas idiomas instalados |
| `psm` | int | `3` | 0–13 |
| `preprocess` | bool | `false` | aplica pipeline do RF-06 |

Resposta `200`:

```json
{
  "text": "texto extraído",
  "language": "por+eng",
  "mean_confidence": 91.4,
  "metadata": {
    "filename": "nota.jpg",
    "format": "JPEG",
    "width": 1240,
    "height": 1754,
    "size_bytes": 384512,
    "preprocessed": false,
    "duration_ms": 842,
    "tesseract_version": "5.3.0"
  }
}
```

Erros padronizados (mesmo envelope em todas as falhas):

```json
{ "error": { "code": "UNSUPPORTED_MEDIA_TYPE", "message": "Apenas JPEG e PNG são aceitos.", "request_id": "01J..." } }
```

| HTTP | `code` | Quando |
|---|---|---|
| 400 | `INVALID_IMAGE` | arquivo corrompido ou não decodificável |
| 401 | `UNAUTHORIZED` | API key ausente/inválida |
| 413 | `PAYLOAD_TOO_LARGE` | acima de `MAX_UPLOAD_BYTES` |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | extensão/magic bytes fora de JPEG/PNG |
| 422 | `VALIDATION_ERROR` | parâmetro inválido (`lang`, `psm`) |
| 429 | `RATE_LIMITED` | limite por IP/API key excedido |
| 500 | `INTERNAL_ERROR` | falha não tratada (sem detalhes técnicos no corpo) |
| 504 | `OCR_TIMEOUT` | OCR excedeu `OCR_TIMEOUT_SECONDS` |

## 5. Requisitos não funcionais

- **RNF-01** Container roda como usuário não-root; filesystem da aplicação read-only sempre que possível.
- **RNF-02** Nenhum arquivo é persistido em disco: o upload é processado em memória (`SpooledTemporaryFile` do próprio Starlette) e descartado ao fim da requisição.
- **RNF-03** O texto extraído **não** é gravado em log (pode conter dado sensível); apenas métricas e `request_id`.
- **RNF-04** `OCR_TIMEOUT_SECONDS` (default 30) encerra o OCR; o OCR roda em threadpool para não bloquear o event loop.
- **RNF-05** Toda resposta inclui o header `X-Request-ID`, repetido no log.
- **RNF-06** API key obrigatória em produção (`REQUIRE_API_KEY=true`); a API nunca é exposta sem autenticação na VPS.
- **RNF-07** Imagem final ≤ ~600 MB e healthcheck declarado no Compose.
- **RNF-08** Build e teste passam offline após o build da imagem (nenhuma fixture baixada da internet).

Variáveis de ambiente (`.env.example`):

```
APP_ENV=production
LOG_LEVEL=INFO
API_KEYS=troque-esta-chave
REQUIRE_API_KEY=true
CORS_ORIGINS=
MAX_UPLOAD_BYTES=10485760
MAX_IMAGE_PIXELS=40000000
DEFAULT_OCR_LANG=por+eng
OCR_TIMEOUT_SECONDS=30
RATE_LIMIT_PER_MINUTE=60
TESSERACT_CMD=/usr/bin/tesseract
```

## 6. Comandos do projeto (Commands)

```
build: ruff check app tests && mypy app
test:  pytest -q
run (dev):  docker compose -f docker/docker-compose.dev.yml up --build
run (prod): docker compose -f docker/docker-compose.yml up -d --build
```

---

## Requisitos Funcionais

## [x] RF-01: Estrutura base do projeto e configuração tipada

**Dependências:** nenhuma

Criar o esqueleto do repositório conforme a seção 3.

Critérios de aceite:
- `pyproject.toml` com dependências fixadas (`fastapi`, `uvicorn[standard]`, `pytesseract`, `pillow`, `opencv-python-headless`, `pydantic-settings`, `structlog`, `python-multipart`) e dev (`pytest`, `pytest-cov`, `httpx`, `ruff`, `mypy`, `debugpy`), com versões pinadas.
- `app/core/config.py` expõe `Settings` (pydantic-settings) cobrindo todas as variáveis da seção 5, com `get_settings()` cacheado via `lru_cache`.
- `.env.example` criado com os valores da seção 5; `.env` no `.gitignore`.
- `.gitignore` inclui `.venv`, `__pycache__`, `.pytest_cache`, `.ruff_cache`, `.env`, `docs/agents/ledger.md`.
- `AGENTS.md` criado com a seção `Commands` da seção 6.
- `ruff check app tests` e `mypy app` executam sem erro.

## [x] RF-02: Aplicação FastAPI, healthchecks, log estruturado e erros padronizados

**Dependências:** RF-01

Critérios de aceite:
- `create_app()` em `app/main.py` registra routers, middlewares e exception handlers.
- `GET /health/live` responde `{"status":"ok"}` sem tocar em dependências.
- `GET /health/ready` responde `200` com a versão do Tesseract, ou `503` com `code=DEPENDENCY_UNAVAILABLE` se o binário não responder.
- Middleware gera/propaga `X-Request-ID` (aceita o header do cliente se presente) e injeta no contexto do structlog.
- `structlog` emite JSON quando `APP_ENV=production` e console colorido caso contrário; nível vem de `LOG_LEVEL`.
- Handlers globais convertem exceções de domínio, `RequestValidationError` e exceções não tratadas no envelope de erro da seção 4. `INTERNAL_ERROR` nunca vaza stack trace no corpo (vai só para o log).
- Log de acesso por requisição: método, rota, status, `duration_ms`, `request_id`.

## [ ] RF-03: Validação e sanitização do upload

**Dependências:** RF-02

Critérios de aceite:
- `app/services/image_validator.py` valida, nesta ordem: tamanho (`MAX_UPLOAD_BYTES` → 413), magic bytes reais de JPEG/PNG (**não** confia em `content_type` nem na extensão → 415), decodificação via Pillow `Image.open().verify()` (→ 400), limite de pixels `MAX_IMAGE_PIXELS` (→ 413, protege contra decompression bomb).
- `Image.MAX_IMAGE_PIXELS` configurado a partir de `MAX_IMAGE_PIXELS`.
- O arquivo é lido em chunks; o limite de tamanho é aplicado durante a leitura, sem carregar um upload gigante inteiro em memória.
- Retorna um objeto com `bytes`, `format`, `width`, `height`, `size_bytes`.
- Nomes de arquivo recebidos nunca são usados para montar caminhos em disco.

## [ ] RF-04: Serviço de OCR e endpoint POST /api/v1/ocr

**Dependências:** RF-03

Critérios de aceite:
- `OcrService.extract_text(image_bytes, lang, psm)` usa `pytesseract.image_to_string`, com `TESSERACT_CMD` vindo das Settings.
- `lang` validado contra `pytesseract.get_languages()`; idioma inexistente → 422. `psm` fora de 0–13 → 422.
- Execução em threadpool (`anyio.to_thread.run_sync`) com timeout `OCR_TIMEOUT_SECONDS` → 504 `OCR_TIMEOUT`.
- `mean_confidence` calculada a partir de `image_to_data` (média das palavras com confiança ≥ 0); `null` quando nenhuma palavra é reconhecida.
- Endpoint `POST /api/v1/ocr` devolve exatamente o payload da seção 4; `text` com `\n` preservado e sem espaços sobrando nas bordas.
- `GET /api/v1/ocr/languages` lista os idiomas instalados.
- Imagem válida sem nenhum texto retorna `200` com `text: ""` (não é erro).

## [ ] RF-05: OCR detalhado com bounding boxes e confiança

**Dependências:** RF-04

Critérios de aceite:
- `POST /api/v1/ocr/detailed` retorna `words: [{text, confidence, box:{x,y,width,height}, line, block}]` mais o mesmo bloco `metadata`.
- Baseado em `image_to_data(output_type=DICT)`; entradas vazias ou com `conf == -1` são descartadas.
- Parâmetro `min_confidence` (float, default `0`) filtra as palavras retornadas.
- Mesma validação de upload e os mesmos códigos de erro do RF-04.

## [ ] RF-06: Pré-processamento opcional da imagem

**Dependências:** RF-04

Critérios de aceite:
- `app/services/preprocess.py` com pipeline: grayscale → remoção de ruído (median blur) → binarização adaptativa (Otsu) → deskew por `minAreaRect`.
- Ativado por `preprocess=true` nos dois endpoints de OCR; `false` mantém o comportamento atual (sem regressão).
- `metadata.preprocessed` reflete o uso e `metadata.preprocess_steps` lista as etapas aplicadas.
- Falha no pré-processamento não derruba a requisição: registra warning e segue com a imagem original.
- Teste comparando OCR de uma imagem sintética com ruído com e sem pré-processamento.

## [ ] RF-07: API key, CORS e rate limit

**Dependências:** RF-02

Critérios de aceite:
- Dependência de autenticação valida o header `X-API-Key` contra `API_KEYS` (lista separada por vírgula), usando `secrets.compare_digest`.
- Rotas de OCR exigem a chave quando `REQUIRE_API_KEY=true`; `/health/*` permanecem públicos; ausência/erro → 401 `UNAUTHORIZED` (sem distinguir as duas situações na mensagem).
- Aplicação **falha ao subir** se `APP_ENV=production` e `REQUIRE_API_KEY=true` sem nenhuma chave configurada.
- CORS habilitado apenas para as origens de `CORS_ORIGINS` (vazio = nenhuma origem cross-site liberada); nunca `*` junto de credenciais.
- Rate limit em memória por API key (ou IP, quando a key não é exigida), `RATE_LIMIT_PER_MINUTE`, resposta 429 com `Retry-After`. Limitação documentada: contador por processo — com múltiplas réplicas, migrar para Redis.
- A chave nunca aparece em log nem em mensagem de erro.

## [ ] RF-08: Dockerfile multi-stage e Compose de produção

**Dependências:** RF-04

Critérios de aceite:
- `docker/Dockerfile` multi-stage sobre `python:3.12-slim`: stage `builder` instala dependências em um virtualenv; stage final copia o venv e instala apenas `tesseract-ocr`, `tesseract-ocr-eng`, `tesseract-ocr-por` e `libgl1`/`libglib2.0-0` (requisitos do OpenCV headless), com limpeza do cache do apt.
- `ARG TESSERACT_LANGS="eng por"` permite acrescentar idiomas no build.
- Usuário não-root (`appuser`), `PYTHONUNBUFFERED=1`, `PYTHONDONTWRITEBYTECODE=1`.
- `HEALTHCHECK` apontando para `/health/ready`.
- `CMD` com `uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${WEB_CONCURRENCY:-2}` (sem `--reload`).
- `docker/docker-compose.yml`: porta publicada **apenas em loopback** (`127.0.0.1:8000:8000`, para ficar atrás do proxy reverso), `env_file: .env`, `restart: unless-stopped`, limites de CPU/memória, `read_only: true` com `tmpfs:/tmp`, rotação de log (`json-file`, `max-size`, `max-file`).
- `docker compose -f docker/docker-compose.yml config` válido e `curl /health/ready` responde `200` com o container no ar.

## [ ] RF-09: Ambiente de desenvolvimento com hot reload e debugger remoto

**Dependências:** RF-08

Critérios de aceite:
- `docker/docker-compose.dev.yml`: bind mount do código, `APP_ENV=development`, `LOG_LEVEL=DEBUG`, portas `8000` e `5678`, comando com `--reload`.
- Flag `DEBUGPY_ENABLE=true` sobe o processo sob `debugpy --listen 0.0.0.0:5678`; `DEBUGPY_WAIT=true` aguarda o attach antes de iniciar o servidor.
- `.vscode/launch.json` com a configuração *Attach* (`localhost:5678`, `pathMappings` de `${workspaceFolder}` para `/app`).
- Parar em um breakpoint dentro do handler de `/api/v1/ocr` funciona com o container rodando.

## [ ] RF-10: Testes automatizados

**Dependências:** RF-05, RF-07

Critérios de aceite:
- `conftest.py` com `TestClient`/`httpx.AsyncClient` e settings de teste (`REQUIRE_API_KEY=true` + chave fixa).
- Fixtures de imagem geradas em tempo de execução com Pillow (texto conhecido em PNG e JPEG) — nenhum binário versionado, nenhum download.
- Cobertura: healthchecks; OCR de PNG e JPEG com asserção sobre o texto reconhecido; imagem sem texto; arquivo não-imagem renomeado para `.png` (415); upload acima do limite (413); `lang`/`psm` inválidos (422); 401 sem chave; 429 ao estourar o rate limit; `/ocr/detailed` com `min_confidence`; pré-processamento ligado.
- `pytest -q` verde e cobertura ≥ 80% em `app/services` e `app/api`.
- Testes que dependem do binário do Tesseract são marcados (`@pytest.mark.ocr`) e pulados com mensagem clara quando ele não está instalado.

## [ ] RF-11: Documentação de execução, debug e deploy na VPS

**Dependências:** RF-09, RF-10

Critérios de aceite:
- `README.md` com: visão geral, pré-requisitos, `.env`, subir em dev, subir em produção, tabela de endpoints, exemplos `curl` (incluindo `-H "X-API-Key: ..."`), tabela de variáveis de ambiente e tabela de códigos de erro.
- Seção **Debug**: `docker compose logs -f`, `docker compose exec api bash`, teste do binário (`tesseract --version`, `tesseract /tmp/x.png stdout -l por`), `LOG_LEVEL=DEBUG`, attach do debugpy, uso do Swagger em `/docs`, como rodar a app fora do container.
- Seção **Deploy na VPS**: clone, `.env` de produção, `docker compose up -d --build`, proxy reverso com TLS (exemplo de `server` Nginx com `client_max_body_size 12M`, `proxy_read_timeout 60s` e `proxy_set_header X-Forwarded-For`), firewall liberando só 80/443, `restart: unless-stopped`, atualização (`git pull` + rebuild) e backup/rotação de logs.
- Seção **Troubleshooting**: `TesseractNotFoundError`, idioma ausente (`Failed loading language`), erro de `libGL` do OpenCV, 413 vindo do proxy, OCR lento/timeout, permissão em bind mount.
- `docs/IDM.md` atualizado: status passa de "implementação não iniciada" para o estado real.

---

## Roteiro de execução sugerido

RF-01 → RF-02 → RF-03 → RF-04 → (RF-05, RF-06, RF-07 em qualquer ordem) →
RF-08 → RF-09 → RF-10 → RF-11

## Evolução pós-MVP (não implementar agora)

- Processamento assíncrono com fila (Celery/RQ) para lotes e imagens grandes.
- Suporte a PDF (pdf2image) e multipágina.
- Cache de resultado por hash da imagem.
- `/metrics` Prometheus + dashboard.
- Rate limit distribuído em Redis.
- Alternativas de engine (PaddleOCR, EasyOCR) atrás da mesma interface `OcrService`.
- Análise de vídeo (frames) conforme o IDM.
