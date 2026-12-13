# Pesquisa — spec 017

## Hermes Agent (Nous Research), de documentação pública (lida em 2026-12-11)
Fonte: github.com/NousResearch/hermes-agent e hermesagent.com/docs (skills, memory, cron, delegation, curator).
Partes da leitura vieram de resumo extraído por modelo; nada foi instalado.

- Agente open source (MIT), terminal e gateway de mensagens, agnóstico de modelo.
- Aprendizado: `skill_manage` (`create`, `patch`, ...) grava "lições, não logs"; revisão em segundo
  plano a cada ~10 turnos; memória curta (`MEMORY.md` 2.200 caracteres, `USER.md` 1.375);
  busca de sessões por FTS5.
- Skills: `~/.hermes/skills/`, `SKILL.md` com `name`, `description`, `version`, `metadata.hermes`;
  padrão agentskills.io; divulgação progressiva (`skills_list`, `skill_view`).
- Cron: `hermes cron create "<agenda>" "<prompt>" [--skill] [--workdir] [--script]`; cada execução
  é sessão nova, por isso o prompt é autossuficiente; entrega por `deliver:`; `[SILENT]` suprime.
- Delegação: `delegate_task`, até 10 filhos em paralelo, profundidade 1, modelo barato opcional.
- Curador: aposenta skills não usadas (14 dias obsoleta, 30 arquivada), nunca apaga sozinho.
- Não há receita pronta de "medir → melhorar → registrar"; ela é construída aqui.

## Codex CLI nesta máquina (verificado)
- codex-cli 0.170.0; `codex exec` aceita `-m`, `-s`, `-C`, `-o`, `--json`, `-i`, `--ephemeral`,
  `--skip-git-repo-check`.
- `codex features list`: `image_generation` estável e ligado. A skill `imagegen` usa a ferramenta
  embutida `image_gen`, sem `OPENAI_API_KEY`; a imagem cai em
  `~/.codex/generated_images/<sessão>/exec-*.png` e o agente a copia para o diretório de trabalho.
- 12 capas 9:16 (941×1672) foram geradas hoje por esse caminho em
  `storage/social_shorts/capas/base/`; uma foi recusada pelo filtro de violência (resposta em texto).
  Cada uma levou 1 a 2 minutos.

## Estado do projeto (verificado)
- Capas: três estilos (spec 014 nas lives, molde spec 002 no `otimizar`, arte manual de 30/10).
  Nada audita estilo. `live_thumbnails.json` tem 6 entradas, todas sem provider e sem hash.
- Ledgers: nenhuma observação de Analytics gravada; `evaluate_promotion` sem chamador;
  `KnowledgeBase`/`TitleScorer` inerte.
- `storage/working/channel_audit/` não existe mais; docs ainda o citam.
- "codex" em `daily_agents.py` é a API da OpenAI (texto), não o CLI.
- vidIQ: `CreditBudgetGuard` só tem teto por análise; créditos renovam em 2026-12-13.
