# Agent Instructions

## Leia primeiro: sessão de auditoria do canal (2026-10-30)

Antes de qualquer ação no canal BertoRCSBPlays, leia
`storage/working/channel_audit/SESSION_2026-10-30_HANDOFF.md`. Ele documenta: 4 credenciais
OAuth do YouTube criadas para multiplicar a cota diária (`YOUTUBE_CREDENTIAL_SET=2/3/4`, cada
uma com 10.000 unidades/dia próprias — teste qual tem cota antes de operações em massa), um bug
real já corrigido (`defaultAudioLanguage` sendo apagado por `videos.update` incompleto — 227/227
vídeos corrigidos), e o estado final da auditoria completa do canal: metadados (223/227 títulos
aplicados, 4 pendentes de o Ronan encerrar um "Teste e Comparação" no Studio), playlists,
comentários, **14/14 thumbnails novas aplicadas e verificadas**, e 3 Shorts renderizados
aguardando publicação. Lista de próximos passos pendentes no final do documento. Não repita
trabalho já feito nem reaplique metadados sem checar `apply_progress.json` primeiro.

## YouTubeMaxOptimizer

Use `.skills/youtube-max-optimizer/SKILL.md` for every real YouTube video optimization.

YouTubeMaxOptimizer is mandatory before changing title, description, tags, thumbnail, edit plan, or publishing strategy for a real video. Do not optimize from metadata alone. The workflow must use real content analysis, vidIQ research, YouTube Data, YouTube Analytics when available, channel/history evidence, a persisted changeset, and a human approval gate.

No remote YouTube write is allowed unless the user gives explicit approval after a `READY_FOR_REVIEW` report.
