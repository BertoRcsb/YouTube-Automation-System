# Security Policy

## Critical Rules

### 1. Secrets Management

**NEVER**:
- Add credentials to Git
- Hardcode secrets in source code
- Print secrets in logs
- Store secrets in `.env` files committed to Git
- Create `credentials.json`, `token.json`, `client_secret.json` in repository

**ALWAYS**:
- Use `SecretProvider` for all secret access
- Reference secrets by key name only
- Rotate compromised secrets immediately
- Sanitize logs before they're written

### 2. Secret Files to Ignore

```
.env
.env.*
!.env.example

*.key
*.pem
*.p12
*.pfx

credentials.json
client_secret*.json
token.json
tokens.json

secrets/
.secret/
credentials/
oauth/
.auth/
```

All these are in `.gitignore`.

### 3. Environment Variables

Use `.env` locally (not in Git):

```dotenv
APP_ENV=development
DATABASE_URL=postgresql://...
REDIS_URL=redis://...
SECRET_PROVIDER=keyring

YOUTUBE_CLIENT_ID_SECRET=YT_CLIENT_ID
YOUTUBE_CLIENT_SECRET_SECRET=YT_CLIENT_SECRET
YOUTUBE_REFRESH_TOKEN_SECRET=YT_REFRESH_TOKEN
```

The values like `YT_CLIENT_ID` are **key references**, not the actual secrets.

### 4. Secret Provider Implementation

All credential access goes through `SecretProvider`:

```python
from src.application.ports.secret_provider import SecretProvider

provider: SecretProvider = ...
client_id = provider.get("YT_CLIENT_ID")
```

#### Development

Use OS Keyring:

```bash
keyring set youtube YT_CLIENT_ID "your-client-id"
keyring set youtube YT_CLIENT_SECRET "your-client-secret"
keyring set youtube YT_REFRESH_TOKEN "your-refresh-token"
```

#### Production

Use Google Cloud Secret Manager:

```bash
gcloud secrets create YT_CLIENT_ID --replication-policy="automatic" --data-file=-
```

### 5. Log Sanitization

Never log secrets. Sanitize automatically:

```python
SENSITIVE_FIELDS = {
    "password",
    "authorization",
    "access_token",
    "refresh_token",
    "api_key",
    "client_secret",
    "cookie",
    "session",
    "private_key",
}


def sanitize_log_entry(entry: dict) -> dict:
    for key in SENSITIVE_FIELDS:
        if key in entry:
            entry[key] = "[REDACTED]"
    return entry
```

### 6. YouTube OAuth Flow

```
User → Google OAuth → Authorization Code → Access Token + Refresh Token
                                                          ↓
                                                  SecretProvider
                                                          ↓
                                                  Never in Git
```

Refresh token is stored through `SecretProvider`, never in database.

### 7. Database Credentials

PostgreSQL credentials are passed via environment variables:

```
DATABASE_URL=postgresql://username:password@host:5432/database
```

Never hardcode in code.

### 8. API Keys & External Services

All external service credentials go through `SecretProvider`:

- YouTube API Client ID
- YouTube API Client Secret
- OpenAI API keys
- vidIQ API keys
- Google Cloud Service Account (for production)

### 9. Git Security

Before committing:

```bash
make lint        # Check for exposed secrets
git status       # Verify no credential files added
git diff         # Review all changes
```

Use git hooks to prevent accidents:

```bash
# In .git/hooks/pre-commit
grep -r "password\|secret\|token\|key" src/ || true
```

### 10. Incident Response

If a secret is accidentally exposed:

1. **DO NOT** push further
2. **DO NOT** try to hide it with another commit
3. **DO** create a new personal access token
4. **DO** rotate the exposed secret in the service
5. **DO** use `git reset` to remove the commit (locally only)
6. **DO** notify the team
7. **DO** audit git history for other exposures

### 11. Access Control

In team environments:

- Use service accounts for CI/CD
- Rotate keys regularly
- Limit secret access to necessary services
- Audit secret access logs in production

### 12. Third-Party Dependencies

Keep dependencies updated:

```bash
pip install --upgrade pip setuptools
pip install -e ".[dev]"
```

Review `pyproject.toml` before adding new packages.

## Compliance

This project handles:

- User authentication tokens (YouTube OAuth)
- API credentials (Google Cloud)
- Database credentials

All must be treated as **sensitive data** and protected accordingly.

## Questions?

When in doubt about security, ask. Better safe than sorry.
