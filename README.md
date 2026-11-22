# YouTube Automation System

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

- **Runtime**: Python 3.13+
- **API**: FastAPI
- **Database**: PostgreSQL + SQLAlchemy + Alembic
- **Cache/Queue**: Redis + Dramatiq
- **Video Processing**: FFmpeg + FFprobe
- **APIs**: YouTube Data API v3, Google OAuth 2.0
- **Cloud**: Google Cloud Storage, Secret Manager
- **Secrets (Dev)**: OS Keyring
- **Testing**: Pytest
- **Quality**: Ruff, mypy

## Quick Start

### Setup

```bash
make setup
```

### Development

```bash
make dev
```

Services will be running:
- API: http://localhost:8000
- PostgreSQL: localhost:5432
- Redis: localhost:6379

### First Time Setup

```bash
make oauth        # Authenticate with YouTube
make health       # Verify all dependencies
make sync         # Sync existing YouTube videos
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

### Safe local-to-public workflow

The requested final privacy defaults to `public`. Preparation never writes to
YouTube and automatic approval is disabled. A real publication requires a real
local video, valid write-scoped OAuth for the expected channel, a reviewed
`READY_FOR_REVIEW` report, and two deliberate commands:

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

A [thumbnail de Anizay com a cidade em chamas](assets/thumbnail_references/arma_reforger_anizay_incendio.png)
é a referência de composição aprovada para as lives de Arma Reforger PS5 do
Berto RCSB Plays com o J4CKASS.

- Em 16:9, coloque o título branco condensado à esquerda e um operador com o
  patch do Brasil à direita, em uma ação legível. A silhueta pode passar à
  frente da borda do título sem prejudicar a leitura no celular.
- Use três planos claros: operador em primeiro plano, terreno e construções no
  meio, e atmosfera no horizonte. Na referência, o amanhecer frio contrasta
  com o fogo alaranjado distante, atrás das letras.
- Mantenha os logos oficiais do PS5 e do Arma Reforger no topo e a assinatura
  `BERTO RCSB PLAYS | J4CKASS` no rodapé. Aplique textos e logos na composição
  final e use `AO VIVO` nas peças de live.
- Em cada preparação, crie três variações da composição conforme o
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
