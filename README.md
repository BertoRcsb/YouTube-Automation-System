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
- [YouTube Integration](docs/YOUTUBE.md)
- [SEO Pipeline](docs/SEO_PIPELINE.md)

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
