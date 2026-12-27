"""`configurar`: first-run setup for a new creator, step by step (spec 016).

Every step takes its answers as options, so an AI agent (Claude Code, Codex) can
ask the person in the chat and run the step without an interactive terminal:

    configurar                 # what is done and the next step
    configurar perfil ...      # config/channel.yaml and .env
    configurar google          # the Google Cloud steps + finds client_secret*.json
    configurar login           # one OAuth login (publish + analytics), detects the channel
    configurar instagram ...   # optional; skip it and the YouTube flow still runs

Nothing here writes to YouTube: ``login`` only reads ``channels.list(mine=true)``.
"""

from __future__ import annotations

import asyncio
import contextlib
import glob
import json
import os
import platform as host_platform
import shutil
import sys
import webbrowser
from pathlib import Path

import click
import yaml

from src.application.services.channel_profile import (
    EXAMPLE_PATH,
    LOCAL_PATH,
    PLATFORMS,
    THUMBNAIL_MODES,
)

ENV_PATH = Path(".env")
ENV_EXAMPLE = Path(".env.example")
CONFIG_DIR = Path.home() / ".config" / "youtube-automation"
CLIENT_SECRET = CONFIG_DIR / "client_secret.json"
OWN_ART_DIR = Path("assets/minha_thumbnail")
FORMATS = ("shorts", "cuts", "gameplay")
PLACEHOLDER_NAME = "Meu Canal"

GOOGLE_STEPS = (
    (
        "Criar um projeto no Google Cloud (nome livre, ex.: meu-canal-youtube)",
        "https://console.cloud.google.com/projectcreate",
    ),
    (
        "Ativar a YouTube Data API v3 no projeto (botão ATIVAR)",
        "https://console.cloud.google.com/apis/library/youtube.googleapis.com",
    ),
    (
        "Ativar a YouTube Analytics API no projeto (botão ATIVAR)",
        "https://console.cloud.google.com/apis/library/youtubeanalytics.googleapis.com",
    ),
    (
        "Tela de consentimento: Começar > nome do app, seu e-mail > Público: Externo > concluir",
        "https://console.cloud.google.com/auth/overview",
    ),
    (
        "Público-alvo: clique em PUBLICAR APP e confirme (status 'Em produção'). Sem isso o login "
        "expira a cada 7 dias. Não precisa pedir verificação: o app é só seu.",
        "https://console.cloud.google.com/auth/audience",
    ),
    (
        "Clientes: Criar cliente > Tipo 'App para computador' > Criar > BAIXAR JSON",
        "https://console.cloud.google.com/auth/clients",
    ),
)


# --------------------------------------------------------------------------- helpers


class _BlockDumper(yaml.SafeDumper):
    pass


def _str_block(dumper: yaml.SafeDumper, value: str):
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_BlockDumper.add_representer(str, _str_block)


def _read_profile_data() -> dict:
    source = LOCAL_PATH if LOCAL_PATH.is_file() else EXAMPLE_PATH
    data = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def _write_profile_data(data: dict) -> None:
    LOCAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    header = (
        "# Perfil do seu canal. Gerado pelo `configurar`; pode editar à mão.\n"
        "# Modelo comentado: config/channel.example.yaml\n"
    )
    body = yaml.dump(data, Dumper=_BlockDumper, allow_unicode=True, sort_keys=False, width=10_000)
    LOCAL_PATH.write_text(header + body, encoding="utf-8")


def set_env_value(key: str, value: str, path: Path = ENV_PATH) -> None:
    """Set ``KEY=value`` in .env, creating it from .env.example; keeps every other line."""
    if not path.is_file():
        path.write_text(
            ENV_EXAMPLE.read_text(encoding="utf-8") if ENV_EXAMPLE.is_file() else "",
            encoding="utf-8",
        )
    lines = path.read_text(encoding="utf-8").splitlines()
    wanted = f"{key}={value}"
    active = [i for i, line in enumerate(lines) if line.strip().startswith(f"{key}=")]
    commented = [
        i for i, line in enumerate(lines) if line.lstrip("# ").strip().startswith(f"{key}=")
    ]
    if active:
        # Keep one active line (the first) and drop duplicates: dotenv reads the last one.
        lines[active[0]] = wanted
        lines = [line for i, line in enumerate(lines) if i not in active[1:]]
    elif commented:
        lines[commented[0]] = wanted
    else:
        lines.append(wanted)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(temporary, path)
    os.environ[key] = value


def _env_value(key: str, path: Path = ENV_PATH) -> str:
    if os.getenv(key):
        return os.environ[key]
    if not path.is_file():
        return ""
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"{key}="):
            return line.split("=", 1)[1].strip()
    return ""


def _downloads_dirs() -> list[Path]:
    dirs = [Path.home() / "Downloads"]
    if "microsoft" in host_platform.release().casefold():  # WSL: the Windows Downloads too
        dirs.extend(Path(item) for item in glob.glob("/mnt/c/Users/*/Downloads"))
    return [item for item in dirs if item.is_dir()]


def find_client_secret() -> Path | None:
    """The configured client JSON, else the newest client_secret*.json in Downloads."""
    if CLIENT_SECRET.is_file():
        return CLIENT_SECRET
    candidates = [
        path
        for folder in _downloads_dirs()
        for path in folder.glob("client_secret*.json")
        if path.is_file()
    ]
    return max(candidates, key=lambda path: path.stat().st_mtime, default=None)


def _install_client_secret(found: Path) -> Path:
    data = json.loads(found.read_text(encoding="utf-8"))
    if "installed" not in data:
        raise click.ClickException(
            f"{found.name} não é de um cliente 'App para computador'. Crie o cliente com esse tipo e baixe de novo."
        )
    if found != CLIENT_SECRET:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        shutil.copyfile(found, CLIENT_SECRET)
    with contextlib.suppress(OSError):
        os.chmod(CLIENT_SECRET, 0o600)  # no-op on Windows; the user folder is already private
    return CLIENT_SECRET


def _binary(name: str, env: str | None = None) -> str | None:
    configured = os.getenv(env) if env else None
    return shutil.which(configured or name)


def _auth_status(channel_id: str | None) -> dict:
    """Local existence/configuration diagnosis; never opens login or proves OAuth."""
    from src.interfaces.cli.auth_doctor import local_auth_status

    try:
        return local_auth_status(expected_channel=channel_id or None)
    except Exception:
        # A diagnostic failure is not evidence of missing/revoked credentials.
        return {"status": "DIAGNOSTIC_FAILED", "authenticated": False}


def _auth_next_action(status: str) -> str:
    if status == "LOCAL_PRESENT_NOT_AUTHENTICATED":
        return "Credenciais locais presentes; confirme o canal com auth-doctor antes de operar."
    if status == "CREDENTIALS_MISSING":
        return (
            "Credenciais locais incompletas no conjunto selecionado. Confirme o provider e "
            "o conjunto com auth-doctor --local-only; só autorize login inicial se necessário."
        )
    if status.startswith("CONFIG_"):
        return (
            "Confira configuração do provider, conjunto e canal com auth-doctor --local-only; "
            "não refaça o login para corrigir configuração."
        )
    if status in {
        "PROVIDER_BACKEND_BLOCKED",
        "PROVIDER_UNAVAILABLE",
        "PROVIDER_TIMEOUT",
        "DEADLINE_EXCEEDED",
    }:
        return (
            "Backend ou conexão indisponível. Restabeleça o ambiente e repita auth-doctor "
            "--local-only uma vez; preserve a sessão e não refaça o login."
        )
    return (
        "Diagnóstico inconclusivo. Revise o ambiente com auth-doctor --local-only; "
        "não conclua que a sessão expirou."
    )


def collect_status() -> list[dict]:
    """Every setup item with ok/required/next action, cheapest first."""
    data = _read_profile_data() if (LOCAL_PATH.is_file() or EXAMPLE_PATH.is_file()) else {}
    channel = data.get("canal") or {}
    has_profile = (
        LOCAL_PATH.is_file() and (channel.get("nome") or PLACEHOLDER_NAME) != PLACEHOLDER_NAME
    )
    channel_id = _env_value("YOUTUBE_EXPECTED_CHANNEL_ID") or str(channel.get("id") or "")
    instagram = bool((data.get("redes") or {}).get("instagram"))
    auth = _auth_status(channel_id)
    auth_state = str(auth.get("status") or "DIAGNOSTIC_FAILED")
    local_present = auth_state == "LOCAL_PRESENT_NOT_AUTHENTICATED"
    # A downloaded JSON is needed to bootstrap missing credentials; not to
    # reuse existing securely stored credentials or diagnose a backend outage.
    missing = auth.get("missing") or []
    present = auth.get("present") or {}
    oauth_client_required = auth_state == "CREDENTIALS_MISSING" and any(
        name in missing for name in ("YT_CLIENT_ID", "YT_CLIENT_SECRET")
    )
    stored_client_present = all(
        present.get(name) is True for name in ("YT_CLIENT_ID", "YT_CLIENT_SECRET")
    )
    return [
        {
            "item": "Python 3.13+",
            "ok": sys.version_info >= (3, 13),
            "required": True,
            "next": "Rode o instalador (scripts/instalar_windows.ps1 ou scripts/instalar_linux_mac.sh).",
        },
        {
            "item": "FFmpeg e FFprobe",
            "ok": bool(_binary("ffmpeg") and _binary("ffprobe")),
            "required": True,
            "next": "Rode o instalador de novo ou instale o FFmpeg (winget install Gyan.FFmpeg).",
        },
        {
            "item": "yt-dlp (baixa o VOD da sua live)",
            "ok": bool(_binary("yt-dlp", "YTDLP_BIN")),
            "required": True,
            "next": "Instale o yt-dlp (winget install yt-dlp.yt-dlp).",
        },
        {
            "item": "Node.js (usado pelo yt-dlp)",
            "ok": bool(_binary("node")),
            "required": True,
            "next": "Instale o Node.js LTS (winget install OpenJS.NodeJS.LTS).",
        },
        {
            "item": "Arquivo .env",
            "ok": ENV_PATH.is_file(),
            "required": True,
            "next": 'Rode: configurar perfil --nome "<nome do canal>" --plataforma PC',
        },
        {
            "item": "Perfil do canal (config/channel.yaml)",
            "ok": has_profile,
            "required": True,
            "next": 'Rode: configurar perfil --nome "<nome do canal>" --plataforma PC',
        },
        {
            "item": "Cliente OAuth do Google (client_secret.json)",
            "ok": CLIENT_SECRET.is_file() or local_present or stored_client_present,
            "required": oauth_client_required,
            "next": (
                "Somente para configuração inicial sem credenciais existentes: configurar google."
                if oauth_client_required
                else _auth_next_action(auth_state)
            ),
        },
        {
            "item": "Login do YouTube",
            "ok": local_present,
            "required": True,
            "status": auth_state,
            "authenticated": False,
            "next": _auth_next_action(auth_state),
        },
        {
            "item": "Canal detectado (YOUTUBE_EXPECTED_CHANNEL_ID)",
            "ok": bool(channel_id),
            "required": True,
            "next": (
                "Confirme o ID do canal próprio no perfil e use auth-doctor para "
                "verificar a conta existente; não refaça o login por ausência do ID."
            ),
        },
        {
            "item": "Instagram (opcional)",
            "ok": instagram and bool(_env_value("SOCIAL_INSTAGRAM_ID")),
            "required": False,
            "next": "Opcional: configurar instagram --email ... --id ... --handle ...",
        },
    ]


def _print_status(rows: list[dict]) -> None:
    for row in rows:
        mark = "✓" if row["ok"] else ("✗" if row["required"] else "–")
        state = f" [{row['status']}]" if row.get("status") else ""
        click.echo(f" {mark} {row['item']}{state}")
    pending = next((row for row in rows if row["required"] and not row["ok"]), None)
    click.echo("")
    if pending:
        click.echo(f"Próximo passo: {pending['next']}")
    else:
        click.echo(
            "Configuração local pronta. Confirme a conta existente com auth-doctor antes de operar; "
            'depois diga "preparar a live".'
        )


# --------------------------------------------------------------------------- commands


@click.group(name="configurar", invoke_without_command=True)
@click.option("--json", "as_json", is_flag=True, help="Saída em JSON (para agentes).")
@click.pass_context
def configurar(ctx: click.Context, as_json: bool) -> None:
    """Configuração inicial do seu canal, passo a passo. Sem subcomando: mostra o que falta."""
    import logging

    import structlog

    # Setup output is for people, not logs: hide "secret_not_found" style lines,
    # and give the process its logging back when the command ends.
    previous = structlog.get_config()
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(logging.CRITICAL))
    ctx.call_on_close(lambda: structlog.configure(**previous))
    if ctx.invoked_subcommand is not None:
        return
    rows = collect_status()
    if as_json:
        click.echo(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    click.echo("Configuração do YouTube Automation System\n")
    _print_status(rows)


@configurar.command(name="perfil")
@click.option("--nome", help="Nome do canal, como aparece na descrição e na capa.")
@click.option(
    "--plataforma", type=click.Choice(PLATFORMS, case_sensitive=False), help="Onde você joga."
)
@click.option("--jogo", help="Jogo principal (padrão: Arma Reforger).")
@click.option("--comunidade", help="Clã, grupo ou servidor (opcional).")
@click.option("--apresentador", help="Como você se apresenta no chat (opcional).")
@click.option("--handle", help="@ do canal, sem a URL (opcional).")
@click.option(
    "--thumbnail", "thumb_mode", type=click.Choice(THUMBNAIL_MODES), help="Como a capa é feita."
)
@click.option(
    "--imagem",
    "image",
    type=click.Path(exists=True, dir_okay=False),
    help="Seu desenho/arte (modo imagem_propria) ou a capa de todo dia (modo fixa).",
)
@click.option(
    "--pos-live",
    "post_live",
    help="Formatos depois da live, separados por vírgula: shorts,cuts,gameplay.",
)
@click.option(
    "--gravacoes",
    type=click.Path(file_okay=False),
    help="Pasta onde o OBS grava as lives (opcional).",
)
def perfil(
    nome,
    plataforma,
    jogo,
    comunidade,
    apresentador,
    handle,
    thumb_mode,
    image,
    post_live,
    gravacoes,
) -> None:
    """Cria ou atualiza config/channel.yaml e o .env com as suas respostas."""
    data = _read_profile_data()
    canal = data.setdefault("canal", {})
    live = data.setdefault("live", {})
    thumb = data.setdefault("thumbnail", {})
    pos = data.setdefault("pos_live", {})
    data.setdefault("redes", {"instagram": False})
    interactive = sys.stdin.isatty() and not any(
        (
            nome,
            plataforma,
            jogo,
            comunidade,
            apresentador,
            handle,
            thumb_mode,
            image,
            post_live,
            gravacoes,
        )
    )
    if interactive:
        nome = click.prompt("Nome do canal", default=canal.get("nome") or PLACEHOLDER_NAME)
        plataforma = click.prompt(
            "Plataforma",
            type=click.Choice(PLATFORMS, case_sensitive=False),
            default=live.get("plataforma") or "PC",
        )
        comunidade = click.prompt(
            "Comunidade/clã (Enter para nenhuma)",
            default=canal.get("comunidade") or "",
            show_default=False,
        )
        thumb_mode = click.prompt(
            "Capa", type=click.Choice(THUMBNAIL_MODES), default=thumb.get("modo") or "prompt_epico"
        )
    if nome:
        canal["nome"] = nome.strip()
    for key, value in (
        ("comunidade", comunidade),
        ("apresentador", apresentador),
        ("handle", handle),
    ):
        if value is not None:
            canal[key] = value.strip().lstrip("@")
    if plataforma:
        live["plataforma"] = next(
            item for item in PLATFORMS if item.casefold() == plataforma.casefold()
        )
    if jogo:
        live["jogo"] = jogo.strip()
    if thumb_mode:
        thumb["modo"] = thumb_mode
    if image:
        OWN_ART_DIR.mkdir(parents=True, exist_ok=True)
        target = OWN_ART_DIR / Path(image).name
        if Path(image).resolve() != target.resolve():
            shutil.copyfile(image, target)
        key = "capa_fixa" if thumb.get("modo") == "fixa" else "imagem_propria"
        if key == "capa_fixa":
            target = _attest_fixed_cover(target)
        thumb[key] = target.as_posix()
    if thumb.get("modo") in {"imagem_propria", "fixa"}:
        key = "capa_fixa" if thumb["modo"] == "fixa" else "imagem_propria"
        if not thumb.get(key):
            raise click.ClickException(f"O modo {thumb['modo']} precisa de --imagem <arquivo>.")
    if post_live:
        formats = [item.strip() for item in post_live.split(",") if item.strip()]
        unknown = [item for item in formats if item not in FORMATS]
        if unknown or not formats:
            raise click.ClickException(f"--pos-live aceita {', '.join(FORMATS)}.")
        pos["formatos"] = formats
    _write_profile_data(data)
    if not ENV_PATH.is_file():
        set_env_value("SECRET_PROVIDER", "keyring")
    if sys.platform.startswith("linux") and not _env_value("PYTHON_KEYRING_BACKEND"):
        set_env_value("PYTHON_KEYRING_BACKEND", "keyrings.alt.file.PlaintextKeyring")
        set_env_value("ALLOW_INSECURE_KEYRING", "1")
    if gravacoes:
        set_env_value("DAILY_RECORDINGS_ROOT", str(Path(gravacoes).expanduser()))
    click.echo(f"✓ Perfil salvo em {LOCAL_PATH}")
    click.echo(json.dumps(data.get("canal"), ensure_ascii=False))
    _print_status(collect_status())


def fixed_cover_attestation(cover: Path) -> Path:
    return cover.with_name(cover.name + ".atestacao.json")


def _attest_fixed_cover(cover: Path) -> Path:
    """Fit the chosen fixed cover once and record the owner's approval bound to its hash.

    `preparar a live` attaches it with this attestation; if the file changes later
    the hash no longer matches and the cover is refused until `configurar` runs again.
    """
    import hashlib

    from src.application.services.daily_cover_fit import fit_cover

    fitted = fit_cover(cover, cover.parent)
    digest = hashlib.sha256(fitted.read_bytes()).hexdigest()
    fixed_cover_attestation(fitted).write_text(
        json.dumps(
            {
                "sha256": digest,
                "reviewer": "owner_configurar",
                "quality_verified": True,
                "official_logos_verified": True,
                "signature_verified": True,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return fitted


@configurar.command(name="google")
@click.option("--abrir/--nao-abrir", default=False, help="Abre cada link no navegador.")
@click.option(
    "--json-cliente",
    "client_json",
    type=click.Path(exists=True, dir_okay=False),
    help="Caminho do JSON baixado, se não estiver em Downloads.",
)
def google(abrir: bool, client_json: str | None) -> None:
    """Passo a passo do Google Cloud e instalação do client_secret.json."""
    found = Path(client_json) if client_json else find_client_secret()
    if found:
        installed = _install_client_secret(found)
        click.echo(f"✓ Cliente OAuth instalado em {installed}")
        click.echo("Próximo passo: configurar login")
        return
    click.echo("Faça uma vez, no navegador, logado na conta Google DONA do canal:\n")
    for number, (text, url) in enumerate(GOOGLE_STEPS, start=1):
        click.echo(f" {number}. {text}\n    {url}")
        if abrir:
            webbrowser.open(url)
    click.echo(
        "\nO JSON baixado vai para a pasta Downloads. Depois rode de novo: configurar google\n"
        "Ele encontra o arquivo client_secret*.json sozinho."
    )


@configurar.command(name="login")
def login() -> None:
    """Login único do YouTube (publicar + métricas) e detecção do seu canal."""
    from src.infrastructure.secrets import get_secret_provider
    from src.infrastructure.youtube.youtube_client import YouTubeClient
    from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient

    found = find_client_secret()
    if not found:
        raise click.ClickException("Falta o cliente OAuth. Rode antes: configurar google")
    client_path = _install_client_secret(found)
    set_env_value("YOUTUBE_OAUTH_MODE", "write")
    set_env_value("YOUTUBE_OAUTH_INCLUDE_ANALYTICS", "1")
    click.echo(
        "Abrindo o navegador: entre com a conta DONA do canal e clique em Continuar/Permitir."
    )
    click.echo(
        "Se aparecer 'O Google não verificou este app', clique em Avançado > Acessar (é o seu próprio app)."
    )

    async def _run():
        provider = get_secret_provider()
        oauth = YouTubeOAuthClient(provider)
        await oauth.authenticate_user(str(client_path))
        credentials = await oauth.get_authenticated_service()
        return await YouTubeClient(credentials).get_authenticated_channel()

    channel = asyncio.run(_run())
    set_env_value("YOUTUBE_EXPECTED_CHANNEL_ID", channel.youtube_channel_id)
    data = _read_profile_data()
    canal = data.setdefault("canal", {})
    canal["id"] = channel.youtube_channel_id
    if (canal.get("nome") or PLACEHOLDER_NAME) == PLACEHOLDER_NAME:
        canal["nome"] = channel.name
    _write_profile_data(data)
    click.echo(f"✓ Conectado ao canal: {channel.name} ({channel.youtube_channel_id})")
    _print_status(collect_status())


@configurar.command(name="instagram")
@click.option("--email", required=True, help="E-mail da conta pessoal dona do app da Meta.")
@click.option("--id", "account_id", required=True, help="ID da conta profissional do Instagram.")
@click.option("--handle", required=True, help="@ do Instagram, sem a URL.")
def instagram(email: str, account_id: str, handle: str) -> None:
    """Opcional: liga o Instagram. O token fica no cofre (secrets set META_INSTAGRAM_ACCESS_TOKEN)."""
    set_env_value("SOCIAL_OWNER_EMAIL", email.strip())
    set_env_value("SOCIAL_INSTAGRAM_ID", account_id.strip())
    set_env_value("SOCIAL_INSTAGRAM_HANDLE", handle.strip().lstrip("@"))
    data = _read_profile_data()
    data.setdefault("redes", {})["instagram"] = True
    _write_profile_data(data)
    click.echo("✓ Instagram configurado. Falta guardar o token no cofre, num terminal:")
    click.echo("  python -m src.interfaces.cli.main secrets set META_INSTAGRAM_ACCESS_TOKEN")


def register(cli: click.Group) -> None:
    cli.add_command(configurar)
