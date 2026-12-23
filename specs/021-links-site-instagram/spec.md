# Spec 021: site e Instagram em toda descrição (N2)

## Spec
- **O quê:** o site (`https://j4ckass.pages.dev/`) e o Instagram (`https://www.instagram.com/gameplay_do_berto`) aparecem, bem visíveis, na descrição de todo vídeo, Short, corte, gameplay e live.
- **Por quê:** ordem do dono em 2026-12-19. Leva o público do YouTube para o site e para o Instagram.
- **Onde:** bloco de 2 linhas logo depois do 1º parágrafo, acima do "mostrar mais".
- **Escopo remoto (ordem do dono):** todos os vídeos já existentes, inclusive privados. Só a descrição muda; título, tags, capa e visibilidade ficam como estão.
- **Pronto quando:**
  1. `ensure_links_block` é idempotente e respeita 5.000 bytes (testes em `tests/unit/test_channel_links.py`).
  2. Live, Short, corte/gameplay, otimização e texto próprio saem com o bloco.
  3. Cada vídeo existente tem o bloco, conferido por leitura de volta da API.

## Plano
- Módulo único `src/application/services/channel_links.py`, ligado em `daily_editorial`, `shorts_metadata_generator`, `series_templates`, `packaging_optimizer` e `daily_optimize`.
- Vídeos existentes: caminho oficial `preparar otimização do vídeo --texto-proprio` + `aplicar otimização do vídeo` (OrderLedger, snapshot, readback, rollback). Sem script de escrita direta.
- Cota: `videos.update` custa 50 unidades; ~660 vídeos passam de 33 mil unidades, e a cota padrão é 10 mil por dia. Roda em lotes, para ao esgotar a cota e retoma no dia seguinte.

## Tarefas
- [x] T1 módulo + testes
- [x] T2 ligar nos geradores
- [ ] T3 piloto em 1 vídeo e conferência pública
- [ ] T4 lote nos demais, com progresso em `storage/working/links_backfill/progress.json`
- [ ] T5 handoff
