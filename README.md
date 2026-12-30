# tesseract-python

API HTTP de OCR de imagens via **Tesseract**, empacotada em Docker. Recebe uma
imagem `.jpg`/`.jpeg`/`.png` e devolve o texto extraído (texto plano ou palavras
com bounding box e confiança). Projetada para rodar em uma VPS atrás de um proxy
reverso e ser debugável localmente (hot reload + debugger remoto).

- Framework: FastAPI + Uvicorn (OpenAPI em `/docs` e `/redoc`)
- OCR: `tesseract-ocr` (binário) + `pytesseract`
- Imagem: Pillow + OpenCV headless (pré-processamento)
- Config tipada: `pydantic-settings`; log estruturado: `structlog`

## Pré-requisitos

- Docker e Docker Compose (runtime Linux; funciona no Docker Desktop em Windows/macOS).
- Para rodar fora do container: Python 3.12+ e o binário do Tesseract instalado
  (`tesseract-ocr`, `tesseract-ocr-eng`, `tesseract-ocr-por`).

## Configuração (`.env`)

Copie o exemplo e ajuste:

```bash
cp .env.example .env
```

Variáveis:

| Variável | Default | Descrição |
|---|---|---|
| `APP_ENV` | `production` | `production`, `development` ou `test`. Define formato do log e validação de startup. |
| `LOG_LEVEL` | `INFO` | Nível de log (`DEBUG`, `INFO`, ...). |
| `API_KEYS` | — | Chaves válidas, separadas por vírgula. Obrigatória em produção. |
| `REQUIRE_API_KEY` | `true` | Exige `X-API-Key` nas rotas de OCR. |
| `CORS_ORIGINS` | vazio | Origens liberadas para CORS (vazio = nenhuma cross-site). |
| `MAX_UPLOAD_BYTES` | `10485760` | Tamanho máximo do upload (10 MB). |
| `MAX_IMAGE_PIXELS` | `40000000` | Limite de pixels (proteção contra decompression bomb). |
| `DEFAULT_OCR_LANG` | `por+eng` | Idioma(s) default do OCR. |
| `OCR_TIMEOUT_SECONDS` | `30` | Timeout do OCR; excedido → 504. |
| `RATE_LIMIT_PER_MINUTE` | `60` | Limite de requisições por chave/IP por minuto. |
| `TESSERACT_CMD` | `/usr/bin/tesseract` | Caminho do binário do Tesseract. |

Variáveis extras de desenvolvimento (ver `docker/docker-compose.dev.yml`):
`DEBUGPY_ENABLE`, `DEBUGPY_WAIT`, `UVICORN_RELOAD`, `WEB_CONCURRENCY`.

## Subir em desenvolvimento

Hot reload + debugger remoto (debugpy):

```bash
docker compose -f docker/docker-compose.dev.yml up --build
```

- Código montado via bind mount; alterações recarregam o servidor.
- `APP_ENV=development`, `LOG_LEVEL=DEBUG`, `REQUIRE_API_KEY=false`.
- Portas: `8000` (API) e `5678` (debugpy).

## Subir em produção

```bash
docker compose -f docker/docker-compose.yml up -d --build
```

- Porta publicada **apenas em loopback** (`127.0.0.1:8000`) — fique atrás de um proxy reverso.
- `read_only: true` + `tmpfs:/tmp`, usuário não-root, limites de CPU/memória,
  rotação de log (`json-file`), `restart: unless-stopped`, `HEALTHCHECK` em `/health/ready`.

Verifique a saúde:

```bash
curl http://127.0.0.1:8000/health/ready
```

## Endpoints

| Método | Rota | Descrição |
|---|---|---|
| GET | `/health/live` | Processo vivo (sem dependências). |
| GET | `/health/ready` | Binário do Tesseract acessível + versão. |
| GET | `/api/v1/ocr/languages` | Idiomas instalados. |
| POST | `/api/v1/ocr` | Texto plano extraído. |
| POST | `/api/v1/ocr/detailed` | Palavras com bounding box e confiança. |

Parâmetros (`multipart/form-data`) dos endpoints de OCR:

| Campo | Tipo | Default | Regras |
|---|---|---|---|
| `file` | arquivo | obrigatório | JPEG ou PNG, ≤ 10 MB |
| `lang` | string | `por+eng` | apenas idiomas instalados |
| `psm` | int | `3` | 0–13 |
| `preprocess` | bool | `false` | aplica o pipeline de pré-processamento |
| `min_confidence` | float | `0` | (apenas `/detailed`) filtra palavras |

### Exemplos `curl`

Texto plano:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/ocr \
  -H "X-API-Key: troque-esta-chave" \
  -F "file=@nota.jpg" \
  -F "lang=por+eng" \
  -F "psm=3" \
  -F "preprocess=true"
```

Detalhado (palavras + boxes), filtrando por confiança:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/ocr/detailed \
  -H "X-API-Key: troque-esta-chave" \
  -F "file=@nota.png" \
  -F "min_confidence=60"
```

Idiomas instalados:

```bash
curl http://127.0.0.1:8000/api/v1/ocr/languages
```

Resposta de `/api/v1/ocr`:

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
    "preprocessed": true,
    "duration_ms": 842,
    "tesseract_version": "5.3.0",
    "preprocess_steps": ["grayscale", "denoise", "binarize", "deskew"]
  }
}
```

## Códigos de erro

Envelope padrão em todas as falhas:

```json
{ "error": { "code": "UNSUPPORTED_MEDIA_TYPE", "message": "Apenas JPEG e PNG são aceitos.", "request_id": "01J..." } }
```

| HTTP | `code` | Quando |
|---|---|---|
| 400 | `INVALID_IMAGE` | arquivo corrompido ou não decodificável |
| 401 | `UNAUTHORIZED` | API key ausente/inválida |
| 413 | `PAYLOAD_TOO_LARGE` | acima de `MAX_UPLOAD_BYTES` / `MAX_IMAGE_PIXELS` |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | magic bytes fora de JPEG/PNG |
| 422 | `VALIDATION_ERROR` | parâmetro inválido (`lang`, `psm`) |
| 429 | `RATE_LIMITED` | limite por IP/API key excedido (header `Retry-After`) |
| 500 | `INTERNAL_ERROR` | falha não tratada (sem detalhes técnicos no corpo) |
| 503 | `DEPENDENCY_UNAVAILABLE` | binário do Tesseract indisponível (`/health/ready`) |
| 504 | `OCR_TIMEOUT` | OCR excedeu `OCR_TIMEOUT_SECONDS` |

## Debug

- Logs em tempo real:

  ```bash
  docker compose -f docker/docker-compose.dev.yml logs -f
  ```

- Shell no container:

  ```bash
  docker compose -f docker/docker-compose.dev.yml exec api bash
  ```

- Testar o binário do Tesseract dentro do container:

  ```bash
  tesseract --version
  echo "teste" | tesseract stdin stdout -l por   # ou: tesseract /tmp/x.png stdout -l por
  ```

- Aumentar verbosidade: `LOG_LEVEL=DEBUG` no `.env` / compose.

- Attach do debugpy (VS Code): suba o compose de dev (`DEBUGPY_ENABLE=true`) e
  rode a configuração **Attach to Docker (debugpy)** (`.vscode/launch.json`),
  que conecta em `localhost:5678` mapeando `${workspaceFolder}` → `/app`.
  Com `DEBUGPY_WAIT=true`, o servidor aguarda o attach antes de iniciar.
  Breakpoints no handler de `/api/v1/ocr` são atingidos normalmente.

- Swagger interativo: `http://127.0.0.1:8000/docs` (ou `/redoc`).

- Rodar a app **fora** do container (requer Tesseract instalado no host):

  ```bash
  pip install -e ".[dev]"
  uvicorn app.main:app --reload
  ```

## Deploy na VPS

1. Clone o repositório e crie o `.env` de produção (`APP_ENV=production`,
   `REQUIRE_API_KEY=true`, `API_KEYS=<chaves fortes>`).
2. Suba o serviço:

   ```bash
   docker compose -f docker/docker-compose.yml up -d --build
   ```

3. Proxy reverso com TLS (exemplo Nginx):

   ```nginx
   server {
       listen 443 ssl;
       server_name ocr.exemplo.com;

       # ssl_certificate / ssl_certificate_key ...

       client_max_body_size 12M;

       location / {
           proxy_pass http://127.0.0.1:8000;
           proxy_read_timeout 60s;
           proxy_set_header Host $host;
           proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
           proxy_set_header X-Forwarded-Proto $scheme;
           proxy_set_header X-Request-ID $request_id;
       }
   }
   ```

4. Firewall: libere apenas `80/443` (a API escuta só em loopback).
5. `restart: unless-stopped` já garante religar o container após reboot.
6. Atualização:

   ```bash
   git pull
   docker compose -f docker/docker-compose.yml up -d --build
   ```

7. Backup/rotação de logs: a rotação do `json-file` (`max-size`, `max-file`) já
   está configurada no compose; faça backup do `.env` e dos certificados TLS.

## Troubleshooting

- **`TesseractNotFoundError`**: o binário não está no PATH. Confirme
  `TESSERACT_CMD` e que a imagem instalou `tesseract-ocr`. Teste com
  `tesseract --version` dentro do container.
- **`Failed loading language '...'`**: idioma não instalado. Rebuild com
  `--build-arg TESSERACT_LANGS="eng por <novo>"` ou acrescente o pacote
  `tesseract-ocr-<lang>`.
- **Erro de `libGL` do OpenCV** (`ImportError: libGL.so.1`): a imagem final
  precisa de `libgl1` e `libglib2.0-0` — já instalados no `Dockerfile`.
- **413 vindo do proxy**: aumente `client_max_body_size` no Nginx (ex.: `12M`),
  além do `MAX_UPLOAD_BYTES` da aplicação.
- **OCR lento / timeout (504)**: aumente `OCR_TIMEOUT_SECONDS`, reduza o tamanho
  da imagem, ou ajuste `psm`. O OCR roda em threadpool para não bloquear o loop.
- **Permissão em bind mount (dev)**: o container roda como `appuser` (uid 1000);
  garanta que os arquivos montados sejam legíveis por esse usuário.

## Comandos do projeto

```
build: ruff check app tests && mypy app
test:  pytest -q
run (dev):  docker compose -f docker/docker-compose.dev.yml up --build
run (prod): docker compose -f docker/docker-compose.yml up -d --build
```
