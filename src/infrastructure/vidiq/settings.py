from __future__ import annotations

import os
from dataclasses import dataclass, field

DEFAULT_VIDIQ_MCP_URL = "https://mcp.vidiq.com/mcp"

OAUTH_TOKENS_SECRET_KEY = "vidiq_mcp_oauth_tokens"
OAUTH_CLIENT_INFO_SECRET_KEY = "vidiq_mcp_client_info"


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_bool_alias(primary: str, alias: str, default: bool) -> bool:
    """Read the canonical setting while accepting the legacy env name."""
    if os.getenv(primary) is not None:
        return _env_bool(primary, default)
    return _env_bool(alias, default)


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError:
        return default


DEFAULT_KNOWN_COSTS: dict[str, float] = {
    "vidiq_generate_thumbnail": 22.0,
    "vidiq_refine_thumbnail": 22.0,
    "vidiq_score_thumbnail": 5.0,
    "vidiq_similar_thumbnails": 5.0,
    "vidiq_score_title": 5.0,
}


def _parse_known_costs(raw: str | None) -> dict[str, float]:
    """Parse ``"tool=cost,tool2=cost2"`` into a dict, skipping malformed entries."""
    if raw is None or not raw.strip():
        return dict(DEFAULT_KNOWN_COSTS)
    parsed: dict[str, float] = {}
    for entry in raw.split(","):
        entry = entry.strip()
        if not entry or "=" not in entry:
            continue
        key, _, value = entry.partition("=")
        key = key.strip()
        value = value.strip()
        if not key or not value:
            continue
        try:
            parsed[key] = float(value)
        except ValueError:
            continue
    return parsed or dict(DEFAULT_KNOWN_COSTS)


@dataclass(slots=True)
class VidIQSettings:
    """Runtime configuration for the vidIQ MCP integration.

    All values come from the environment with safe defaults: credit
    usage is disabled unless explicitly authorized via VIDIQ_CREDITS=1
    (or the older VIDIQ_ALLOW_CREDIT_USAGE=1 name).
    """

    mcp_url: str = field(default_factory=lambda: os.getenv("VIDIQ_MCP_URL", DEFAULT_VIDIQ_MCP_URL))
    allow_credit_usage: bool = field(
        default_factory=lambda: _env_bool_alias("VIDIQ_CREDITS", "VIDIQ_ALLOW_CREDIT_USAGE", False)
    )
    max_credits_per_video: float = field(
        default_factory=lambda: _env_float("VIDIQ_MAX_CREDITS_PER_VIDEO", 50.0)
    )
    min_credit_reserve: float = field(
        default_factory=lambda: _env_float("VIDIQ_MIN_CREDIT_RESERVE", 0.0)
    )
    default_credit_cost: float = field(
        default_factory=lambda: _env_float("VIDIQ_DEFAULT_CREDIT_COST", 5.0)
    )
    allow_paid_job_retry: bool = field(
        default_factory=lambda: _env_bool("VIDIQ_RETRY_PAID_JOB", False)
    )
    expected_channel_id: str = field(
        default_factory=lambda: (
            os.getenv("VIDIQ_EXPECTED_CHANNEL_ID") or os.getenv("YOUTUBE_EXPECTED_CHANNEL_ID", "")
        )
    )
    # The OAuth callback listens inside the `api` container; docker-compose
    # publishes this port to the host so the operator's browser can reach it.
    oauth_callback_host: str = field(
        default_factory=lambda: os.getenv("VIDIQ_OAUTH_CALLBACK_HOST", "0.0.0.0")
    )
    oauth_callback_port: int = field(
        default_factory=lambda: int(os.getenv("VIDIQ_OAUTH_CALLBACK_PORT", "8889"))
    )
    oauth_callback_path: str = field(
        default_factory=lambda: os.getenv(
            "VIDIQ_OAUTH_CALLBACK_PATH", "/integrations/vidiq/oauth/callback"
        )
    )
    # URL the operator's browser is redirected to; must resolve to the
    # callback listener from the host machine.
    oauth_redirect_base: str = field(
        default_factory=lambda: os.getenv("VIDIQ_OAUTH_REDIRECT_BASE", "http://localhost:8889")
    )
    # Token endpoint used to renew the stored session without a browser. Left
    # empty it becomes "<mcp_url>/token": vidIQ answers there, not on the host
    # root the SDK would guess.
    token_url: str = field(default_factory=lambda: os.getenv("VIDIQ_TOKEN_URL", ""))
    request_timeout_seconds: float = field(
        default_factory=lambda: _env_float("VIDIQ_REQUEST_TIMEOUT", 60.0)
    )
    job_poll_interval_seconds: float = field(
        default_factory=lambda: _env_float("VIDIQ_JOB_POLL_INTERVAL", 10.0)
    )
    job_poll_timeout_seconds: float = field(
        default_factory=lambda: _env_float("VIDIQ_JOB_POLL_TIMEOUT", 900.0)
    )
    known_costs: dict[str, float] = field(
        default_factory=lambda: _parse_known_costs(os.getenv("VIDIQ_KNOWN_COSTS"))
    )
    daily_credit_cap: float = field(
        default_factory=lambda: _env_float("VIDIQ_DAILY_CREDIT_CAP", 150.0)
    )

    def __post_init__(self) -> None:
        self.token_url = self.token_url.strip() or f"{self.mcp_url.rstrip('/')}/token"

    @property
    def oauth_redirect_uri(self) -> str:
        return f"{self.oauth_redirect_base.rstrip('/')}{self.oauth_callback_path}"
