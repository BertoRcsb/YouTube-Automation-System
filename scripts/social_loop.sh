#!/bin/bash
# Spec 010: dispara `publicar nas redes` a cada 5 min (alternativa local ao serviço social-scheduler do Docker).
cd "$(dirname "$0")/.." || exit 1
while true; do
  echo "=== $(date -Is)"
  .venv/bin/python -m src.interfaces.cli.main daily 'publicar nas redes' 2>&1 | tail -n 40
  sleep 300
done
