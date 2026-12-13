# Modelo de dados — spec 017

## `storage/channel_inventory/covers.json` (novo)
```json
{"version": 1, "audited_at": "ISO", "videos": {"<video_id>": {
  "format": "live|video|short", "published_at": "ISO", "views_28d": 123,
  "cover_dhash": "hex256", "cover_url": "https://...", "style": "spec014|manual_out30|molde_spec002|quadro_automatico|desconhecido",
  "style_source": "judge|hash|attestation", "style_confidence": 0.0,
  "applied": {"sha256": "...", "order_id": "...", "at": "ISO", "style_version": "spec014"} }}}
```

## `storage/learning/live_thumbnails.json` (campos novos por entrada)
`provider`, `image_sha256`, `style_version`.

## `storage/learning/seo_packaging.json` (experimentos)
Chave `<video_id>:experiment:<n>`; observação com `dimensions`: `kind` (`title|description|tags|cover|channel`),
`before_sha256`, `after_sha256`, `applied_at`, `pattern_id`, `baseline_value`, `window` (2|7|28).

## `config/knowledge/learned_patterns.yaml` (novo)
`patterns: [{id, scope (formato, jogo), kind, rule, evidence: {n, lift, window}, status: baseline|candidate|rejected, promoted_at}]`.

## `storage/authority/standing/<id>.json` (novo)
`scope`, `limits` (ver `plan.md`), `valid_until`, `shadow_until`, `paused`, `sha256`, `created_by: owner`.

## `storage/improvement/reports/AAAA-MM-DD.md` (novo)
Relatório diário: medido, mudado, aprendido, créditos vidIQ, tarefas do Studio.

## `storage/vidiq/credits.json` (novo)
`{"month": "AAAA-MM", "spent": 0, "daily": {"AAAA-MM-DD": 0}, "tools": {"<tool>": {"cost": n, "source": "server|observed"}}}`.
