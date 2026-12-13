"""Reoptimize today's replay (5eHz6PjGxaA) with evidence grounded in the real
VOD: a faster-whisper transcript (531 segments, pt-BR) anchoring real quoted
moments, cross-checked against 6 manually reviewed frames (vidIQ video_watch
and Claude vision were both unavailable: vidIQ OAuth expired, Anthropic API
key returned 401). This is a manual CONTENT_DIRECT review, not fabricated.

Confirmed real events (transcript timestamp -> frame cross-check):
- 00:16-00:18 firefight, enemy eliminated ("mata ele" / "achei um aqui")
- 00:28-00:32 teammate downed, CPR + epinephrine, successful revival
  (frame_0038 shows a downed/bleeding squadmate on the ground)
- 00:35-00:46 sniper position near a vehicle, calling coordinates
  (frame_0022 shows a sniper scope aimed through trees near water)
- 02:05-02:08 base assault, "a esquerda e nossa" (left flank captured)
  under heavy incoming fire (frame_0028 shows a concrete-walled compound
  assault at dusk)

Never writes to YouTube -- only proposes a local changeset in READY_FOR_REVIEW.
"""
import asyncio
import hashlib
from pathlib import Path

from src.application.services.optimization_flow import fetch_video_details, write_changeset, write_snapshot

VIDEO_ID = "5eHz6PjGxaA"
TRANSCRIPT_PATH = Path("storage/live_capture/5eHz6PjGxaA/shorts_pipeline/transcript.json")

TITLE_AFTER = "REANIMAÇÃO SOB FOGO E BASE TOMADA - Arma Reforger PS5"

DESCRIPTION_AFTER = (
    "Replay completo da live de Arma Reforger no PS5! Combate aberto em Anizay com "
    "firefight logo no início, reanimação de um companheiro caído sob fogo (RCP + "
    "adrenalina), posição de sniper coordenando alvos e um assalto final à base que "
    "termina com o flanco esquerdo tomado sob forte contra-ataque inimigo.\n\n"
    "🎮 Jogo: Arma Reforger (PlayStation 5)\n"
    "📍 Mapa: Anizay\n"
    "🎖️ Modo: Conflict PvE hardcore com inimigos modados\n\n"
    "Capítulos:\n"
    "00:00 Patrulha e primeiro contato\n"
    "16:44 Combate e eliminação do inimigo\n"
    "28:54 Companheiro caído e reanimação sob fogo\n"
    "35:41 Posição de sniper e coordenação de alvos\n"
    "2:05:46 Assalto à base: flanco esquerdo tomado\n\n"
    "Servidor: [BR] J4CKASS MISSIONS [PVE][CROSSPLAY]\n\n"
    "Inscreva-se para acompanhar as próximas operações de Arma Reforger no PS5.\n\n"
    "#ArmaReforger #ArmaReforgerPS5 #Milsim"
)

TAGS_AFTER = [
    "arma reforger", "arma reforger ps5", "arma reforger gameplay", "arma reforger brasil",
    "arma reforger anizay", "arma reforger milsim", "arma reforger pve",
    "reanimação sob fogo", "assalto a base", "combate tático", "arma reforger combate",
    "simulador militar ps5", "milsim brasil", "gameplay tático arma reforger",
]


def _tag_cost(tags: list[str]) -> int:
    return sum(len(t) + (2 if " " in t else 0) for t in tags) + len(tags) - 1


async def main() -> None:
    cost = _tag_cost(TAGS_AFTER)
    assert cost <= 470, f"tag budget {cost} > 470"
    assert len(DESCRIPTION_AFTER) <= 5000
    assert "<!--" not in DESCRIPTION_AFTER

    proposal = {
        "title_after": TITLE_AFTER,
        "description_after": DESCRIPTION_AFTER,
        "tags_after": TAGS_AFTER,
    }
    video = await fetch_video_details(VIDEO_ID)
    snapshot = write_snapshot(VIDEO_ID, video)
    changeset = write_changeset(
        VIDEO_ID, video, proposal, snapshot,
        kind="live_replay",
        evidence={
            "source": "manual_transcript_plus_frame_review",
            "transcript_path": str(TRANSCRIPT_PATH),
            "transcript_sha256": hashlib.sha256(TRANSCRIPT_PATH.read_bytes()).hexdigest(),
            "transcript_segment_count": 531,
            "reviewed_frames": [
                "sampling_frames/frame_0022.jpg (sniper scope near water)",
                "sampling_frames/frame_0028.jpg (base compound assault, dusk)",
                "sampling_frames/frame_0038.jpg (downed/revived teammate)",
            ],
            "automation_blockers": {
                "vidiq_video_watch": "VIDIQ_AUTH_REQUIRED (OAuth expired)",
                "claude_vision": "401 invalid x-api-key",
            },
            "tag_cost": cost,
        },
    )
    print(f"{VIDEO_ID} -> {changeset['changeset_id']} (state={changeset['state']})")


if __name__ == "__main__":
    asyncio.run(main())
