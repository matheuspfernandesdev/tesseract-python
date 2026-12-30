#!/usr/bin/env sh
# Entrypoint da aplicação.
#
# Em produção, apenas repassa o CMD (uvicorn sem --reload).
# Em desenvolvimento, DEBUGPY_ENABLE=true sobe o processo sob o debugpy em
# 0.0.0.0:5678; DEBUGPY_WAIT=true faz o processo aguardar o attach do cliente
# antes de iniciar o servidor (RF-09).
set -e

if [ "${DEBUGPY_ENABLE}" = "true" ]; then
    WAIT_FLAG=""
    if [ "${DEBUGPY_WAIT}" = "true" ]; then
        WAIT_FLAG="--wait-for-client"
    fi
    echo "debugpy habilitado em 0.0.0.0:5678 (wait=${DEBUGPY_WAIT:-false})"
    exec python -m debugpy --listen 0.0.0.0:5678 ${WAIT_FLAG} \
        -m uvicorn app.main:app \
        --host 0.0.0.0 --port 8000 \
        ${UVICORN_RELOAD:+--reload}
fi

# Produção / default: executa o CMD recebido.
exec "$@"
