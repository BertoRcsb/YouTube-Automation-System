# Pesquisa 002

## R1 — Por que a pesquisa de 01/12 às 19:50 falhou

- **Fato:** o passo `preparar a live` levou 0,4 s e gravou `research.generated_at=None`, com 0 referências. Às 22:07, `collect_daily_research` rodou com o mesmo contexto e devolveu `complete=True`, com 10 referências BR, 10 internacionais e 25 vídeos próprios.
- **Desconhecido:** a exceção. `daily_workflow.py:347` registra só `type(exc).__name__`, e esse dado não chegou ao pacote.
- **Suposição:** falha transitória de rede, OAuth ou cota. É bem provável, mas não pode ser provada.
- **Decisão:** RF-01 (mensagem, traceback curto, nova tentativa e aviso).

## R2 — Thumbnail customizada em Shorts pela API

- **Fato:** a referência oficial de `thumbnails.set` cita Shorts e o campo `shortsAspectRatio`, com recorte em 9:16. Fonte: [Thumbnails — YouTube Data API](https://developers.google.com/youtube/data/reference/rest/v3/thumbnails).
- **Fato:** relatos de projetos abertos indicam aplicação bem-sucedida em Shorts no fim de 2026. Fontes: [keepitreel PR #10](https://github.com/FarizPrawira/keepitreel/pull/10) e [genfeed PR #8653](https://github.com/genfeedai/genfeed.ai/pull/8653).
- **Suposição:** é preciso ter canal verificado por telefone. A ajuda do YouTube ainda menciona "só no Studio no computador".
- **Decisão:** tentar a API com readback e, se houver recusa, registrar uma tarefa manual (RF-09).

## R3 — Parâmetros de qualidade de upload

- **Fato:** o YouTube recomenda, para 1080p SDR, cerca de 8 Mbps em 24–30 fps e 12 Mbps em 48–60 fps, VBR, 4:2:0, enviando no FPS de gravação. Não há teto de bitrate. Fonte: [YouTube Help 1722171](https://support.google.com/youtube/answer/1722171).
- **Fato:** o Shorts não tem tabela própria. O padrão de mercado é 1080×1920. Fonte: [ShortSync](https://shortsync.app/resources/youtube-shorts-upload-requirements-2026), uma fonte secundária.
- **Decisão:** `-crf 16 -preset slow -maxrate 16M -bufsize 32M` e FPS da fonte (RF-11). Um CRF baixo garante folga acima de 8 a 12 Mbps em cenas de ação.

## R4 — Instagram e TikTok

- **Fato:** o publisher direto (`src/infrastructure/social/direct.py`) existe e exige:
  - IDs e handles nas variáveis `SOCIAL_*`;
  - um bucket GCS;
  - `TIKTOK_PUBLIC_PUBLISHING_AUDITED=true` para posts públicos no TikTok.

  Nenhuma dessas variáveis está configurada.
- **Decisão do dono:** só preparar os arquivos (RF-10).

## R5 — Reaproveitamento do kernel

- **Fato:** `node_detect_markers` (`live_nodes.py:146`) usa quadros, transientes, Whisper e visão. Ele **não sobrescreve** um `markers.json` já existente.
- **Decisão:** os trechos do dono viram `markers.json` (D-01).
