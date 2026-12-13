#!/usr/bin/env bash
# Instalador do YouTube Automation System para Linux, WSL e macOS (spec 016).
#
# Como rodar, dentro da pasta do projeto:
#   bash scripts/instalar_linux_mac.sh
#
# Instala uv (gerenciador de Python), FFmpeg, Node.js e yt-dlp; instala o Python 3.14;
# cria a pasta .venv com o projeto; cria o .env; e mostra o que falta configurar.
# Pode rodar de novo sem medo.
set -euo pipefail
cd "$(dirname "$0")/.."

step() { printf '\n==> %s\n' "$1"; }
have() { command -v "$1" >/dev/null 2>&1; }

step "1/5 Programas do sistema"
if [[ "$(uname -s)" == "Darwin" ]]; then
  have brew || { echo "Instale o Homebrew (https://brew.sh) e rode de novo."; exit 1; }
  have ffmpeg || brew install ffmpeg
  have node || brew install node
else
  if ! have ffmpeg || ! have node; then
    sudo apt-get update
    have ffmpeg || sudo apt-get install -y ffmpeg
    have node || sudo apt-get install -y nodejs
  fi
fi
if ! have uv; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi
have yt-dlp || uv tool install yt-dlp
export PATH="$HOME/.local/bin:$PATH"

step "2/5 Python 3.14"
uv python install 3.14

step "3/5 Ambiente do projeto (.venv)"
[[ -x .venv/bin/python ]] || uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python -e ".[studio-ai]"

step "4/5 Arquivo .env"
if [[ ! -f .env ]]; then
  cp .env.example .env
  echo "  .env criado a partir do .env.example"
else
  echo "  ok: .env já existe (nada foi alterado)"
fi

step "5/5 Conferência"
.venv/bin/python -m src.interfaces.cli.main configurar

printf '\nInstalação concluída. Abra o Claude Code ou o Codex nesta pasta e diga: configurar\n'
