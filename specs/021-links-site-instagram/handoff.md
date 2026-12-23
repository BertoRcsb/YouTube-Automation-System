# Handoff · spec 021 (site e Instagram nas descrições)

## Feito
- `src/application/services/channel_links.py`: bloco único (site + Instagram), idempotente, 5.000 bytes.
- Ligado em live (`daily_editorial`), Shorts (`shorts_metadata_generator`), cortes/gameplay/VOD (`series_templates`), otimização (`packaging_optimizer`, `daily_optimize`).
- Nova opção `daily 'preparar otimização do vídeo <id>' --so-links`: muda só a descrição; depois `aplicar otimização do vídeo <id>` (ordem, snapshot, readback).
- Regra registrada em `origins.md`. Testes em `tests/unit/test_channel_links.py`.
- Vídeos existentes: `scripts/backfill_links_block.py` (só chama as ordens oficiais), progresso em `storage/working/links_backfill/progress.json`.

## Pendente
- Retomar o lote até todos os 662 ficarem `VERIFIED`. A cota da API (50 unidades por escrita, 10 mil por dia) limita a ~190 vídeos por dia.
- Nada commitado.

## Retomada
`.venv/bin/python scripts/backfill_links_block.py` (pula os já feitos, para sozinho ao esgotar a cota).
