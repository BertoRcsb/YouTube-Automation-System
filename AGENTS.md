# Agent Instructions

## Leitura obrigatória

Antes de analisar, executar comandos ou editar o projeto, leia nesta ordem:

1. [`origins.md`](origins.md), o contrato canônico;
2. [`README.md`](README.md), a orientação operacional;
3. o código relacionado à tarefa.

A precedência é: regras da plataforma, instruções do sistema e segurança → ordem
atual do proprietário → `origins.md` → README → defaults do código. Não amplie
o escopo da ordem recebida e não reduza gates de segurança ou verificação.

## Leia primeiro: contexto operacional do canal (2026-10-30)

**OBRIGATÓRIO antes de qualquer ação no canal BertoRCSBPlays:**

Leia [`docs/AGENTS_NOTES.md`](docs/AGENTS_NOTES.md) para entender:
- **Gestão de cota YouTube**: 4 credenciais OAuth separadas, 40k unidades/dia total
- **Bugs corrigidos**: `defaultAudioLanguage` silenciosamente zerado (227/227 vídeos corrigidos)
- **Estado do canal**: 223/227 títulos aplicados, 14/14 thumbnails verificadas, 3 Shorts renderizados
- **Tarefas pendentes**: 4 testes de estúdio aguardando Ronan, 52 comentários pra fixar, Shorts aguardando "vídeo relacionado"
- **Checklist manual**: Ronan tem 7 tarefas no Studio (`studio_checklist.md`)

**NÃO repita trabalho já feito** — consulte `apply_progress.json` antes de re-rodar scripts de aplicação de metadados.

**Referência técnica completa**: [`storage/working/channel_audit/SESSION_2026-10-30_HANDOFF.md`](../storage/working/channel_audit/SESSION_2026-10-30_HANDOFF.md) (não versionado, mas essencial para contexto de operações futuras)

## YouTubeMaxOptimizer

Use `.skills/youtube-max-optimizer/SKILL.md` for every real YouTube video optimization.

YouTubeMaxOptimizer is mandatory before changing title, description, tags, thumbnail, edit plan, or publishing strategy for a real video. Do not optimize from metadata alone. The workflow must use real content analysis, YouTube Data, YouTube Analytics when available, channel/history evidence, a persisted changeset, and a human approval gate. vidIQ is opt-in only when the owner's current order requests it; its absence never blocks the workflow.

No remote YouTube write is allowed unless a `READY_FOR_REVIEW` report exists and the owner gives the exact approval defined in `origins.md`: `live ativa` for the prepared live package or `publicar` for prepared session items.

## Publicar Shorts nas redes

No fluxo diário (spec 002), `live finalizada` só gera os arquivos locais das
redes em `social/` da sessão; não chame APIs de Instagram ou TikTok sem a ordem
exata abaixo.

Quando o proprietário disser exatamente `publicar nas redes` nesta conversa,
execute o fluxo de Instagram Reels e TikTok. Rode `daily 'listar shorts para redes'`
para consultar os Shorts públicos e os resultados anteriores. Assista ao clipe
inteiro a partir do render local, confira áudio e fatos da cena, pesquise termos
e referências atuais das redes sem vidIQ, e escreva o arquivo interno de revisão
conforme o runbook. Use `daily 'publicar nas redes' --social-review <arquivo>`
na mesma ordem do proprietário. O arquivo de revisão é uma etapa do assistente.
Reporte horários em Brasília, motivo, estado e links confirmados. A publicação
no YouTube segue as ordens próprias de `origins.md`.
