# Claude Instructions

Before any analysis, command, or edit, read in this order:

1. [`origins.md`](origins.md) — canonical behavior and invariants;
2. [`README.md`](README.md) — operational entry point;
3. the code related to the task.

Authority is ordered as follows: platform rules, system instructions, and safety;
the owner's current explicit order; `origins.md`; README; then code defaults.
Implement only the requested scope. Never weaken authorization, evidence,
idempotency, rollback, or readback gates.

For real channel work, also read `docs/AGENTS_NOTES.md`, inspect
`storage/working/channel_audit/apply_progress.json`, and follow
`.skills/youtube-max-optimizer/SKILL.md`. Do not repeat already applied work.

`prepara a live` is local preparation and never authorizes a remote write.
Only `live ativa` authorizes the exact prepared live package, and only
`publicar` authorizes prepared session items. vidIQ is used only when the
owner's current order explicitly requests it and is never a workflow blocker.

## Cérebro (SDD)

Vale para as sessões do Claude neste projeto. A espinha dorsal é a skill pessoal **`cerebro`** (`~/.claude/skills/cerebro`, a mesma para todos os projetos); o método e o conhecimento detalhado estão nela. Contexto deste projeto: **Pessoal**, projeto **existente** (plano de execução e melhorias).

### Precedência
- As travas deste projeto (`live ativa`, `publicar`, vidIQ, descritas acima) continuam valendo e são mais específicas que a Regra 1.
- **Tarefas agendadas** (`/loop`, cron de sessão) seguem o prompt da própria tarefa: não passam pelo SDD e não esperam OK, mas respeitam as travas do projeto.

### Regra 1 — inquebrável (sessões interativas)
Não editar arquivos, rodar comandos que mudem estado, aplicar infra, publicar, enviar mensagens ou gastar dinheiro **sem OK explícito do usuário**. Explicar a intenção e esperar o OK. Leitura e busca são livres. Exceção só com "pode pular a regra 1". O OK a um plano aprovado cobre o disparo dos lotes locais daquele plano (executores); escrita remota continua presa às travas (`live ativa`, `publicar`).

### Regra 2 — tudo passa pelo cérebro
Todo pedido interativo começa pela skill `cerebro`: nada é executado sem spec validada (o quê / por quê / pronto-quando), em nível N1, N2 ou N3. Subagentes da skill, em `~/.claude/agents/`: `explorador` (Haiku, só leitura), `revisor` (Sonnet, revisão independente), `executor` e `verificador` (Haiku, lotes do `tasks.md`) e `commitador` (Haiku).

### Handoff e git
- Toda tarefa e subtarefa fecha com handoff em `specs/NNN-slug/handoff.md`; uma janela nova retoma por ele.
- Commits em Conventional Commits, só quando o dono disser "pode commitar", pelo `commitador`. Sempre local: nunca push; se precisar, oriento com o comando exato.
