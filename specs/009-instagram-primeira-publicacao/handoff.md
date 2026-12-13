# Handoff — Spec 009 (primeira publicação no Instagram)

Data: 2026-12-07/08 · Estado: **primeiro Reel publicado e verificado**. Nada commitado. Nunca push.

## Feito
- Meta configurada pelo dono (conta gamer pessoal): app `GamePlay_do_Berto` em modo desenvolvimento, Página e Instagram `gameplay_do_berto` vinculados (ID `<ID_DO_INSTAGRAM>`), login do Facebook.
- Token de 60 dias em `META_INSTAGRAM_ACCESS_TOKEN`. O projeto lê o keyring do `.env` (`PYTHON_KEYRING_BACKEND=keyrings.alt.file.PlaintextKeyring`); o token foi copiado para ele.
- `.env`: `SOCIAL_OWNER_EMAIL`, `SOCIAL_INSTAGRAM_ID`, `SOCIAL_INSTAGRAM_HANDLE` (sem bucket, sem TikTok).
- Código: Instagram-only (`SocialPublication.networks`), upload direto à Meta sem bucket (`DirectSocialPublisher._upload_instagram_file`), `social_commands.py` sem exigir bucket/TikTok. Testes: `tests/unit/test_social_direct_upload.py` (4) + suíte social e de CLI (44 passaram).
- Publicação: Short `GGw7KYozOEg` (sessão `2026-12-06-1`), Reel de 35 s em https://www.instagram.com/reel/Dgq8N7vOcI9/ (readback `PUBLISHED`, 2026-12-08T02:34Z).

## Verificado
- `verify_profile` da Meta (id e handle) e readback do permalink pelo fluxo `publicar nas redes`.

## Achados
- A Meta recusa o upload direto (`ProcessingFailedError`) de vídeo acima de ~35–40 s (testes: 30/35/40 s sintéticos e 35 s real passam; 45 s, 60 s, 70 s falham, independente de tamanho/fps). Não está na documentação; é medição. O Reel usou `start_seconds=0, end_seconds=35`.
- Gotcha do keyring: gravar com `keyring.set_password` fora do projeto usa o backend padrão, não o do `.env`.
- Um item `REJECTED` impede novo pacote do mesmo Short; foi arquivado em vez de apagado (backup do estado em scratchpad).
- O YouTube recusa `publishAt` em vídeo que já foi público (`invalidPublishAt`): "voltar para privado + reagendar" não é possível. O Short `GGw7KYozOEg` ficou **público** por decisão do dono (2026-12-08); a sessão `2026-12-06-1` ainda o registra como `SCHEDULED` para 12:00.

## Pendente
- Dono: conferir o Reel no Instagram (vídeo, legenda, capa).
- Commit ("pode commitar"): `direct.py`, `social_publication.py`, `social_commands.py`, `test_social_direct_upload.py`; `scripts/windows/` e `specs/008-live-2026-12-07/` são de outros assuntos.
- Limite de duração no fluxo (corte automático ≤ 35 s para o Instagram no upload direto) e documentar no `origins.md`/runbook que o envio direto vale sem bucket.
- Medir o Reel com `daily 'medir redes'` (24 h, 7 d, 28 d).
- Renovar o token Meta antes de 2027-02-05.

## Prompt de retomada
"Leia CLAUDE.md, origins.md e specs/009-instagram-primeira-publicacao/handoff.md. O primeiro Reel foi publicado; siga o Pendente. Use a skill cerebro; nenhuma escrita remota sem a ordem exata do dono."
