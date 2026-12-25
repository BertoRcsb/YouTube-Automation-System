# YouTube Automation System

> **Decisão editorial (specs 033/034):** para o canal de referência, preserve a live original, no máximo um Short por dia (zero se faltar qualidade), um compilado semanal OU duas partes não sobrepostas quando houver qualidade suficiente; 1–2 Reels/dia no Instagram, máximo 2; gameplay gravada recebe SEO próprio. Cérebro e Hermes obrigatórios no preparo, com aprendizado registrado. Guardas e rotinas implementadas e testadas localmente; revisão humana integral, inventário e gates remotos ainda precisam ser comprovados. Use apenas `daily 'live finalizada' --no-publish` quando o dono der a ordem; não execute a variante que agenda/publica automaticamente enquanto esses gates não forem verificados. Preserve a máxima qualidade nativa sem upscale e aprovações humanas separadas de upload privado e publicação. Leia a [metodologia pública](specs/034-filtro-narrativo-shorts/public-methodology.md). Outros perfis permanecem como estavam.

> **Leitura obrigatória:** agentes e desenvolvedores devem ler primeiro o
> contrato canônico em [`origins.md`](origins.md), depois este README e somente
> então o código relacionado à tarefa.

Modular, secure, automated system for managing, analyzing, editing, SEO optimizing, creating thumbnails, producing Shorts, and publishing videos for a gaming YouTube channel.

The owner's current explicit order defines the requested product behavior within
platform, system, and safety constraints. Preparation is local: only `live ativa`
may apply a prepared live package, and only `publicar` may publish prepared items.
See `origins.md` for the complete command contract, workflow, and invariants.

## Architecture

- **Clean Architecture**: Domain, Application, Infrastructure layers
- **SOLID Principles**: Single Responsibility, Open/Closed, Liskov Substitution, Interface Segregation, Dependency Inversion
- **Dependency Inversion**: Dependencies point inward
- **Secure by Default**: No secrets in code, environment variables, or Git

## Stack

- **Runtime diário**: Python 3.14 em `.venv` (o código declara Python 3.13+)
- **API**: FastAPI
- **Database**: PostgreSQL + SQLAlchemy + Alembic
- **Cache/Queue**: Redis + Dramatiq
- **Video Processing**: FFmpeg + FFprobe
- **APIs**: YouTube Data API v3, Google OAuth 2.0
- **Cloud**: Google Cloud Storage, Secret Manager
- **Secrets (Dev)**: OS Keyring
- **Testing**: Pytest
- **Quality**: Ruff, mypy

## Comece aqui

**Não programa?** Siga o guia [`docs/COMECE_AQUI.md`](docs/COMECE_AQUI.md): baixar,
rodar o instalador, abrir o Claude Code ou o Codex na pasta e dizer `configurar`.

Resumo técnico do modo diário (não precisa de Docker, Postgres nem Redis):

```bash
# Windows (PowerShell)
powershell -ExecutionPolicy Bypass -File scripts\instalar_windows.ps1
# Linux, WSL ou macOS
bash scripts/instalar_linux_mac.sh

# depois, com o Python da .venv:
python -m src.interfaces.cli.main configurar            # o que falta
python -m src.interfaces.cli.main configurar perfil --nome "Meu Canal" --plataforma PC
python -m src.interfaces.cli.main configurar google --abrir
python -m src.interfaces.cli.main configurar login      # OAuth publicar + métricas, detecta o canal
```

O perfil do canal fica em `config/channel.yaml` (local, fora do Git; modelo em
[`config/channel.example.yaml`](config/channel.example.yaml)): nome, comunidade,
plataforma (PC, PS5, PS4, Xbox), jogo, formatos do pós-live e modo da capa
(`prompt_epico`, `imagem_propria`, `fixa`, `ia_automatica`). Os textos de jogo em
`config/knowledge/series_templates.yaml` usam marcadores (`<<plataforma>>`,
`<<canal>>`) preenchidos pelo perfil, e o perfil pode substituir qualquer chave
em `series.<jogo>`. O canal de referência, onde o sistema nasceu, está em
[`config/channels/berto-rcsb-plays.yaml`](config/channels/berto-rcsb-plays.yaml);
os testes rodam com ele.

### Modo servidor (avançado, Docker)

A API FastAPI, o worker e o agendador de redes rodam em Docker com Postgres e
Redis. Não são necessários para o fluxo diário.

```bash
make setup
make dev          # API http://localhost:8000, PostgreSQL 5432, Redis 6379
make health
```

## Project Structure

```
youtube-automation/
├── src/
│   ├── domain/                    # Business logic (pure)
│   │   ├── entities/              # Channel, Video, EditPlan, Publication
│   │   ├── value_objects/         # VideoId, Title, Tags, SeoScore
│   │   ├── repositories/          # Abstract interfaces
│   │   ├── services/              # Business rules
│   │   └── enums/                 # Status, states
│   ├── application/               # Use cases and ports
│   │   ├── use_cases/             # Coordinate domain logic
│   │   ├── ports/                 # Abstract interfaces
│   │   ├── dto/                   # Data transfer objects
│   │   ├── services/              # Application services
│   │   ├── agents/                # AI agents
│   │   ├── orchestrators/         # Workflow orchestrators
│   │   └── workflow/              # Release and approval gates
│   ├── infrastructure/            # External integrations
│   │   ├── youtube/               # YouTube Data API v3, OAuth
│   │   ├── vidiq/                 # vidIQ API integration
│   │   ├── ai/                    # Gemini, Claude API
│   │   ├── video/                 # FFmpeg, video processing
│   │   ├── audio/                 # Audio processing
│   │   ├── imaging/               # Image processing, thumbnails
│   │   ├── persistence/           # PostgreSQL, SQLAlchemy
│   │   ├── secrets/               # Keyring, GCP Secret Manager
│   │   ├── trends/                # Trend analysis
│   │   ├── analysis/              # Analysis services
│   │   └── logging/               # Structured logging
│   └── interfaces/                # API and CLI handlers
│       ├── api/                   # FastAPI routes
│       └── cli/                   # Click commands
├── storage/                       # Video files and assets
│   ├── incoming/                  # Raw source files
│   ├── working/                   # Processing state
│   ├── rendered/                  # Final videos
│   ├── shorts/                    # Short-form content
│   ├── thumbnails/                # Generated thumbnails
│   └── transcripts/               # Transcriptions
├── config/                        # Game and prompt configs
│   ├── games/                     # Per-game configuration
│   └── prompts/                   # AI prompts
├── tests/                         # Unit, integration, E2E tests
├── scripts/                       # Utility scripts
└── docs/                          # Documentation
```

## Commands

### Setup & Development

```bash
make setup          # Install dependencies
make dev            # Start services (docker-compose)
make down           # Stop services
```

### Code Quality

```bash
make lint           # Run Ruff linter
make format         # Format code with Ruff
make typecheck      # Run mypy type checking
make test           # Run all tests
```

### YouTube Integration

```bash
make oauth          # Authenticate with YouTube
make health         # Check all system components
make sync           # Sync channel videos
make analyze        # Analyze a video
make seo            # Generate SEO metadata
make approve        # Mark video for publication
make publish        # Publish to YouTube
```

### Ciclo diário do canal

Use o ambiente local Python 3.14. `make setup` cria `.venv` e instala o
projeto; nos comandos abaixo, substitua `python` por `.venv/bin/python` para
garantir que a execução use esse ambiente.

```bash
.venv/bin/python -m src.interfaces.cli.main daily 'preparar a live' --map Anizay
.venv/bin/python -m src.interfaces.cli.main daily 'preparar live de hoje'
.venv/bin/python -m src.interfaces.cli.main daily 'live iniciada' --live-id '<ID>'
.venv/bin/python -m src.interfaces.cli.main daily 'ultimos 5 minutos bons para short'
.venv/bin/python -m src.interfaces.cli.main daily 'ultimos 10 minutos bons para corte'
.venv/bin/python -m src.interfaces.cli.main daily 'ultimos 12 minutos bons para gameplay'
.venv/bin/python -m src.interfaces.cli.main daily status
.venv/bin/python -m src.interfaces.cli.main daily 'live ativa'
.venv/bin/python -m src.interfaces.cli.main daily 'live finalizou' --source /caminho/exportacao-autorizada.mp4
.venv/bin/python -m src.interfaces.cli.main daily 'o cenário de hoje é Guerra urbana em Manhattan'
.venv/bin/python -m src.interfaces.cli.main daily 'live finalizada' --no-publish --trecho 01:12:30-01:13:20
.venv/bin/python -m src.interfaces.cli.main daily 'otimização máxima do vídeo https://youtu.be/<id>'
.venv/bin/python -m src.interfaces.cli.main daily 'preparar os shorts, os cortes e a gameplay'
.venv/bin/python -m src.interfaces.cli.main daily publicar
```

No perfil de referência, o pós-live prepara apenas Shorts, no máximo um por dia BRT
(`post_live` e `shorts.max_per_day`); não publica sem revisão humana e aprovação
exata. Descoberta de Shorts prefere 7–25s, até 60s se a narrativa exigir. Momentos
do dono têm prioridade de triagem, não aprovação automática. Só o início real
confirmado no YouTube arma o cronômetro global; a preparação apenas configura
a observação. Cada marcador usa seu instante original e reinicia apenas o relógio
auxiliar. Para Shorts, escanear primeiro a janela se identidade temporal, digest
e cobertura da fonte estiverem comprovados; revisão pendente bloqueia; fallback
integral só com janela verificada vazia. Cortes e gameplay priorizam os marcadores
no ranking após análise integral. A revisão local registra evidências e permanece
obrigatória antes de qualquer upload.

A semana editorial vai de domingo a sábado BRT. Escolha um compilado de toda a
semana OU duas partes exclusivas (domingo–quarta, quinta–sábado), sem misturar
modos nem sobrepor fontes. Dividir apenas quando ambas as janelas tiverem material
revisado suficiente; meta 15–25 min ou menos conforme qualidade. Não produzir
filler nem inventar fontes futuras. Gameplay gravada independentemente tem SEO
próprio. Use `preparar a gameplay` para um arco independente ou
`preparar a gameplay gigante` para montar material revisado; consultar a
[metodologia pública](specs/034-filtro-narrativo-shorts/public-methodology.md).
Reserva, aprovação de upload privado e aprovação de publicação são separadas.

```bash
.venv/bin/python -m src.interfaces.cli.main daily 'preparar a gameplay' --session-id '<sessão>' \
  --gameplay 00:12:10-00:19:40,00:23:05-00:38:20 --abertura 00:31:02-00:31:14
.venv/bin/python -m src.interfaces.cli.main daily 'medir o canal'
```

A abertura pode repetir um momento do arco e vira o capítulo `00:00 Abertura`.
`medir o canal` só lê e grava os resultados no ledger local. As tarefas exclusivas
do Studio são manuais, com autorização específica e confirmação de estado.

Para editar o próprio canal há duas ordens. `daily 'preparar o canal'` lê o canal (só leitura),
compara com `config/knowledge/channel_profile.yaml` e grava o pacote em
`storage/channel_branding/`, mostrando antes, depois e diferença. `daily 'aplicar o canal'`
aplica o pacote preparado: ordem no `OrderLedger`, snapshot do `brandingSettings`, escrita só de
palavras-chave, descrição e idioma padrão, readback de cada campo e desfazer se divergir. A
escrita exige o login do YouTube com escopo de escrita (`YOUTUBE_OAUTH_MODE=write`).

**Melhoria contínua (spec 017)** (capas, ordem permanente e rotina diária já existem; aprendizado e Instagram em construção):
`auditar as capas`, `preparar capas`, `aplicar capas`, `melhorar o canal [--sombra]`,
`autorizar melhoria contínua`, `pausar melhoria contínua` e `receber capas` (imagem gerada de graça
no app do Gemini, refinada pelo Codex sem mexer na estrutura). O time de agentes só chama a CLI;
nenhum agente escreve no canal por conta própria. A ordem permanente tem escopo, limites e
validade, e pode ser pausada com uma frase. Regras completas em
[`origins.md`](origins.md) e passo a passo em
[`specs/017-melhoria-continua/quickstart.md`](specs/017-melhoria-continua/quickstart.md).


O comando legado `daily 'preparar a gameplay gigante' --partes <sessão>,<sessão>,...`
monta rascunhos locais com capítulos e fontes rastreáveis. Para a rotina semanal
do perfil de referência, prevalecem as janelas exclusivas, reserva idempotente,
fontes completas verificadas e os limites acima: uma fonte faltante exige
revisão, não autoriza tratar uma compilação parcial como semana completa.
Não publicar rascunhos sem as aprovações exatas.

O estado diário fica em `storage/live_sessions/<session_id>/`; os pacotes,
artefatos e resultados mantêm `session_id`, `package_id` e IDs dos candidatos
para rastrear a mesma sessão de ponta a ponta. `preparar a live` registra o
estado e a pesquisa e entrega prompts para quatro famílias de thumbnail:
live, Short, cortes e gameplay. Para Arma Reforger, use em conjunto as duas
referências aprovadas: [Anizay em chamas](assets/thumbnail_references/arma_reforger_anizay_incendio.png)
e [operador na tempestade de poeira](assets/thumbnail_references/arma_reforger_operador_tempestade_poeira.png).
São mapas de composição; detalhes visuais não afirmam fatos da partida. Para
outro jogo, use `preparar a live sobre <jogo>`. Atualize contexto confirmado
com `mudamos de mapa para <mapa>` ou `resetamos o mapa`. Passe `--session-id`
quando houver mais de uma sessão elegível.

A capa da live é a capa épica diária (spec 004): um LLM de texto escreve por dia
a cena, o clima e as três linhas do texto, com banco de reserva quando falha ou
repete. O prompt completo fica em `thumbnail-prompt.md` na pasta da sessão, mesmo
quando a imagem não é gerada. A IA desenha texto e logos; nada é composto por
cima e o dono confere letras e logos na revisão. A memória das capas
(geradas e das lives do canal) fica em `storage/learning/live_thumbnails.json`
e evita repetir cena, headline e imagem parecida.

Use somente gravação própria ou exportação local autorizada como fonte, via
`--source` ou em `storage/live_sessions/<session_id>/source/`. Para importar
exportações autorizadas pela localização, configure `DAILY_RECORDINGS_ROOT`
com subpastas por sessão ou ID da transmissão. Se a transmissão de
origem for ambígua, informe `--live-id` ao encerrar. A arte final deve ser
associada ao item correto; use `--kind` e `--candidate-id` quando houver mais
de um candidato. A assinatura da marca e logos oficiais são aplicados na
composição final.

Use `--campaign`, `--mode` e `--detail` para registrar contexto e detalhes
confirmados da live. `--detail` pode ser repetido.

Pesquisa de mercado registra a região usada na busca separadamente do país
declarado pelo canal; a região de busca não comprova a localização do criador.
Cobertura e falhas parciais ficam associadas à sessão e aos IDs das evidências.

`publicar` usa visibilidade pública por padrão, após staging privado,
processamento e readback pela API do YouTube. `--publish-at` aceita horário ISO
e assume `America/Sao_Paulo` quando o fuso for omitido. Operações do YouTube
Studio, como vídeo relacionado, cards, telas finais, capa e comentário fixado,
são feitas manualmente no Studio. Escritas automatizadas são somente pela API
oficial; não use automação de navegador. Não há confirmação intermediária
entre etapas locais: o gate para escrita remota continua sendo a ordem exata
`live ativa` para o pacote da live ou `publicar` para os itens preparados.
Consulte `origins.md` para o contrato completo.

O resultado lista as tarefas manuais pendentes do Studio com o vídeo de destino
e os valores preparados. A publicação não aguarda automação do Studio.
[Termos do YouTube](https://br.youtube.com/t/terms)

A análise de mídia roda localmente por padrão. A opção de visão por Gemini
usa `DAILY_VISION_PROVIDER=gemini`, `DAILY_VISION_ROLE=daily_media_analysis`
e um limite de análises em `DAILY_VISION_DAILY_CALL_LIMIT`. Use uma conta
configurada como `FREE`. Para pesquisa com vidIQ, use a ordem explícita
`usar o vidIQ para otimização máxima` e o orçamento configurado no projeto.

O acesso ao vidIQ vale 30 minutos e é renovado sozinho com o refresh token
guardado, antes de cada conexão e uma vez quando a sessão cai no meio de uma
chamada; o navegador só é necessário no primeiro login (`vidiq-auth`). O endpoint
de renovação é `<VIDIQ_MCP_URL>/token` e pode ser trocado por `VIDIQ_TOKEN_URL`,
desde que seja https e do mesmo host.

As tags e hashtags medidas no nicho (spec 006) ficam no perfil do jogo em
`config/knowledge/series_templates.yaml`: `tags_market` (ordem = prioridade no
orçamento de 500 caracteres), `hashtags_market` e `shorts_title_hashtags`. A live
e os derivados usam a lista sem código novo quando ela for atualizada. O campo
`title_niche_check` de cada candidato lista o que falta no título para o padrão
dos líderes do nicho; é só um aviso.

Configure `DAILY_MARKET_ADVISORY_PROVIDERS=codex,claude` para habilitar a
classificação de títulos públicos do Brasil e de outros países, a análise do
histórico público do canal, sugestões de SEO e critérios de revisão para os
quatro formatos. Os serviços recebem somente títulos selecionados de vídeos
públicos. O fluxo local avalia os metadados e prompts efetivamente preparados.

O executor reserva o custo máximo antes de cada tentativa e compartilha o
limite de US$ 0,10 por dia em `America/Sao_Paulo` entre os comandos, inclusive
quando troca de provedor. O limite vale mesmo sem configuração:
`DAILY_MARKET_BUDGET_CENTS` ausente ou inválida significa 10 centavos, e só o
valor `UNLIMITED` tira o teto. Respostas validadas são reutilizadas para o mesmo
provedor, modelo e entrada.

As credenciais `openai_api_key` e `anthropic_api_key` ficam no SecretProvider.
Instale o extra `studio-ai` para usar o adaptador OpenAI. Os modelos padrão
são `gpt-5-mini` e `claude-haiku-4-5`. O perfil aceita modelos com preço
configurado no código via `DAILY_MARKET_CODEX_MODEL` e
`DAILY_MARKET_CLAUDE_MODEL`. A consolidação opcional via
`DAILY_MARKET_CONSOLIDATOR=codex` ou `claude` usa o mesmo teto diário e
o modelo definido em `DAILY_MARKET_CODEX_MEDIUM_MODEL` ou
`DAILY_MARKET_CLAUDE_MEDIUM_MODEL`.

O teste local abaixo usa uma gravação de verdade e simula as etapas de escrita
do YouTube para conferir renderização, repetição de ordens e limpeza.

```bash
DAILY_REAL_SMOKE_RECORDING=/caminho/gravacao.mp4 .venv/bin/python -m pytest \
  -o addopts= tests/integration/test_daily_workflow.py -k real_recording
```

### Shorts no Instagram e no TikTok

Use `publicar nas redes` no chat do projeto para reaproveitar Shorts já públicos.
A configuração inicial e o acompanhamento ficam no
[runbook de publicação nas redes](docs/shorts_autoposting_future.md).

Para levar os melhores Shorts já públicos ao Instagram sem esperar o Short do dia
(spec 010), use o lote: `daily 'preparar lote nas redes'` baixa e ranqueia (só local) e,
depois da revisão, `daily 'publicar lote nas redes' --social-review <arquivo>` pode agendar 1–2
Reels por dia (máximo 2), somente após inventário, revisão e autorização. Veja o runbook.

### Fluxo técnico legado de publicação local

Os comandos abaixo pertencem ao pipeline legado e continuam documentados para
runs que ainda dependem dele. O fluxo começa em privado e exige OAuth de escrita
para o canal esperado e um relatório `READY_FOR_REVIEW`. Para a rotina diária,
use os comandos da seção anterior e o gate de `origins.md`.

```bash
make publish-local VIDEO_PATH=/path/to/real-video.mp4 FINAL_PRIVACY=public
make approve-run RUN_ID=<run-id>
make resume-run RUN_ID=<run-id>
```

The upload is held private while YouTube processes it, then changed directly to
the requested `public` state only after remote verification. Tests use mocks and
dry-runs; they never publish synthetic content.

Local PS5 exports and Shorts can be prepared without remote writes:

```bash
python -m src.interfaces.cli.main media ingest /path/to/ps5-export.mp4 --source-kind ps5_export
python -m src.interfaces.cli.main media render-short source.mp4 short.mp4 --start 10 --end 45
```

Add `--execute` to render the Short locally with FFmpeg. The default only writes
an auditable dry-run manifest.

### Database

```bash
make migrate        # Apply migrations
make migration      # Create new migration
make db-shell       # PostgreSQL shell
```

### Utilities

```bash
make logs           # View all logs
make shell          # Python shell in container
make clean          # Remove Python cache files
```

## Documentation

- [Security Policy](SECURITY.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Development Guide](docs/DEVELOPMENT.md)
- [Operational handoff](docs/AI_HANDOFF.md)

### Referência visual das lives de Arma Reforger

As duas referências aprovadas para as thumbnails de Arma Reforger PS5 do
Berto RCSB Plays com o J4CKASS são [Anizay com a cidade em chamas](assets/thumbnail_references/arma_reforger_anizay_incendio.png)
e o [operador na tempestade de poeira](assets/thumbnail_references/arma_reforger_operador_tempestade_poeira.png).
Use-as em conjunto como mapas de composição para as quatro famílias do fluxo:
live, Short, cortes e gameplay. A rotina oferece três direções criativas por
família: ação, tensão e objetivo.

- Em 16:9, coloque o título branco condensado à esquerda e um operador com o
  patch do Brasil à direita, em uma ação legível. A silhueta pode passar à
  frente da borda do título sem prejudicar a leitura no celular.
- Use três planos claros: operador em primeiro plano, terreno e construções no
  meio, e atmosfera no horizonte. Na referência, o amanhecer frio contrasta
  com o fogo alaranjado distante, atrás das letras.
- Mantenha os logos oficiais do PS5 e do Arma Reforger no topo e a assinatura
  `BERTO RCSB PLAYS | J4CKASS` no rodapé. Aplique textos e logos na composição
  final e use `AO VIVO` nas peças de live.
- Para cada família, crie três variações da composição conforme o
  [fluxo de thumbnails](.agents/06-thumbnail-max.md): ação, tensão e objetivo.
  Varie o gesto do operador, o enquadramento e a atmosfera conforme o conteúdo
  da live. Use o nome do mapa confirmado e trate o incêndio como um recurso
  visual opcional, sem prometer um evento que a live não entrega.

## Security

**CRITICAL**: This project handles sensitive YouTube credentials. Never:

- Commit credentials to Git
- Print tokens in logs
- Store secrets in code
- Expose `.env` files
- Share refresh tokens

All secrets are managed through `SecretProvider`:
- **Development**: OS Keyring
- **Production**: Google Cloud Secret Manager

See [SECURITY.md](SECURITY.md) for full policy.

## License

MIT
