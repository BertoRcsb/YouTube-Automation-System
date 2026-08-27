# WS10 — Integration + QA

Único agente que faz wiring cross-workstream.

## Controla
`src/interfaces/cli/pipeline_commands.py`, `src/interfaces/cli/main.py`, `Makefile`, composition roots, contratos compartilhados (`src/application/workflow/contracts.py`), provider wiring.

## Regra
Não reimplementar features — apenas conectar outputs reais dos workstreams.

## Comando final
```
make publish-local VIDEO_PATH=... FINAL_PRIVACY=public OPTIMIZATION_LEVEL=MAX
```

## Ordem de integração
WS01 → WS02; WS03+WS04 → WS05+WS06 → WS07 → WS08 → WS09.
