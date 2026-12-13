# Spec 016 — Distribuição pública do YouTube Automation System (N3)

## Contexto

O dono quer subir o projeto atualizado para o GitHub (repo **já é público**) e entregá-lo a outras pessoas que
jogam Arma Reforger **no PC**, sem saber programar, usando Claude Code ou Codex (GPT) como agente.

Auditoria de 2026-12-10 (3 varreduras só-leitura):

- **Sincronia:** `feat/thumbnail-studio` está 49 commits à frente de `origin/master`; pendentes locais: handoffs
  das specs 011/012 (modificados) e 013/015 (novos). O ramo remoto `codex/windows-onboarding-2026-09-19`
  (Docker no Windows) nunca entrou e foi superado pelo fluxo `daily` sem Docker.
- **Dados sensíveis nos commits não enviados:** e-mail pessoal fixo em `src/interfaces/cli/social_commands.py:20`
  (trava que impede qualquer outra pessoa de usar redes) e em `docs/shorts_autoposting_future.md:14`; ID do
  Instagram + validade do token em `specs/009-.../handoff.md`; caminho do keyring em `docs/AGENTS_NOTES.md:127`;
  4 e-mails comerciais de terceiros em `specs/006-.../research-youtube-2026-12-05.json`. Varredura de segredos
  (chaves, tokens) **limpa** no histórico inteiro.
- **Instalação do zero: não funciona hoje.** `fcntl` (só Linux) em 4 módulos impede Windows nativo; README manda
  para Docker, mas o `daily` não precisa de Postgres/Redis e o `make oauth` no Docker está quebrado; nenhum guia
  do Google Cloud; `.env.example` aponta para o canal do dono e omite variáveis de keyring/escopo; `DEFAULT_CHANNEL`
  cai no canal do dono; marca "BERTO RCSB PLAYS | J4CKASS" e "PS5" escritos em ~17 e ~20 lugares do código;
  `CLAUDE.md`/`AGENTS.md` dependem da skill pessoal `cerebro` e de arquivos que não estão no repo.
- **Live no PC:** `live ativa` independe do encoder (acha a live ativa pela API), mas não passa `broadcastType`,
  então a chave de stream padrão do OBS (persistente) pode não ser encontrada. Plataforma só por `--platform`,
  sem memória entre sessões.
- **Thumbnail:** o prompt épico certo vai só para `thumbnail-prompt.md`; o que aparece na tela é outro conjunto
  (sem letras/logos) — confunde. Sem bioma Oriente Médio; ambiente/inimigo fixos "europeus". Imagem própria não é
  enviada à IA; capa fixa não tem opção. `anexar thumbnail` recusa imagem do ChatGPT (1536×1024) em vez de ajustar.
- **Pós-live:** `live finalizada` já encadeia o `publicar`; Instagram nunca bloqueia (só arquivos locais).
  CI nova (`.github/workflows/ci.yml`) vai falhar no push: ruff com 505 erros. Falta arquivo LICENSE (README diz MIT).

Decisões do dono (2026-12-10): público = Arma Reforger, outro canal; **Windows nativo**; tirar **só os dados
sensíveis** (o resto é dado de uso e fica); padrão do pós-live para outras pessoas = **Shorts + cortes + gameplay**.

## Spec (o quê / pronto-quando)

1. Repo no GitHub com todas as mudanças, sem dados sensíveis do dono nem de terceiros, inclusive no histórico novo.
2. Uma pessoa leiga no **Windows**, seguindo `docs/COMECE_AQUI.md`, clona, instala com 1 script, abre Claude Code
   ou Codex na pasta, diz **"configurar"** e sai com Google/YouTube autenticado e o canal dela detectado sozinho.
   Instagram/Meta é etapa opcional e pulável; sem ela o fluxo do YouTube roda inteiro.
3. Rotina dela: `preparar a live` → recebe **um** prompt de capa destacado para colar no ChatGPT/Gemini (mapa,
   bioma neve/deserto/Oriente Médio/floresta, letras variando por dia, tom sério e épico) → `anexar thumbnail`
   (ajusta a imagem sozinho) → liga a live no OBS → `live ativa` → joga → `live finalizada` (Shorts, cortes e
   gameplay preparados e agendados) → valida no dia seguinte. Alternativas escolhidas no "configurar": capa a
   partir do **desenho próprio** ou **capa fixa** todo dia.
4. O fluxo do dono (PS5, só Shorts, capa gerada por API, marca dele) não muda.
5. Travas preservadas: `preparar` nunca escreve; só `live ativa`/`publicar`/`live finalizada` escrevem, com
   OrderLedger, snapshot e readback.

## Plano (como)

**Perfil "meu canal" fora do código.** Novo `config/channel.example.yaml` (versionado, placeholders) e
`config/channel.yaml` (local, gitignored). Campos: `channel_id` (gravado pelo configurar), `brand_signature`,
`host_name`, `community`, `handle`, `platform` (PC|PS5|Xbox), `game`, `timezone`, `post_live.formats`,
`thumbnail.mode` (`prompt_epico`|`imagem_propria`|`fixa`) + caminhos, `social.instagram` (true/false).
Um loader único (ex.: `src/application/services/channel_profile.py`) substitui as strings fixas da marca
(`daily_epic_prompt.py:266`, `daily_visuals.py:309`, `daily_social_pack.py:17`, `daily_short_cover.py:24`,
`daily_research.py:977,1247`, `daily_editorial.py:121,142`, `daily_seo.py:74`, `daily_gameplay_gigante.py:665`,
`daily_agents.py:846`, `live_shorts_pipeline.py:975`, `short_composition.py:356`) e os "PS5" literais
(`daily_commands.py:962,1019,1037`, `daily_epic_prompt.py:311` + `_SYSTEM`, `daily_visuals.py:278`,
`shorts_metadata_generator.py:102`, `social_commands.py:27`, `receipt.py:29`, `daily_session_store.py:268`).
`DEFAULT_CHANNEL` e o default do vidIQ deixam de cair no canal do dono: sem perfil, erro claro mandando rodar
`configurar`. O dono ganha seu `config/channel.yaml` local com os valores de hoje (PS5, `[shorts]`, capa por API).
`series_templates.yaml` ganha variantes de plataforma (tags/hashtags/linhas de descrição PC × PS5);
`thumbnail_universe.yaml` ganha `marca` por plataforma (PC sem logo PlayStation).
Defaults versionados de `publication_schedule.yaml` passam a `[shorts, cuts, gameplay]`; o perfil sobrescreve.
`origins.md` e README registram a separação "padrão do sistema × perfil do canal".

**Windows nativo.** Helper de trava multiplataforma (`msvcrt` no Windows, `fcntl` no POSIX) em um módulo e uso em
`order_ledger.py:30`, `publication_gateway.py:24`, `vidiq/oauth.py:4` (+ `os.getuid`), `daily_session_store.py:48`.
Segredos no Windows usam o Gerenciador de Credenciais via `keyring` (já nativo). Conferir filtros FFmpeg com
caminho `C:\` (escape de `subtitles=`/`ass=`) e qualquer `.venv/bin`, `/tmp` fixos.

**Instalação e "configurar".**
- `scripts/instalar_windows.ps1`: winget (Git, uv, FFmpeg, yt-dlp, Node LTS) → `uv python install 3.14` →
  `.venv` → `pip install -e .[studio-ai]`. `scripts/instalar_linux_mac.sh` equivalente.
- Novo comando `python -m src.interfaces.cli.main configurar` (o agente chama quando a pessoa diz "configurar"):
  perguntas do perfil → grava `config/channel.yaml` e `.env`; confere binários; Google guiado (abre os links do
  Console para criar projeto, ativar YouTube Data API v3 e Analytics, tela de consentimento, usuário de teste,
  cliente Desktop; vigia `%USERPROFILE%\Downloads` por `client_secret*.json` e copia); OAuth único com escrita +
  Analytics; lê `channels.list(mine)` e grava o `channel_id` sozinho; Instagram só se pedido (passos da Meta),
  senão pula. Reaproveita `main.py:38-76,416-431` (busca do client_secret), `youtube_oauth.py`, `secrets_commands.py`.
- `doctor`/`health` em "modo diário" não reprovam por Postgres/Redis/worker; corrigir `Makefile:70` (`venv` → `.venv`).
- `.env.example` reescrito: placeholders, obrigatório × opcional, remove variáveis mortas
  (`YOUTUBE_*_SECRET`), inclui `YOUTUBE_OAUTH_MODE`, `YOUTUBE_OAUTH_INCLUDE_ANALYTICS`, keyring Linux,
  `YTDLP_*`, `DAILY_RECORDINGS_ROOT`, `DAILY_ART_AI`, `SOCIAL_*`, `YT_CONFIG_DIR`.
- `social_commands.py:20,137`: tira o e-mail fixo; a trava passa a comparar com o dono declarado no perfil/.env.

**Pesquisa a confirmar em fonte oficial antes de escrever o guia** (hoje são suposições):
uploads de projetos Google não auditados ficam presos em privado; refresh token expira em 7 dias com o app em
"Testing" (e o efeito de publicar em produção sem verificação); `liveBroadcasts.list` precisa de
`broadcastType=all` para a chave persistente do OBS. O guia e o código seguem o que a fonte disser
(ex.: detectar upload travado em privado e virar tarefa do Studio).

**Thumbnail por prompt.**
- `preparar a live` imprime um bloco destacado "COLE ESTE PROMPT NO CHATGPT/GEMINI" com o prompt de
  `thumbnail-prompt.md`; as variantes de `prompts-live.json` deixam de ir para a tela (ficam no arquivo).
- `daily_epic_prompt.biome()`: novo bioma `oriente_medio` (Oriente Médio, Iraque, Síria, Afeganistão, Takistan…);
  `ambiente` e `inimigo` do `thumbnail_universe.yaml` passam a variar por bioma; plataforma do perfil entra na marca.
- Modo `imagem_propria`: a pessoa põe o desenho em `assets/minha_thumbnail/`; o prompt instrui "use a imagem
  anexada como base, mantenha o personagem/traço e adapte cena, mapa e letras de hoje" e lista o arquivo a anexar
  no ChatGPT; com chave Gemini o arquivo vai como referência.
- Modo `fixa`: anexa o mesmo arquivo todo dia e pula a IA (generaliza o caminho `DAILY_ART_AI=0` da spec 013).
- `anexar thumbnail`: ajusta sozinho para 1280×720 (corte central 16:9), aceita WebP, comprime abaixo de 2 MB.

**Live no PC e pós-live.**
- `list_live_broadcasts` com `broadcastType` conforme a pesquisa; plataforma vem do perfil (sem `--platform` diário).
- Gravação do OBS: `DAILY_RECORDINGS_ROOT` aceita pasta plana e escolhe o arquivo cujo horário cobre a live;
  VOD do próprio canal continua como reserva.
- Guia da "validação do dia seguinte": `status`, itens agendados no Studio, `tarefas_studio`.
- Aviso de cota: 3 formatos por live ≈ 3 uploads (1.600 unidades cada) dentro das 10.000/dia.

**Agentes e documentação.**
- `AGENTS.md` (Codex) e `CLAUDE.md` (Claude Code, `@AGENTS.md`) genéricos: travas, frases → comandos,
  "configurar". Regras pessoais do dono (cérebro, Regra 1/2, handoff, commit) vão para `CLAUDE.local.md`
  (gitignored, lido automaticamente pelo Claude Code) — o dono não perde nada.
- Skill de projeto `.claude/skills/canal-diario/SKILL.md` mapeando frases ("preparar a live", "live ativa",
  "live finalizada", "anexar thumbnail", "configurar") para os comandos.
- `docs/COMECE_AQUI.md`: guia leigo do zero (Git, clonar ou baixar ZIP, instalador, abrir o agente, configurar,
  Google, OBS, rotina diária, Instagram opcional, cartão de frases). README com Quick Start do modo diário
  primeiro e Docker como avançado. Arquivo `LICENSE` MIT (o README já declara MIT).
- Arquivos velhos da raiz (`RESUMO_PARA_OUTRA_IA.md`, `spec.MD`, `IMPLEMENTATION_COMPLETE.md`,
  `PHASES_COMPLETED.md`, `plan.md`) → `docs/archive/`; scripts avulsos com ID de vídeo → `scripts/dono_avulsos/`
  com aviso "não use". Nada é apagado.

**Privacidade e histórico.** Redigir os itens sensíveis listados no Contexto e `~` em scripts/docs.
Como estão em commits ainda não enviados, reescrever **só** `origin/master..feat/thumbnail-studio` com
`git filter-branch` + script de redação, depois de criar `backup/pre-redacao`. Nada já público muda.
(O e-mail de autor dos commits já é público nos 43 commits do master.)

## Tarefas (lotes, cada um fecha com handoff em `specs/016-distribuicao-publica/handoff.md`)

- **L0 Spec** — gravar `specs/016-distribuicao-publica/` (spec, plan, research, tasks, quickstart = esboço do COMECE_AQUI).
- **L1 Privacidade** [P] — redações + `social_commands` sem e-mail fixo; commit dos handoffs 011/012/013/015; reescrita
  dos 49+ commits locais com backup. Verificação: `git log -p origin/master..HEAD | grep -E` nos padrões → 0.
- **L2 Perfil do canal** — loader + example + `channel.yaml` do dono; troca das strings de marca e PS5; defaults de
  pós-live; `origins.md`/README. Verificação: testes unitários + `preparar a live` local com perfil do dono gera
  pacote idêntico ao de hoje (diff do JSON) e com perfil PC sai sem "PS5".
- **L3 Windows** [P com L2 onde não houver arquivo em comum] — trava multiplataforma; escape FFmpeg; CI com
  matriz `ubuntu-latest` + `windows-latest`.
- **L4 Instalação + configurar** — scripts de instalação, comando `configurar`, `doctor` modo diário, `.env.example`,
  pesquisa oficial do Google.
- **L5 Thumbnail** — bloco destacado, bioma Oriente Médio, modos `imagem_propria`/`fixa`, ajuste automático no anexar.
- **L6 Live PC + pós-live** — `broadcastType`, gravação OBS por horário, guia do dia seguinte.
- **L7 Docs/agentes** — AGENTS/CLAUDE genéricos, `CLAUDE.local.md`, skill, COMECE_AQUI, README, LICENSE, arquivo morto.
- **L8 CI + verificação de instalação limpa** — testes sem dependência de keyring/D-Bus (`keyring.backends.null` no CI)
  e com `skipif` de ffmpeg nos 2 arquivos sem ele; ruff do CI como aviso (os 505 erros antigos ficam para outra
  spec, para não gerar diff em 327 arquivos).
- **L9 Subir** — com "pode commitar" e a confirmação do push no momento: `git push origin feat/thumbnail-studio`,
  abrir PR para `master`, CI verde, merge com OK. O ramo remoto `codex/windows-onboarding-*` só é apagado com OK.

Executores Haiku por lote, verificador roda os comandos, revisor Sonnet revisa L1 (privacidade), L2 e L3 antes do
commit. Nenhum lote escreve no YouTube/Instagram.

## Verificação ponta a ponta

1. `pytest -m unit` verde no Linux; CI verde em Ubuntu **e Windows** no PR.
2. Clone limpo numa pasta de rascunho → `scripts/instalar_linux_mac.sh` → `configurar --nao-interativo` com perfil de
   teste (sem OAuth real) → `doctor` sem FAIL de Postgres/Redis → `daily status` e `daily 'preparar a live' --cenario
   'neve em Arland'` com perfil PC: um prompt destacado, bioma inverno, sem "PS5", nenhuma escrita remota.
3. Mesmo teste com `--cenario 'Oriente Médio'` → bioma `oriente_medio`; `anexar thumbnail` com imagem 1536×1024 e WebP → aceita, sai 1280×720 < 2 MB.
4. Perfil do dono: pacote de `preparar a live` igual ao de antes (exceto campos de data/ID).
5. Varredura final de sensíveis no que será enviado (`git log -p origin/master..HEAD`) e de segredos → limpa.
6. Teste real no Windows (opcional, com OK do dono para instalar Python no lado Windows desta máquina): rodar
   o instalador e `doctor` via PowerShell. O teste real de OAuth/live fica para a primeira pessoa que usar, com o
   dono acompanhando (`live ativa` e `live finalizada` exigem conta e live reais).

## Fora do escopo

Gerador de thumbnail para outros jogos (GT7 etc.), correção dos 505 erros de lint antigos, Docker no Windows,
automação do Studio, TikTok.
