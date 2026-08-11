# Development Guide

## Quick Start

### Setup

```bash
make setup
```

This will:
- Install Python 3.13+
- Install dependencies (dev and prod)
- Run initial checks

### Development Environment

```bash
make dev
```

This starts Docker Compose with:
- FastAPI API on port 8000
- PostgreSQL on port 5432
- Redis on port 6379
- Dramatiq worker

### First Time Setup

```bash
# 1. Setup project
make setup

# 2. Start services
make dev

# 3. Authenticate with YouTube
make oauth

# 4. Check system health
make health

# 5. Sync existing videos
make sync
```

## Commands

### Development

```bash
make dev              # Start services
make down             # Stop services
make logs             # View all logs
make logs-api         # View API logs only
```

### Code Quality

```bash
make lint             # Check code with Ruff
make format           # Auto-format with Ruff
make typecheck        # Type checking with mypy
make test             # Run all tests
make test-unit        # Unit tests only
make test-integration # Integration tests only
```

### Database

```bash
make migrate          # Apply pending migrations
make migration        # Create new migration
make db-shell         # PostgreSQL shell
```

### YouTube Operations

```bash
make oauth            # Authenticate with YouTube
make health           # System health check
make sync             # Sync channel videos
make analyze          # Analyze a video
make seo              # Generate SEO metadata
make approve          # Approve for publication
make publish          # Publish to YouTube
```

## Workflow

### 1. Create Feature Branch

```bash
git checkout -b feature/my-feature
```

### 2. Make Changes

- Follow SOLID principles
- Write tests first (TDD preferred)
- Keep commits atomic
- Use Conventional Commits

### 3. Test Locally

```bash
make format           # Format code
make lint             # Check style
make typecheck        # Check types
make test             # Run tests
```

### 4. Commit and Push

```bash
git add .
git commit -m "feat: describe your feature"
git push origin feature/my-feature
```

### 5. Create Pull Request

PR description should include:
- What changed and why
- Testing done
- Screenshots for UI changes

## Code Standards

### Python Style

- Python 3.13+
- Type hints required
- Docstrings for public APIs
- Clean code principles

### Domain Layer

- Pure functions
- No I/O operations
- No external dependencies
- Thorough tests

### Testing

```python
# Good: Clear, specific test
def test_video_status_transitions():
    video = Video(...)
    video.mark_as_analyzing()
    assert video.status == VideoStatus.ANALYZING


# Avoid: Vague, multiple assertions
def test_video():
    v = Video(...)
    v.mark_as_analyzing()
    assert v.status == VideoStatus.ANALYZING
    assert v.id is not None
```

## Database Migrations

### Creating a Migration

```bash
make migration NAME=add_new_table
```

This creates a file in `alembic/versions/`. Edit it to define the migration:

```python
def upgrade() -> None:
    op.create_table(
        "new_table",
        sa.Column("id", sa.UUID, primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("new_table")
```

### Applying Migrations

```bash
make migrate
```

## Debugging

### View Logs

```bash
make logs              # All services
make logs-api          # API only
docker compose logs -f worker  # Worker only
```

### Database Shell

```bash
make db-shell

# Example queries
SELECT * FROM videos;
SELECT * FROM channels;
```

### Python Shell

```bash
make shell
>>> from src.domain.entities.video import Video
>>> from src.domain.value_objects.title import Title
```

### Test with Coverage

```bash
pytest tests/ --cov=src --cov-report=html
# Open htmlcov/index.html in browser
```

## Secrets Management

### Local Development

Secrets are stored in OS Keyring:

```bash
# Store a secret
keyring set youtube-automation YT_CLIENT_ID "your-client-id"

# Retrieve a secret
keyring get youtube-automation YT_CLIENT_ID

# List all secrets
keyring get youtube-automation
```

### Setting Up YouTube OAuth

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create OAuth 2.0 credentials (Desktop application)
3. Download `client_secret.json`
4. Run: `make oauth`
5. Follow the browser authorization flow
6. Tokens are automatically stored in keyring

## Performance

### Running Tests Efficiently

```bash
# Run specific test file
pytest tests/unit/test_entities.py

# Run specific test
pytest tests/unit/test_entities.py::TestVideo::test_status_transitions

# Run with verbose output
pytest -v

# Stop on first failure
pytest -x

# Run in parallel
pytest -n 4
```

### Database Performance

Monitor slow queries:

```sql
-- Show active queries
SELECT * FROM pg_stat_statements ORDER BY mean_exec_time DESC;

-- Show table sizes
SELECT schemaname, tablename, pg_size_pretty(pg_total_relation_size(schemaname||'.'||tablename))
FROM pg_tables ORDER BY pg_total_relation_size DESC;
```

## Troubleshooting

### "Database connection refused"

```bash
# Check if PostgreSQL is running
docker compose ps

# View PostgreSQL logs
docker compose logs postgres

# Restart services
make down
make dev
```

### "Secret not found in keyring"

```bash
# Authenticate with YouTube
make oauth

# Verify secrets are stored
keyring get youtube-automation YT_REFRESH_TOKEN
```

### "FFmpeg not found"

```bash
# Check installation
which ffmpeg
ffmpeg -version

# On macOS
brew install ffmpeg

# On Ubuntu
sudo apt-get install ffmpeg
```

### Import errors

```bash
# Reinstall dependencies
pip install -e ".[dev]"

# Clear Python cache
make clean
```

## Resources

- [Clean Architecture](https://blog.cleancoder.com/uncle-bob/2012/08/13/the-clean-architecture.html)
- [SOLID Principles](https://en.wikipedia.org/wiki/SOLID)
- [FastAPI Docs](https://fastapi.tiangolo.com/)
- [SQLAlchemy Docs](https://docs.sqlalchemy.org/)
- [YouTube Data API](https://developers.google.com/youtube/v3)
- [pytest Documentation](https://docs.pytest.org/)
