"""Auditoria das capas dos vídeos do canal (spec 017, T2.1).

Serviço puro: não faz rede. A busca dos vídeos e o download das capas entram
por injeção (``fetch_cover``) e o juiz de estilo também (``judge``).

Guarda ``storage/channel_inventory/covers.json`` (formato em
``specs/017-melhoria-continua/data-model.md``).
"""

from __future__ import annotations

import hashlib
import io
import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PIL import Image

from src.application.services.learning.ledger_store import write_json_atomic
from src.infrastructure.imaging.metrics import dhash, hash_distance

COVER_STYLES = ("spec014", "manual_out30", "molde_spec002", "quadro_automatico", "desconhecido")
STYLE_VERSION = "spec014"
COVERS_VERSION = 1

HASH_SIZE = 16  # dhash(hash_size=16) gera 16 * 16 = 256 bits
HASH_BITS = HASH_SIZE * HASH_SIZE
HASH_NEAR_MAX = HASH_BITS * 0.10  # "pequena" = até 10% do tamanho do hash
JUDGE_CONFIDENCE = 0.7
HASH_CONFIDENCE = 0.6

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_PATH = _PROJECT_ROOT / "storage" / "channel_inventory" / "covers.json"
DEFAULT_APPROVED_DIR = _PROJECT_ROOT / "assets" / "thumbnail_references" / "approved"


def _default_clock() -> datetime:
    return datetime.now(UTC)


def _hash_hex(value: int) -> str:
    return f"{value:0{HASH_BITS // 4}x}"


def _decode_hash(image_bytes: bytes) -> int | None:
    """dhash da imagem, ou None quando os bytes não são uma imagem legível."""
    try:
        with Image.open(io.BytesIO(image_bytes)) as image:
            return dhash(image, hash_size=HASH_SIZE)
    except (OSError, ValueError, SyntaxError):
        return None


class CoverAudit:
    def __init__(
        self,
        *,
        path: Path | None = None,
        approved_dir: Path | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._path = Path(path) if path is not None else DEFAULT_PATH
        self._approved_dir = (
            Path(approved_dir) if approved_dir is not None else DEFAULT_APPROVED_DIR
        )
        self._clock = clock or _default_clock
        self._approved: list[str] | None = None

    # --- persistência -------------------------------------------------------

    def _now_iso(self) -> str:
        return self._clock().isoformat()

    def _empty(self) -> dict[str, Any]:
        return {"version": COVERS_VERSION, "audited_at": None, "videos": {}}

    def load(self) -> dict[str, Any]:
        """Lê covers.json. Arquivo corrompido vira ``.corrupt`` e começa vazio."""
        if not self._path.is_file():
            return self._empty()
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("covers.json não é um objeto")
            videos = data.get("videos", {})
            if not isinstance(videos, dict):
                raise ValueError("covers.json: 'videos' não é um objeto")
        except (OSError, ValueError):
            self._path.replace(self._path.with_name(self._path.name + ".corrupt"))
            return self._empty()
        return {
            "version": COVERS_VERSION,
            "audited_at": data.get("audited_at"),
            "videos": videos,
        }

    def save(self, data: dict[str, Any]) -> dict[str, Any]:
        """Grava de forma atômica. Só ``videos`` vem de ``data``; o resto é carimbado aqui."""
        document = {
            "version": COVERS_VERSION,
            "audited_at": self._now_iso(),
            "videos": data.get("videos", {}),
        }
        write_json_atomic(self._path, document)
        return document

    # --- atestado e classificação ------------------------------------------

    def approved_hashes(self) -> list[str]:
        """dhash (hex) das capas aprovadas. Cacheado em memória."""
        if self._approved is None:
            hashes: list[str] = []
            if self._approved_dir.is_dir():
                for path in sorted(self._approved_dir.glob("*.webp")):
                    with Image.open(path) as image:
                        hashes.append(_hash_hex(dhash(image, hash_size=HASH_SIZE)))
            self._approved = hashes
        return list(self._approved)

    def classify(
        self,
        *,
        image_bytes: bytes,
        applied: dict[str, Any] | None,
        judge_label: str | None = None,
    ) -> tuple[str, str, float]:
        """Devolve (style, source, confidence), na ordem: atestado, juiz, hash, desconhecido."""
        sha = hashlib.sha256(image_bytes).hexdigest()
        if (
            applied
            and applied.get("style_version") == STYLE_VERSION
            and applied.get("sha256") == sha
        ):
            return STYLE_VERSION, "attestation", 1.0

        if judge_label in COVER_STYLES:
            return judge_label, "judge", JUDGE_CONFIDENCE

        value = _decode_hash(image_bytes)
        if value is not None:
            for approved in self.approved_hashes():
                if hash_distance(value, int(approved, 16)) <= HASH_NEAR_MAX:
                    return STYLE_VERSION, "hash", HASH_CONFIDENCE

        return "desconhecido", "hash", 0.0

    # --- auditoria ----------------------------------------------------------

    def audit(
        self,
        videos: list[dict[str, Any]],
        fetch_cover: Callable[[dict[str, Any]], bytes | None],
        judge: Callable[[bytes], str | None] | None = None,
    ) -> dict[str, Any]:
        """Classifica a capa de cada vídeo, grava covers.json e devolve o documento gravado.

        O juiz só é chamado quando atestado e hash não classificaram a capa.
        Vídeos que não estão em ``videos`` mas já estavam no arquivo são mantidos.
        """
        covers: dict[str, Any] = dict(self.load()["videos"])
        for video in videos:
            video_id = video["id"]
            prior = covers.get(video_id)
            applied = prior.get("applied") if isinstance(prior, dict) else None
            base = {
                "format": video.get("format"),
                "published_at": video.get("published_at"),
                "views_28d": video.get("views_28d"),
                "applied": applied,
            }

            image = fetch_cover(video)
            if image is None:
                covers[video_id] = {
                    **base,
                    "cover_dhash": None,
                    "cover_sha256": None,
                    "style": "desconhecido",
                    "style_source": "fetch_failed",
                    "style_confidence": 0.0,
                }
                continue

            style, source, confidence = self.classify(image_bytes=image, applied=applied)
            if style == "desconhecido" and judge is not None:
                style, source, confidence = self.classify(
                    image_bytes=image, applied=applied, judge_label=judge(image)
                )

            value = _decode_hash(image)
            covers[video_id] = {
                **base,
                "cover_dhash": None if value is None else _hash_hex(value),
                "cover_sha256": hashlib.sha256(image).hexdigest(),
                "style": style,
                "style_source": source,
                "style_confidence": confidence,
            }
        return self.save({"videos": covers})

    def outdated(
        self,
        data: dict[str, Any],
        *,
        formats: tuple[str, ...] = ("live", "video"),
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Vídeos fora do estilo spec014 nos formatos pedidos, do maior para o menor views_28d.

        Short não entra a menos que ``formats`` o inclua (a API não aceita capa de Short).
        Sem ``views_28d`` vai para o fim da lista.
        """
        rows: list[dict[str, Any]] = []
        for video_id, entry in (data.get("videos") or {}).items():
            if not isinstance(entry, dict):
                continue
            if entry.get("style") == STYLE_VERSION:
                continue
            if entry.get("format") not in formats:
                continue
            rows.append({"video_id": video_id, **entry})
        rows.sort(key=lambda row: (row.get("views_28d") is None, -(row.get("views_28d") or 0)))
        return rows if limit is None else rows[:limit]

    def mark_applied(
        self,
        video_id: str,
        *,
        sha256: str,
        order_id: str,
        at: str | None = None,
    ) -> dict[str, Any]:
        """Registra que a capa spec014 (``sha256``) foi aplicada pela ordem ``order_id``."""
        data = self.load()
        videos = data["videos"]
        entry = dict(videos.get(video_id) or {})
        entry["style"] = STYLE_VERSION
        entry["style_source"] = "attestation"
        entry["style_confidence"] = 1.0
        entry["applied"] = {
            "sha256": sha256,
            "order_id": order_id,
            "at": at if at is not None else self._now_iso(),
            "style_version": STYLE_VERSION,
        }
        videos[video_id] = entry
        self.save({"videos": videos})
        return entry
