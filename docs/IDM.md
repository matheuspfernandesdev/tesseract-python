# tesseract-python

## Visão Geral

API em Python utilizando inicialmente a biblioteca **Tesseract**, com foco em leitura e análise de imagens.

A ideia é utilizar o Tesseract como ponto de partida, mas evoluir o projeto para funcionalidades mais avançadas de processamento e análise de imagens.

## Objetivo

Que o projeto seja uma API extensível para experimentação e evolução de recursos relacionados à análise de imagens e vídeos.

## Evolução Futura

- Análise de vídeo.
- Processamento mais avançado de imagens.
- Outros recursos de visão computacional.
- Funcionalidades além da simples extração de texto de imagens.

## Status

MVP 1 implementado: API de OCR (texto plano e detalhado), pré-processamento
opcional, segurança (API key, CORS, rate limit), Dockerfile multi-stage,
Compose de produção e desenvolvimento (hot reload + debugpy), testes
automatizados e documentação de execução/deploy. Todos os RFs do
[PRD](prd.md) (RF-01 a RF-11) estão concluídos. Evoluções futuras (vídeo,
PDF, fila assíncrona, cache, métricas) permanecem em aberto.
