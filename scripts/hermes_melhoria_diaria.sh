#!/usr/bin/env bash
# Rotina diária da spec 017, chamada pelo cron do Hermes (sem modelo: --no-agent).
# Mede o canal, audita as capas, prepara as caixas do Gemini e grava o relatório.
# --sombra: nunca escreve no canal. Tirar --sombra só depois de `autorizar melhoria contínua`.
set -euo pipefail
export PATH="$HOME/.local/bin:/home/linuxbrew/.linuxbrew/bin:$PATH"
cd "$(dirname "$0")/.."
exec .venv/bin/python -m src.interfaces.cli.main daily 'melhorar o canal' --sombra
