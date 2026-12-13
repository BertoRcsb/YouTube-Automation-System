"""Generate READY_FOR_REVIEW changesets for the 2026-11-14 vidIQ long-form
batch. 5jcbP8oSFlc's proposal was re-verified against a fresh vidiq_video_watch
(run f0930156-37e0-4d34-95da-2f59238a3bce, 50 credits) because the old title/
description didn't mention RPG/helicopter/jammer sabotage; the fresh watch
confirmed all of it is really in the video (00:00-29:12 walkthrough).
Never writes to YouTube -- only proposes local changesets for `publicar`.
"""
import asyncio
from src.application.services.optimization_flow import fetch_video_details, write_changeset, write_snapshot

BATCH = [
    {
        "video_id": "5jcbP8oSFlc",
        "title_after": "ARMA REFORGER: RPG, APOIO AÉREO E INFILTRAÇÃO NOTURNA",
        "description_after": (
            "Operação tática no Arma Reforger com ataque de RPG, apoio de helicóptero, "
            "sabotagem de comunicação e infiltração noturna sob neblina. Gameplay MILSIM "
            "em equipe, com combate urbano, mira térmica e defesa de perímetro.\n\n"
            "Capítulos:\n"
            "00:00 Ataque inicial e apoio de helicóptero\n"
            "02:16 Combate urbano\n"
            "08:56 Sabotagem da comunicação\n"
            "10:36 Emboscada do blindado\n"
            "19:45 Infiltração noturna na floresta\n"
            "27:36 Extração e defesa do perímetro\n\n"
            "🎮 Arma Reforger no PS5 | MILSIM em português\n"
            "📺 Lives e replays: https://www.youtube.com/@bertorcsb\n\n"
            "#ArmaReforger #ArmaReforgerPS5 #Milsim"
        ),
        "tags_after": [
            "arma reforger", "arma reforger gameplay", "arma reforger ps5", "arma reforger brasil",
            "arma reforger pt br", "arma reforger milsim", "combate noturno arma reforger",
            "rpg arma reforger", "apoio aéreo arma reforger", "infiltração tática",
            "gameplay militar", "simulador militar", "jogo de guerra realista",
        ],
        "evidence": {
            "source": "fresh_vidiq_video_watch_run_f0930156-37e0-4d34-95da-2f59238a3bce",
            "credits_used": 50.0,
            "reverified_reason": (
                "old title/description did not mention RPG/helicopter/jammer sabotage; "
                "fresh vidiq_video_watch confirmed all events are present 00:00-29:12"
            ),
        },
    },
    {
        "video_id": "jZ84XJDh_00",
        "title_after": "ARMA REFORGER: INFILTRAÇÃO TÁTICA E SABOTAGEM COM C4",
        "description_after": (
            "Uma operação tática completa no Arma Reforger: inserção de helicóptero no "
            "litoral, reconhecimento, combate de precisão, invasão de base e sabotagem de "
            "um caminhão de suprimentos com C4. A missão termina com extração aérea sob fogo.\n\n"
            "Capítulos:\n"
            "00:00 Teaser da sabotagem\n"
            "01:46 Posição de tiro na colina\n"
            "11:55 Segunda inserção tática\n"
            "25:16 Invasão da base inimiga\n"
            "31:41 Preparação da sabotagem\n"
            "32:46 Detonação do caminhão e fuga\n"
            "33:11 Extração aérea\n\n"
            "🎮 Arma Reforger no PS5 | Gameplay MILSIM em português\n\n"
            "#ArmaReforger #Milsim #GameplayTático"
        ),
        "tags_after": [
            "arma reforger", "arma reforger gameplay", "arma reforger ps5", "arma reforger milsim",
            "infiltração tática", "sabotagem c4", "arma reforger c4", "arma reforger brasil",
            "combate tático coop", "extração de helicóptero", "gameplay tático",
            "simulador militar", "destruição de comboio",
        ],
        "evidence": {"source": "vidiq_video_watch_plus_channel_history_plus_keyword_research"},
    },
    {
        "video_id": "kpp5maZCiyg",
        "title_after": "ARMA REFORGER: COMBATE NOTURNO, NVG E CERCO À BASE",
        "description_after": (
            "Combate tático no Arma Reforger com visão noturna, emboscada em área rural, "
            "defesa de posição, captura de base e sabotagem com explosivos. A operação "
            "termina em um cerco noturno sob fogo de múltiplos flancos.\n\n"
            "Capítulos:\n"
            "00:00 Combate inicial com NVG\n"
            "02:31 Deslocamento e emboscada rural\n"
            "05:26 Defesa e captura da base\n"
            "12:36 Sabotagem com explosivos\n"
            "16:06 Infiltração noturna\n"
            "22:31 Cerco final\n"
            "26:03 Último combate\n\n"
            "🎮 Arma Reforger no PS5 | MILSIM e combate realista em português\n\n"
            "#ArmaReforger #ArmaReforgerPS5 #Milsim"
        ),
        "tags_after": [
            "arma reforger", "arma reforger gameplay", "arma reforger ps5",
            "arma reforger combate noturno", "arma reforger nvg", "arma reforger milsim",
            "defesa de base", "emboscada tática", "arma reforger brasil",
            "gameplay realista", "fps tático", "simulador militar", "combate noturno",
        ],
        "evidence": {"source": "vidiq_video_watch_plus_channel_history_plus_keyword_research"},
    },
]


async def main():
    for item in BATCH:
        vid = item["video_id"]
        proposal = {
            "title_after": item["title_after"],
            "description_after": item["description_after"],
            "tags_after": item["tags_after"],
        }
        video = await fetch_video_details(vid)
        snapshot = write_snapshot(vid, video)
        changeset = write_changeset(
            vid, video, proposal, snapshot,
            kind="metadata",
            evidence=item["evidence"],
        )
        print(f"{vid} -> {changeset['changeset_id']}  (state={changeset['state']})")


if __name__ == "__main__":
    asyncio.run(main())
