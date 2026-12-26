"""The channel profile: who the channel is, kept out of the code (spec 016).

One YAML file describes the creator's channel: name, community, host, platform,
default game, what the post-live flow publishes and how the live cover is made.
Lookup order:

1. ``CHANNEL_PROFILE`` (path to a YAML file), used by tests and advanced setups;
2. ``config/channel.yaml``, written by ``configurar`` and never versioned;
3. ``config/channel.example.yaml``, the versioned template.

The channel ID for write guards comes from ``YOUTUBE_EXPECTED_CHANNEL_ID`` first
and the profile second; there is no hidden fallback to someone else's channel.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

LOCAL_PATH = Path("config/channel.yaml")
EXAMPLE_PATH = Path("config/channel.example.yaml")
PLATFORMS = ("PC", "PS5", "PS4", "Xbox")
THUMBNAIL_MODES = ("prompt_epico", "imagem_propria", "fixa", "ia_automatica")
# Spec 018 (T16): optional cover styles. Absent (None) is the approved style, as before.
THUMBNAIL_STYLES = ("estudo_018",)


class ChannelProfileError(ValueError):
    """The channel profile is missing a value the requested operation needs."""


@dataclass(frozen=True)
class ChannelProfile:
    name: str
    community: str = ""
    host_name: str = ""
    handle: str = ""
    channel_id: str = ""
    platform: str = "PC"
    game: str = "Arma Reforger"
    timezone: str = "America/Sao_Paulo"
    post_live_formats: tuple[str, ...] | None = None
    shorts_per_live: int | None = None
    thumbnail_mode: str = "prompt_epico"
    thumbnail_own_image: str = ""
    thumbnail_fixed: str = ""
    thumbnail_style: str | None = None
    instagram: bool = False
    series: dict = field(default_factory=dict, compare=False)
    source: str = field(default="", compare=False)

    @property
    def signature(self) -> str:
        """``Name | Community`` as written in descriptions and captions."""
        return f"{self.name} | {self.community}" if self.community else self.name

    @property
    def signature_upper(self) -> str:
        """The signature as drawn on covers."""
        return self.signature.upper()

    @property
    def is_playstation(self) -> bool:
        return self.platform.upper().startswith("PS")

    def tokens(self) -> dict[str, str]:
        """Values for the ``<<marcador>>`` tokens of the versioned game profiles."""
        search = {"PS5": "PlayStation 5", "PS4": "PlayStation 4", "Xbox": "Xbox"}.get(
            self.platform, self.platform
        )
        return {
            "<<plataforma>>": self.platform,
            "<<plataforma_min>>": self.platform.casefold(),
            "<<plataforma_busca>>": search,
            "<<canal>>": self.name,
            "<<canal_maiusculo>>": self.name.upper(),
            "<<comunidade>>": self.community,
            "<<assinatura>>": self.signature,
        }


def fill_tokens(value, tokens: dict[str, str]):
    """Replace ``<<marcador>>`` tokens in every string of a YAML structure."""
    if isinstance(value, str):
        for token, text in tokens.items():
            value = value.replace(token, text)
        return value
    if isinstance(value, list):
        return [fill_tokens(item, tokens) for item in value]
    if isinstance(value, dict):
        return {key: fill_tokens(item, tokens) for key, item in value.items()}
    return value


def deep_merge(base: dict, override: dict) -> dict:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _path() -> Path:
    env = os.getenv("CHANNEL_PROFILE", "").strip()
    if env:
        return Path(env)
    return LOCAL_PATH if LOCAL_PATH.is_file() else EXAMPLE_PATH


def _parse(data: dict, source: str) -> ChannelProfile:
    channel = data.get("canal") or {}
    live = data.get("live") or {}
    post_live = data.get("pos_live") or {}
    thumb = data.get("thumbnail") or {}
    social = data.get("redes") or {}
    name = str(channel.get("nome") or "").strip()
    if not name:
        raise ChannelProfileError(f"{source}: preencha canal.nome.")
    platform = str(live.get("plataforma") or "PC").strip()
    if platform.upper() not in {item.upper() for item in PLATFORMS}:
        raise ChannelProfileError(
            f"{source}: live.plataforma deve ser um de {', '.join(PLATFORMS)}."
        )
    platform = next(item for item in PLATFORMS if item.upper() == platform.upper())
    mode = str(thumb.get("modo") or "prompt_epico").strip()
    if mode not in THUMBNAIL_MODES:
        raise ChannelProfileError(
            f"{source}: thumbnail.modo deve ser um de {', '.join(THUMBNAIL_MODES)}."
        )
    style = thumb.get("estilo")
    style = str(style).strip() if style not in (None, "") else None
    if style is not None and style not in THUMBNAIL_STYLES:
        raise ChannelProfileError(
            f"{source}: thumbnail.estilo deve ser um de {', '.join(THUMBNAIL_STYLES)}."
        )
    formats = post_live.get("formatos")
    per_live = post_live.get("shorts_por_live")
    series = data.get("series")
    return ChannelProfile(
        name=name,
        community=str(channel.get("comunidade") or "").strip(),
        host_name=str(channel.get("apresentador") or "").strip(),
        handle=str(channel.get("handle") or "").strip(),
        channel_id=str(channel.get("id") or "").strip(),
        platform=platform,
        game=str(live.get("jogo") or "Arma Reforger").strip(),
        timezone=str(live.get("fuso") or "America/Sao_Paulo").strip(),
        post_live_formats=tuple(formats) if formats else None,
        shorts_per_live=int(per_live) if per_live else None,
        thumbnail_mode=mode,
        thumbnail_own_image=str(thumb.get("imagem_propria") or "").strip(),
        thumbnail_fixed=str(thumb.get("capa_fixa") or "").strip(),
        thumbnail_style=style,
        instagram=bool(social.get("instagram", False)),
        series=series if isinstance(series, dict) else {},
        source=source,
    )


@lru_cache(maxsize=8)
def _load_cached(path: str, mtime: float) -> ChannelProfile:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return _parse(data, path)


def load_channel_profile() -> ChannelProfile:
    path = _path()
    if not path.is_file():
        raise ChannelProfileError(
            f"Perfil do canal não encontrado em {path}. Rode: python -m src.interfaces.cli.main configurar"
        )
    return _load_cached(str(path), path.stat().st_mtime)


def expected_channel_id() -> str:
    """The channel every remote write must target; fails loudly when unknown."""
    env = os.getenv("YOUTUBE_EXPECTED_CHANNEL_ID", "").strip()
    if env:
        return env
    profile = load_channel_profile()
    if profile.channel_id:
        return profile.channel_id
    raise ChannelProfileError(
        "Canal do YouTube ainda não configurado. Rode: python -m src.interfaces.cli.main configurar "
        "(ou defina YOUTUBE_EXPECTED_CHANNEL_ID no .env)."
    )
