# YouTube Automation System

Modular, secure, automated system for managing, analyzing, editing, SEO optimizing, creating thumbnails, producing Shorts, and publishing videos for a gaming YouTube channel.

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

### Windows (Docker Desktop)

For a fresh Windows computer, see the [Windows setup guide](docs/WINDOWS_SETUP.md).
It uses Docker Desktop so Python, FFmpeg, PostgreSQL, and Redis run in containers;
YouTube OAuth must be authorized separately on each computer.

```powershell
git clone https://github.com/BertoRcsb/YouTube-Automation-System.git
Set-Location YouTube-Automation-System
.\scripts\setup_windows.ps1
```

### Linux/macOS

Use the shell-based setup and `make` commands below.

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
├── apps/
│   ├── api/          # API entry point
│   ├── cli/          # CLI entry point
│   └── dashboard/    # Dashboard (future)
├── src/
│   ├── domain/       # Business logic (pure)
│   ├── application/  # Use cases and ports
│   ├── infrastructure/ # External adapters
│   └── interfaces/   # API and CLI handlers
├── workers/         # Async job workers
├── storage/         # Video files and assets
├── config/          # Game and prompt configs
├── tests/           # Unit, integration, E2E tests
├── scripts/         # Utility scripts
└── docs/            # Documentation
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
- [Windows setup guide](docs/WINDOWS_SETUP.md)
- [Operational handoff](docs/AI_HANDOFF.md)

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
