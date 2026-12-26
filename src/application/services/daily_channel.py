"""Owner orders `preparar o canal` (local) and `aplicar o canal` (remote write).

Scope: channel keywords, description and default language only (spec 007 T18).
Country, trailer, banner and channel sections are out of scope.

Preparing reads the channel and writes a SHA-256 addressed package under
``storage/channel_branding``; it never calls a write endpoint. Applying registers
the exact order in the OrderLedger, snapshots the complete brandingSettings, and
writes through ``PublicationGateway`` (readback of all three fields, rollback).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from src.application.services.authority.order_ledger import OrderLedger
from src.application.services.publication.publication_gateway import (
    PublicationGateway,
    _readback_field_matches,
)
from src.domain.value_objects.channel_keywords import (
    DESCRIPTION_LIMIT,
    KEYWORD_LIMIT,
    format_keywords,
)
from src.domain.value_objects.owner_order import OwnerOrder
from src.domain.value_objects.publication_intent import PublicationIntent
from src.infrastructure.youtube.remote_write_api import YouTubeRemoteWriteApi

DEFAULT_PROFILE = (
    Path(__file__).resolve().parents[3] / "config" / "knowledge" / "channel_profile.yaml"
)
FIELDS = ("keywords", "description", "default_language")
READBACK_ATTEMPTS = 12  # channel reads lag after a write; see PublicationGateway._channel_verdict


class ChannelBrandingError(ValueError):
    """A local refusal; the message is meant for the owner (pt-BR)."""


def load_channel_profile(path: Path | None = None) -> dict[str, Any]:
    raw = yaml.safe_load(Path(path or DEFAULT_PROFILE).read_text(encoding="utf-8"))
    return _validated(raw)


def _validated(profile: Any) -> dict[str, Any]:
    if not isinstance(profile, dict):
        raise ChannelBrandingError("O perfil do canal precisa ser um mapa YAML.")
    keywords = profile.get("keywords")
    if (
        not isinstance(keywords, list)
        or not keywords
        or not all(isinstance(term, str) and term.strip() for term in keywords)
    ):
        raise ChannelBrandingError("`keywords` precisa ser uma lista não vazia de textos.")
    if len({term.casefold() for term in keywords}) != len(keywords):
        raise ChannelBrandingError("`keywords` tem termos repetidos.")
    description = profile.get("description")
    if not isinstance(description, str) or not description.strip():
        raise ChannelBrandingError("`description` é obrigatória.")
    if len(description) > DESCRIPTION_LIMIT:
        raise ChannelBrandingError(
            f"A descrição tem {len(description)} caracteres; o limite é {DESCRIPTION_LIMIT}."
        )
    language = profile.get("default_language")
    if not isinstance(language, str) or not language.strip():
        raise ChannelBrandingError("`default_language` é obrigatório.")
    try:
        format_keywords(keywords)
    except ValueError as exc:
        raise ChannelBrandingError(f"Palavras-chave inválidas: {exc}.") from exc
    return {"keywords": list(keywords), "description": description, "default_language": language}


def _state(source: dict) -> dict[str, Any]:
    return {
        "keywords": list(source.get("keywords") or []),
        "description": source.get("description") or "",
        "default_language": source.get("default_language"),
    }


def _same(left: dict, right: dict) -> bool:
    return all(_readback_field_matches(left.get(name), right.get(name)) for name in FIELDS)


def branding_state_sha256(current: dict) -> str:
    """Digest of the complete brandingSettings read from the channel (all sub-fields)."""
    canonical = json.dumps(
        {
            "channel_id": current.get("channel_id"),
            "branding_settings": current.get("branding_settings"),
        },
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        temporary.write_bytes(data)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def prepare_channel_package(
    *, channel_id: str, current: dict, profile: dict, directory: Path
) -> dict[str, Any]:
    """Build and store the package; `SEM_MUDANCAS` (and no file) when nothing differs."""
    wanted = _validated(profile)
    before = _state(current)
    if _same(before, wanted):
        return {"status": "SEM_MUDANCAS", "channel_id": channel_id, "before": before}
    diff = {
        name: {"before": before[name], "after": wanted[name]}
        for name in FIELDS
        if not _readback_field_matches(before[name], wanted[name])
    }
    package = {
        "kind": "channel_branding",
        "channel_id": channel_id,
        "report": {"status": "READY_FOR_REVIEW"},
        "source": "config/knowledge/channel_profile.yaml",
        "scope": list(FIELDS),
        "rollback_restores": list(FIELDS),
        "before": before,
        "before_sha256": branding_state_sha256(current),
        "after": wanted,
        "diff": diff,
        "checks": {
            "keywords_format": "ok",
            "keywords_chars": len(format_keywords(wanted["keywords"])),
            "keywords_limit": KEYWORD_LIMIT,
            "description_chars": len(wanted["description"]),
            "description_limit": DESCRIPTION_LIMIT,
        },
    }
    body = json.dumps(package, sort_keys=True, ensure_ascii=False, indent=2).encode("utf-8")
    digest = hashlib.sha256(body).hexdigest()
    path = Path(directory) / f"channel_branding-{digest}.json"
    if path.exists():
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ChannelBrandingError("O pacote existente foi alterado.")
    else:
        _write_atomic(path, body)
    return {
        "status": "READY_FOR_REVIEW",
        "channel_id": channel_id,
        "package_path": str(path),
        "package_sha256": digest,
        "before": before,
        "after": wanted,
        "diff": diff,
        "checks": package["checks"],
    }


@dataclass
class DailyChannel:
    storage: Path
    channel_id: str
    client_factory: Callable[[], Any]
    ledger: OrderLedger = field(default_factory=OrderLedger)
    profile: dict | None = None

    @property
    def directory(self) -> Path:
        return Path(self.storage) / "channel_branding"

    def _authenticated_client(self):
        client = self.client_factory()
        own = asyncio.run(client.get_authenticated_channel())
        if own.youtube_channel_id != self.channel_id:
            raise ChannelBrandingError("A conta conectada pertence a outro canal.")
        return client

    def prepare(self) -> dict[str, Any]:
        """Read-only on the channel; writes only the local package and pointer."""
        profile = self.profile if self.profile is not None else load_channel_profile()
        client = self._authenticated_client()
        current = asyncio.run(client.get_channel_branding())
        if current.get("channel_id") != self.channel_id:
            raise ChannelBrandingError("O canal lido não é o canal configurado.")
        result = prepare_channel_package(
            channel_id=self.channel_id, current=current, profile=profile, directory=self.directory
        )
        if result["status"] == "READY_FOR_REVIEW":
            pointer = {
                "package_path": result["package_path"],
                "package_sha256": result["package_sha256"],
            }
            _write_atomic(
                self.directory / "latest.json",
                json.dumps(pointer, indent=2, sort_keys=True).encode("utf-8"),
            )
        return result

    def _prepared_package(self) -> tuple[Path, dict[str, Any], str]:
        pointer_path = self.directory / "latest.json"
        if not pointer_path.is_file():
            raise ChannelBrandingError("Não há pacote do canal. Rode `preparar o canal` antes.")
        try:
            pointer = json.loads(pointer_path.read_text(encoding="utf-8"))
            path = Path(pointer["package_path"]).resolve(strict=True)
            raw = path.read_bytes()
            package = json.loads(raw)
        except (OSError, KeyError, ValueError) as exc:
            raise ChannelBrandingError(
                "O pacote do canal está ilegível ou ausente. Rode `preparar o canal` de novo."
            ) from exc
        digest = hashlib.sha256(raw).hexdigest()
        if digest != pointer.get("package_sha256"):
            raise ChannelBrandingError(
                "O pacote do canal mudou depois de preparado. Rode `preparar o canal` de novo."
            )
        if (
            package.get("kind") != "channel_branding"
            or package.get("channel_id") != self.channel_id
            or package.get("report", {}).get("status") != "READY_FOR_REVIEW"
        ):
            raise ChannelBrandingError("O pacote preparado não é do canal configurado.")
        return path, package, digest

    def _register(self, path: Path, digest: str) -> str:
        # Reuse an equivalent unexpired order after a restart instead of minting a second one.
        for order_path in sorted(self.ledger.root.glob("*.json")):
            try:
                existing = json.loads(order_path.read_text(encoding="utf-8"))
                expires = datetime.fromisoformat(existing["expires_at"])
            except (OSError, KeyError, ValueError):
                continue
            if (
                existing.get("channel_id") == self.channel_id
                and existing.get("target") == self.channel_id
                and existing.get("operations") == ["channel_branding"]
                and existing.get("payload_sha256") == digest
                and existing.get("finalized_at") is None
                and expires > datetime.now(UTC)
            ):
                return str(existing["order_id"])
        order = OwnerOrder(
            channel_id=self.channel_id,
            target=self.channel_id,
            operations=frozenset({"channel_branding"}),
            selection_policy="all_strong",
            schedule_slots=(),
            cost_policy="standard",
            algorithm_versions={"daily_channel": "1"},
            issued_at=datetime.now(UTC),
        )
        order_id = f"channel-branding-{digest[:12]}-{secrets.token_hex(6)}"
        self.ledger.register(order_id, order, package_path=str(path), payload_sha256=digest)
        return order_id

    def apply(self) -> dict[str, Any]:
        path, package, digest = self._prepared_package()
        client = self._authenticated_client()
        api = YouTubeRemoteWriteApi(
            client, self.channel_id, self.directory / "remote_attestations.json"
        )
        current = api.get_channel_branding()
        if current.get("channel_id") != self.channel_id:
            raise ChannelBrandingError("O canal lido não é o canal configurado.")
        wanted = package["after"]
        base = {"channel_id": self.channel_id, "package": str(path), "package_sha256": digest}
        if _same(_state(current), wanted):
            return {
                **base,
                "status": "VERIFIED",
                "idempotent": True,
                "readback_matches": True,
                "after": _state(current),
            }
        if branding_state_sha256(current) != package["before_sha256"]:
            raise ChannelBrandingError(
                "O canal mudou desde a preparação. Rode `preparar o canal` de novo e revise o antes e depois."
            )
        order_id = self._register(path, digest)
        record, _raw = self.ledger.load_package(order_id)
        snapshot = self.directory / "snapshots" / f"{order_id}-{self.channel_id}.json"
        snapshot_bytes = json.dumps(current, indent=2, sort_keys=True, ensure_ascii=False).encode(
            "utf-8"
        )
        if snapshot.exists():
            try:
                same_snapshot = json.loads(snapshot.read_text(encoding="utf-8")) == current
            except (OSError, ValueError):
                same_snapshot = False
            if not same_snapshot:
                raise ChannelBrandingError(
                    "Já existe um snapshot desta ordem com conteúdo diferente do canal atual. "
                    "Rode `preparar o canal` de novo."
                )
        else:
            _write_atomic(snapshot, snapshot_bytes)
        auth = self.ledger.authorization_for(order_id)
        gateway = PublicationGateway(
            api,
            self.channel_id,
            order_ledger=self.ledger,
            processing_poll_limit=1,
            receipt_root=Path(self.storage) / "publication" / "receipts",
        )
        gateway.metadata_verify_attempts = READBACK_ATTEMPTS
        gateway.channel_verify_attempts = READBACK_ATTEMPTS
        intent = PublicationIntent(
            record["owner_order_hash"],
            self.channel_id,
            self.channel_id,
            self.channel_id,
            "update_channel_branding",
            (digest,),
            metadata_payload={name: wanted[name] for name in FIELDS},
            order_id=order_id,
        )
        receipt = gateway.apply(intent, authorization=auth)
        result = {
            **base,
            "order_id": order_id,
            "snapshot": str(snapshot),
            "before": package["before"],
        }
        if receipt.processing_status == "pending":
            return {
                **result,
                "status": "PENDING",
                "reason": "NOT_VISIBLE_YET",
                "readback_matches": False,
                "rollback": "não necessário",
                "message": "A escrita foi enviada, mas o canal ainda mostra o estado anterior. "
                "Rode `preparar o canal` daqui a alguns minutos: se disser SEM_MUDANCAS, está aplicado.",
            }
        if not receipt.readback_matches:
            return {
                **result,
                "status": "PENDING",
                "reason": "REMOTE_BRANDING_MISMATCH",
                "readback_matches": False,
                "rollback": "confirmado",
            }
        after = _state(api.get_channel_branding())
        if not _same(after, wanted):
            return {
                **result,
                "status": "PENDING",
                "reason": "REMOTE_BRANDING_MISMATCH",
                "readback_matches": False,
                "after": after,
            }
        self.ledger.finalize(order_id)
        return {**result, "status": "VERIFIED", "readback_matches": True, "after": after}


def storage_root() -> Path:
    return Path(os.getenv("STORAGE_PATH", "storage")).resolve()
