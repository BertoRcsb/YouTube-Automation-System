# WS08 — Remote Verify + Public + Rollback

## Missão
Produzir RemotePublicationResult a partir de RemotePublicationDraft: GET remote → verify metadata → verify thumbnail → verify processing succeeded → set FINAL_PRIVACY → GET → verify privacy.

## Regras
- Metadata verify: title, description, tags (order-insensitive), categoryId, privacy — não validar só título.
- Thumbnail verify: não usar apenas `if thumbnails` (YouTube já tem thumbnails automáticas) — usar pre-state/upload-result/post-state/retry-readback.
- Esperar processing succeeded antes de tornar público; se FAILED, não publicar.
- Rollback em falha crítica pós-publicação: set private → readback → confirm private. Status: ROLLBACK_SUCCESS / ROLLBACK_FAILED / NOT_REQUIRED. Nunca deletar vídeo automaticamente.
- Nesta máquina: usar FakeYouTubeGateway.

## Ownership
Novo verifier/service dedicado. Não editar `youtube_client.py` simultaneamente ao WS07 — solicitar métodos ausentes via CONTRACT_CHANGE_REQUEST.
