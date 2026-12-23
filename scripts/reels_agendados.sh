#!/bin/bash
# Envia só os Reels que o dono já agendou (spec 025). Não agenda Reel novo:
# a revisão vai vazia. Sem item vencido, não chama a CLI nem a rede.
# Envio interrompido ou recusado tem até 3 tentativas em 6 horas.
cd "$(dirname "$0")/.." || exit 1
.venv/bin/python - <<'PY' || exit 0
import json, sys
from datetime import datetime, UTC
from src.application.services.social_publication import recoverable
try:
    items = json.load(open("storage/social_shorts/state.json"))["items"].values()
except (OSError, ValueError, KeyError):
    sys.exit(1)
now = datetime.now(UTC)
due = any(
    i["status"] == "SUBMITTED"
    or (i["status"] == "SCHEDULED" and datetime.fromisoformat(i["due_at"]) <= now)
    or recoverable(i, now)
    for i in items
)
sys.exit(0 if due else 1)
PY
empty=storage/social_shorts/agendador-sem-novos.json
echo '{"items": []}' > "$empty"
echo "=== $(date -Is)"
exec .venv/bin/python -m src.interfaces.cli.main daily 'publicar nas redes' --social-review "$empty" 2>&1 | tail -n 40
