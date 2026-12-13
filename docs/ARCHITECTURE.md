# Architecture

## Overview

YouTube Automation System follows **Clean Architecture** principles with a focus on:

- **Dependency Inversion**: Dependencies point inward
- **Testability**: All components are independently testable
- **Modularity**: Clear separation of concerns
- **Security**: Secrets management and secure defaults

## Layers

```
┌─────────────────────────────────────┐
│      Interfaces (API, CLI)          │
├─────────────────────────────────────┤
│        Application Layer            │
│    (Use Cases, DTOs, Ports)         │
├─────────────────────────────────────┤
│          Domain Layer               │
│  (Entities, Value Objects, Rules)   │
├─────────────────────────────────────┤
│      Infrastructure Layer           │
│  (Repositories, External APIs)      │
└─────────────────────────────────────┘
```

### Domain Layer

**Pure business logic** - no external dependencies.

- **Entities**: Channel, Video, EditPlan, SeoAnalysis, Publication
- **Value Objects**: VideoId, Timestamp, Title, Tags, SeoScore
- **Services**: Business logic independent of persistence
- **Repositories**: Abstract interfaces only
- **Enums**: VideoStatus, PublicationStatus, JobStatus

### Application Layer

**Use Cases** - orchestrate domain logic.

- **Use Cases**: Coordinate domain objects and repositories
- **Ports**: Abstract interfaces for infrastructure
- **DTOs**: Data transfer objects for external communication

### Infrastructure Layer

**External integrations** - implements ports.

- **Persistence**: SQLAlchemy, Alembic, PostgreSQL
- **YouTube**: YouTube Data API v3 client, OAuth
- **Secrets**: Keyring provider, GCP Secret Manager
- **Storage**: Local, Google Cloud Storage
- **Queue**: Redis + Dramatiq

### Interfaces Layer

**HTTP API and CLI** - thin layer exposing application.

- **API**: FastAPI routes
- **CLI**: Click commands
- **Workers**: Dramatiq async tasks

## Dependency Flow

```
Domain ← Application ← Infrastructure ← Interfaces
         ↑                              ↑
         └──────────────────────────────┘
```

Dependencies always point **inward** toward the Domain.

## Key Patterns

### Ports & Adapters

External services are accessed through Ports (interfaces).

```python
# Port (in application)
class SecretProvider(Protocol):
    async def get(self, key: str) -> str: ...


# Adapter (in infrastructure)
class KeyringSecretProvider:
    async def get(self, key: str) -> str:
        return keyring.get_password(...)
```

### Repository Pattern

Data access is abstracted through repositories.

```python
# Domain
class VideoRepository(Protocol):
    async def save(self, video: Video) -> None: ...


# Implementation
class VideoRepositoryImpl:
    async def save(self, video: Video) -> None:
        model = VideoModel(...)
        session.add(model)
```

### Value Objects

Encapsulate domain concepts with validation.

```python
class Title:
    def __init__(self, value: str):
        if not (5 <= len(value) <= 100):
            raise ValueError("Invalid title length")
        self._value = value
```

## Project Structure

```
youtube-automation/
├── src/
│   ├── domain/           # Business rules
│   │   ├── entities/
│   │   ├── value_objects/
│   │   ├── repositories/
│   │   ├── services/
│   │   └── enums/
│   │
│   ├── application/      # Use cases & ports
│   │   ├── use_cases/
│   │   ├── ports/
│   │   └── dto/
│   │
│   ├── infrastructure/   # External adapters
│   │   ├── persistence/
│   │   ├── youtube/
│   │   ├── secrets/
│   │   ├── storage/
│   │   └── queue/
│   │
│   └── interfaces/       # API & CLI
│       ├── api/
│       └── cli/
│
├── tests/
│   ├── unit/
│   ├── integration/
│   └── e2e/
│
├── config/               # Game & prompt configs
│   ├── games/
│   └── prompts/
│
└── storage/              # Video files
    ├── incoming/
    ├── working/
    ├── rendered/
    ├── shorts/
    ├── thumbnails/
    └── transcripts/
```

## No Framework Dependencies in Domain

The Domain layer MUST NOT import:

- YouTube Data API
- Google Auth
- SQLAlchemy
- FastAPI
- Dramatiq
- Storage clients
- External libraries

This ensures the domain is testable without external services.

## Testing Strategy

### Unit Tests

Test domain logic in isolation.

```python
def test_video_status_transition():
    video = Video(...)
    video.mark_as_analyzing()
    assert video.status == VideoStatus.ANALYZING
```

### Integration Tests

Test infrastructure with real databases.

```python
async def test_save_video_to_database():
    repo = VideoRepositoryImpl(session)
    video = Video(...)
    await repo.save(video)
    assert await repo.find_by_id(video.id) is not None
```

### E2E Tests

Test full workflows end-to-end.

```python
async def test_sync_channel_workflow():
    result = await sync_channel_use_case.execute()
    assert result["synced"] > 0
```

## Configuration

### Environment Variables

```dotenv
APP_ENV=development
DATABASE_URL=postgresql://...
REDIS_URL=redis://...
SECRET_PROVIDER=keyring
STORAGE_PROVIDER=local
LOG_LEVEL=INFO
```

### Game Configuration

Per-game configuration in `config/games/`:

```yaml
game:
  id: arma-reforger
  name: "Arma Reforger"

analysis:
  prioritize:
    - firefights
    - explosions
```

### AI Prompts

Prompts in `config/prompts/`:

- `video_analysis.md`: Identify key moments and pacing
- `seo_analysis.md`: Generate SEO metadata
- `shorts_analysis.md`: Find shorts candidates

## Security

See [SECURITY.md](../SECURITY.md) for detailed security policies.

Key principles:

- Secrets through SecretProvider only
- No hardcoded credentials
- Sanitized logging
- Audit events for important operations
- Environment-based configuration

## Critical Files for Maintenance

### High-Priority Refactoring Targets

**`src/interfaces/cli/pipeline_commands.py`** (2672 lines)
- Monolithic command file covering video pipeline orchestration
- Contains dry-run guards, approval gates, and state management
- Refactoring opportunity: extract workflow logic to orchestrators in `src/application/workflow/`
- Current owner: pipeline execution, local→remote transitions

**`src/application/workflow/release.py`**
- DryRunGuard implementation and approval gate logic
- Handles publication authorization, remote write safety
- Critical for preventing accidental YouTube writes
- Requires careful review before any changes

**`src/infrastructure/youtube/youtube_client.py`**
- YouTube Data API v3 client wrapper
- Quota management (multiple credential sets: default, YOUTUBE_CREDENTIAL_SET=2/3/4)
- Each credential has independent 10,000 unit/day quota
- Before bulk operations, test quota with `inspect-video` or `channels.list`
- Current production setup: 4 OAuth apps, 40,000 total units/day

### Operational Knowledge

- **Credentials**: `src/infrastructure/youtube/youtube_oauth.py` implements multi-credential rotation via `YOUTUBE_CREDENTIAL_SET` env var
- **Audio Language Bug (Fixed)**: Always GET full snippet before `videos.update(part="snippet")` to avoid silent field zeroing
- **Thumbnail Verification**: dHash comparison may report false failures due to YouTube CDN lag (wait 10-15s before concluding failure)
- **Session State**: `storage/working/channel_audit/SESSION_2026-10-30_HANDOFF.md` documents channel audit, bug fixes, and operational context

## Future Evolution

The architecture supports future additions without redesign:

- Additional video sources (PS5, OBS, etc.)
- Machine learning models
- Multiple storage backends
- Distributed processing
- Advanced analytics

Implement as new adapters without changing Domain or core Application logic.
