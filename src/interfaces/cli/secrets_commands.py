"""`secrets` CLI group: manage API keys/tokens in the configured SecretProvider.

Values are never printed, logged, or echoed back — only presence/absence.
Writing uses a hidden prompt (or --from-stdin for scripted/CI use) so the
secret never appears in shell history or process listing.
"""

from __future__ import annotations

import asyncio
import sys

import click

KNOWN_SECRET_NAMES = (
    "anthropic_api_key",
    "gemini_api_key",
    "openai_api_key",
    "YT_CLIENT_ID",
    "YT_CLIENT_SECRET",
    "YT_REFRESH_TOKEN",
    "vidiq_mcp_oauth_tokens",
    "vidiq_mcp_client_info",
)


@click.group(name="secrets")
def secrets_group() -> None:
    """Manage API keys and tokens without ever printing their values."""


@secrets_group.command(name="set")
@click.argument("name")
@click.option(
    "--from-stdin",
    is_flag=True,
    default=False,
    help="Read the secret value from stdin instead of a hidden prompt.",
)
@click.option(
    "--force",
    is_flag=True,
    default=False,
    help="Save even if the value looks cut short (no prompt).",
)
def secrets_set(name: str, from_stdin: bool, force: bool) -> None:
    """Store a secret value under NAME (hidden prompt unless --from-stdin)."""
    from src.infrastructure.ai.registry import SECRET_KEY_FORMAT, key_looks_complete
    from src.infrastructure.secrets import get_secret_provider

    if from_stdin:
        value = sys.stdin.readline().rstrip("\n")
    else:
        value = click.prompt(f"Value for {name}", hide_input=True)
    if not value:
        click.echo("✗ Empty value refused", err=True)
        sys.exit(1)
    # Spec 018 (T22): chave cortada é o erro mais comum ao colar. Só avisa o tamanho, nunca o valor.
    if name in SECRET_KEY_FORMAT and not key_looks_complete(name, value) and not force:
        _, minimum = SECRET_KEY_FORMAT[name]
        click.echo(
            f"⚠ parece cortado: {len(value)} caracteres ({name} costuma ter {minimum} ou mais).",
            err=True,
        )
        if from_stdin:
            click.echo("✗ Recusado. Se tiver certeza, rode de novo com --force.", err=True)
            sys.exit(1)
        if not click.confirm("Salvar mesmo assim?", default=False):
            click.echo("Cancelado: nada foi salvo.", err=True)
            sys.exit(1)
    try:
        asyncio.run(get_secret_provider().set(name, value))
    except Exception as exc:
        click.echo(f"✗ Failed to store secret: {exc}", err=True)
        sys.exit(1)
    click.echo(f"✓ Stored '{name}' in the secret provider.")


@secrets_group.command(name="exists")
@click.argument("name")
def secrets_exists(name: str) -> None:
    """Print PRESENT or MISSING for NAME without revealing the value."""
    from src.infrastructure.secrets import get_secret_provider

    try:
        present = asyncio.run(get_secret_provider().exists(name))
    except Exception as exc:
        click.echo(f"✗ Failed to check secret: {exc}", err=True)
        sys.exit(1)
    click.echo(f"{name}: {'PRESENT' if present else 'MISSING'}")
    if not present:
        sys.exit(1)


@secrets_group.command(name="list")
def secrets_list() -> None:
    """Print PRESENT/MISSING for every known secret name (values never shown)."""
    from src.infrastructure.secrets import get_secret_provider

    provider = get_secret_provider()

    async def _check_all() -> list[tuple[str, bool]]:
        return [(name, await provider.exists(name)) for name in KNOWN_SECRET_NAMES]

    try:
        results = asyncio.run(_check_all())
    except Exception as exc:
        click.echo(f"✗ Failed to list secrets: {exc}", err=True)
        sys.exit(1)
    width = max(len(name) for name, _ in results)
    for name, present in results:
        click.echo(f"{name.ljust(width)}  {'PRESENT' if present else 'MISSING'}")


def register(cli: click.Group) -> None:
    cli.add_command(secrets_group)
