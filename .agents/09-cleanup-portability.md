# WS09 — Cleanup + Portability

## Fase inicial: READ-ONLY INVENTORY
Não apagar nada enquanto Gates 1–8 não estiverem integrados. Inventariar: master_orchestrator, master_agents, workflow_state_machine, mock production providers, dead directories, duplicate providers, unused orchestration, runtime artifacts, gitignore gaps.

## Depois dos Gates 1–8 PASS
Remover/desconectar somente o que foi comprovadamente substituído. Produção deve ter ZERO mock. Mocks só em `tests/` ou movidos para lá quando seguro. Remover routing de produção para fake master agents, SEO hardcoded, scores de thumbnail hardcoded, sucesso de publicação fake.

## Portabilidade
Revisar `.env.example`, `Dockerfile`, `docker-compose`, `Makefile`, `README`, `.gitignore`, `.dockerignore`. Objetivo: clonar do GitHub em outro PC → configurar secrets/OAuth → subir → executar. Não incluir segredo, vídeo, ou storage de runtime.
