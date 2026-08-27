# WS07 — YouTube Publisher

## Missão
Produzir RemotePublicationDraft a partir de RenderedVideoAsset + PackagingDecision + ThumbnailResult.

## Regras
- Nesta máquina: NÃO executar upload real — usar fake gateway nos testes.
- Fluxo real futuro: upload final.mp4 (privacy=private) → apply metadata → apply thumbnail. Ainda não tornar público (propriedade do WS08).

## Output: RemotePublicationDraft
video_id, privacy, processing_status, metadata_apply_status, thumbnail_apply_status.

## Ownership
- `src/application/use_cases/publishing/`
- Capacidades de upload/apply no YouTube adapter.

`src/infrastructure/youtube/youtube_client.py` é compartilhado e sensível: mudança incompatível exige CONTRACT_CHANGE_REQUEST. Não editar simultaneamente ao WS08.
