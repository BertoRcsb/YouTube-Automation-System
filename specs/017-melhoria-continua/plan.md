# Plano — spec 017

A cópia aprovada e completa está em `~/.claude/plans/estude-a-skill-hermes-tranquil-knuth.md`.
Resumo das decisões:

1. **Agentes não escrevem no canal.** Só chamam a CLI; a CLI escreve pelo `PublicationGateway`
   com `OrderLedger` (SHA-256), snapshot, readback e rollback por item.
2. **Autonomia = ordem permanente** do dono (escopo, limites, validade 30 dias), pausável com uma
   frase. Modo sombra nos 3 primeiros dias.
3. **Limites padrão:** 3 vídeos com metadados por dia; 5 capas por dia; 1 troca de título por
   vídeo; 28 dias de descanso por vídeo; vídeo com menos de 7 dias ou em teste do Studio não é
   tocado; vidIQ 2.000 créditos por mês e 70 por dia.
4. **Capas:** `CodexCliImageProvider` (`codex exec` + `image_gen`) primeiro na cadeia
   `codex,gemini,openai`; estilo único `spec014`; auditoria, preparo e aplicação em lote por
   ordens novas (`auditar as capas`, `preparar capas`, `aplicar capas`).
5. **Aprendizado:** cada mudança aplicada vira experimento em `seo_packaging.json`; a regra
   10% / 5% promove ou desfaz; padrões vencedores vão para `config/knowledge/learned_patterns.yaml`.
6. **Instagram** entra na medição (`medir redes`) e nos padrões dos próximos Reels.
7. **Operador:** Hermes Agent com skill do projeto e tarefa agendada diária; reserva por timer do
   sistema.

Gates da constituição: I (esta spec), II (ordem permanente registrada), III (evidência por tarefa),
VI (invariantes de `origins.md` preservadas), VII (segredos no cofre), VIII (custo: capas por
Codex custam 0; vidIQ com teto), IX (menor solução: reaproveita `thumbnail_only`, `age_metrics`,
`evaluate_promotion`, `daily_channel`).
