# AGENTS

Guia de agentes para o repositório **tesseract-python**.

## Commands

```
build: ruff check app tests && mypy app
test:  pytest -q
run (dev):  docker compose -f docker/docker-compose.dev.yml up --build
run (prod): docker compose -f docker/docker-compose.yml up -d --build
```
