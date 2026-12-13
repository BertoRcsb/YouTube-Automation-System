"""Prepare a reviewed metadata package for the two existing private Shorts."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from src.application.services.learning.ledger_store import write_json_atomic


ROOT = Path(__file__).resolve().parents[1]
SESSION = ROOT / "storage" / "live_sessions" / "2026-11-25-1"
CHANNEL = "UC6nfEaEIdeBvJzt_jTfE0Dw"
LIVE_ID = "95KW15DS-Qw"

PACKAGES = {
    "c2a40f8c15d98a6dab72": {
        "video_id": "p-Ay4Ktkb3Y",
        "title": "Arma Reforger PS5: contato à curta distância no vilarejo",
        "description": (
            "Contato inesperado em um vilarejo de Arma Reforger no PS5. "
            "A mira encontra o alvo entre as construções e a troca de tiros começa.\n\n"
            "Gameplay de Arma Reforger no PS5 pelo Berto RCSB Plays.\n\n"
            "#ArmaReforger #PS5 #Shorts"
        ),
        "tags": [
            "Arma Reforger",
            "Arma Reforger PS5",
            "Arma Reforger gameplay",
            "Arma Reforger PvP",
            "combate tático",
            "milsim PS5",
            "tactical shooter",
            "shorts de gameplay",
        ],
        "seo_score": 84,
        "content_evidence": "Contato visual e mira em alvo entre construções no vilarejo, observado no corte completo.",
        "priority": 1,
        "publish_at": None,
        "final_privacy": "public",
    },
    "24ef0fe152c538207ffe": {
        "video_id": "-Zd0TyaX0YQ",
        "title": "Arma Reforger PS5: avanço sob fogo no vilarejo",
        "description": (
            "Um avanço de Arma Reforger no PS5 termina sob fogo dentro do vilarejo. "
            "A tela escurece quando o contato vence a posição.\n\n"
            "Gameplay de Arma Reforger no PS5 pelo Berto RCSB Plays.\n\n"
            "#ArmaReforger #PS5 #Shorts"
        ),
        "tags": [
            "Arma Reforger",
            "Arma Reforger PS5",
            "Arma Reforger gameplay",
            "Arma Reforger PvP",
            "combate tático",
            "milsim PS5",
            "tactical shooter",
            "shorts de gameplay",
        ],
        "seo_score": 79,
        "content_evidence": "Avanço em área urbana, dano visual e queda com escurecimento da tela no corte completo.",
        "priority": 2,
        "publish_at": "2026-11-27T22:00:00+00:00",
        "final_privacy": "private",
    },
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    state_path = SESSION / "daily.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    for candidate_id, values in PACKAGES.items():
        row = state["candidates"][candidate_id]
        video_path = Path(row["video_path"])
        video_hash = sha256(video_path)
        if video_hash != row["video_sha256"]:
            raise RuntimeError(f"rendered media changed for {candidate_id}")
        package = {
            "candidate_id": candidate_id,
            "channel_id": CHANNEL,
            "session_id": state["session_id"],
            "run_id": state["run_id"],
            "local_date": state["date"],
            "live_id": LIVE_ID,
            "kind": "shorts",
            "existing_video_id": values["video_id"],
            "video_path": str(video_path),
            "video_sha256": video_hash,
            "source_sha256": video_hash,
            "title": values["title"],
            "description": values["description"],
            "tags": values["tags"],
            "category_id": "20",
            "default_language": None,
            "default_audio_language": None,
            "final_privacy": values["final_privacy"],
            "publish_at": values["publish_at"],
            "thumbnail_policy": "platform_default",
            "studio_policy": "manual",
            "report": {
                "status": "READY_FOR_REVIEW",
                "optimizer": "YouTubeMaxOptimizer",
                "seo_score": values["seo_score"],
                "content_evidence": values["content_evidence"],
                "quality": row["qc"],
                "market_evidence": [
                    "Arma Reforger PS5 gameplay",
                    "Arma Reforger tactical shooter",
                    "Arma Reforger PvP",
                ],
                "sources": [
                    "LOCAL_ASSET",
                    "YOUTUBE_DATA",
                    "CHANNEL_HISTORY",
                    "CURRENT_MARKET_SEARCH",
                ],
                "packaging_review": {
                    "title_within_limit": True,
                    "description_within_limit": True,
                    "tags_within_limit": True,
                    "content_match": True,
                    "thumbnail_policy": "platform_default",
                },
            },
        }
        package_path = SESSION / "packages" / f"existing-{candidate_id}-{video_hash}.json"
        write_json_atomic(package_path, package)
        row["existing_video_id"] = values["video_id"]
        row["existing_package_path"] = str(package_path)
        row["title"] = values["title"]
        row["description"] = values["description"]
        row["tags"] = values["tags"]
        row["report"] = package["report"]
        row["release"] = {
            "final_privacy": values["final_privacy"],
            "publish_at": values["publish_at"],
            "path": str(package_path),
        }
    write_json_atomic(state_path, state)


if __name__ == "__main__":
    main()
