# Handoff — Spec 016 (distribuição pública, N3)

Data: 2026-12-10 · Estado: **implementado e verificado localmente; nada commitado; nada enviado ao GitHub.**

## Feito
- **L1 Privacidade.** Os 49 commits ainda não enviados (`origin/master..feat/thumbnail-studio`) foram reescritos com
  `git filter-branch` + script de redação (backup: ramo `backup/pre-redacao`). Saíram: e-mail pessoal fixo
  (`social_commands.py`, runbook das redes), ID do Instagram, projeto GCP pessoal, validade do token Meta, caminho do
  keyring, 4 e-mails comerciais de terceiros (spec 006), caminhos da pasta pessoal em docs. A trava das redes passou a exigir um
  `SOCIAL_OWNER_EMAIL` válido em vez do e-mail fixo. O `.env` local do dono foi restaurado depois da redação.
- **L2 Perfil do canal.** `src/application/services/channel_profile.py`; `config/channel.example.yaml` (novo usuário, PC,
  3 formatos, `prompt_epico`); `config/channels/berto-rcsb-plays.yaml` (referência, usado pelos testes via
  `CHANNEL_PROFILE` no `tests/conftest.py`); `config/channel.yaml` local do dono (gitignored, cópia da referência).
  Marca e "PS5" saíram de ~20 pontos do código. `DEFAULT_CHANNEL` e o default do vidIQ não caem mais no canal do dono.
  `series_templates.yaml`: perfil Arma Reforger genérico com marcadores; o bloco do dono foi para `series:` do perfil
  dele, **idêntico** (teste). Pós-live: padrão do sistema `[shorts, cuts, gameplay]`, perfil sobrescreve.
- **L3 Windows.** `src/infrastructure/file_locks.py` (msvcrt/fcntl) em session store, OrderLedger, PublicationGateway,
  vidIQ OAuth; `os.getuid` protegido. CI: lint/mypy/integração como aviso, unit com FFmpeg e keyring nulo, job
  `windows-latest` com smoke tests + suíte completa (aviso).
- **L4 Instalação.** `scripts/instalar_windows.ps1`, `scripts/instalar_linux_mac.sh`, comando
  `configurar [perfil|google|login|instagram]` (`src/interfaces/cli/setup_commands.py`), `.env.example` reescrito,
  `docker-compose` com default de `YT_CONFIG_DIR`, `Makefile health-local` corrigido.
- **L5 Capa.** Modos `prompt_epico | imagem_propria | fixa | ia_automatica`; bloco "COLE ESTE PROMPT" no stderr (as 3
  variantes antigas não vão mais para a tela); bioma `oriente_medio`; `ambiente_por_bioma`, `inimigo_por_bioma`,
  `marca_por_plataforma` no universo; `daily_cover_fit.py` ajusta imagem do ChatGPT (WebP, 1536×1024, >2 MB).
- **L6 Live no PC.** `DAILY_RECORDINGS_ROOT` aceita a pasta comum do OBS (arquivos gravados depois da preparação).
- **L7 Docs.** `AGENTS.md` e `CLAUDE.md` genéricos (`@AGENTS.md`); regras pessoais do dono em `CLAUDE.local.md`
  (gitignored); skill `.claude/skills/canal-diario`; `docs/COMECE_AQUI.md`; README (Comece aqui, Docker como avançado);
  `origins.md` (perfil do canal, `configurar`, modos de capa, bioma, pasta do OBS); `LICENSE` MIT; arquivos velhos da
  raiz em `docs/archive/`; `scripts/LEIA-ME.md`; aviso de "canal de referência" em `docs/AGENTS_NOTES.md`.

## Pesquisa (fontes oficiais, 2026-12-10)
- Upload de projeto não auditado **não** fica mais preso em privado (revision history da YouTube Data API, 2026-11-02).
- OAuth "Testing" + Externo: refresh token expira em 7 dias → guia manda **Publicar app** (produção, sem verificação).
- `liveBroadcasts.list`: `broadcastType=all` = `event`; `persistent` volta vazio (Stream now aposentado) → sem mudança.
- Cota: 10.000 unidades/dia + balde próprio de 100 `videos.insert`/dia.

## Desvios do plano
- Scripts avulsos **não** foram movidos para subpasta: o teste `test_remote_surface_architecture` varre
  `scripts/*.py` para garantir que scripts com escrita no YouTube recusam rodar; mover enfraqueceria a trava.
- `broadcastType` não foi alterado (pesquisa acima).
- `doctor`/`health` continuam do modo servidor; o check do modo diário é `configurar`.

## Verificado
- `pytest tests/unit`: 2789 passed, 5 skipped (Linux, Python 3.14, keyring nulo).
- Novos: `tests/unit/test_channel_profile.py`, `tests/unit/test_windows_portability.py` (13).
- `configurar` na máquina do dono: tudo ✓ (só leitura).
- Clone limpo em rascunho (só arquivos versionáveis, sem login, perfil PC "Esquadrão Alfa"): `configurar` lista o que falta; `daily` sem perfil dá erro claro; `preparar a live` com cenário de neve imprime um prompt (PC, inverno, marca do canal novo) e pacote sem PS5/J4CKASS/Berto; `anexar thumbnail` com WebP 1536×1024 vira JPEG 1280×720 válido; modo `fixa` anexa sozinho com atestação por hash.
- Revisão independente (revisor): sem achado crítico; corrigidos capa fixa (atestação por hash em vez de auto-confirmação), `set_env_value` (linha ativa, gravação atômica) e permissão 600 do client_secret.

## Pendente
- Commit (só com "pode commitar") e push (só com confirmação no momento).
- CI no GitHub (inclui o job Windows) só roda depois do push.
- Teste real com uma pessoa nova no Windows (OAuth, OBS, `live ativa`, `live finalizada`).
- Opcional: apagar o ramo remoto `codex/windows-onboarding-2026-09-19` (Docker no Windows, superado) e o ramo local
  `backup/pre-redacao` depois do push.

## Retomada
"Retome a spec 016 pelo handoff: falta commitar, enviar ao GitHub e acompanhar o CI (job Windows)."
