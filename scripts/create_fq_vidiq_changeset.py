import asyncio
from src.application.services.optimization_flow import fetch_video_details, write_changeset, write_snapshot

VIDEO_ID = "FqFWfVIl8Pw"
PROPOSAL = {
    "title_after": "ARMA REFORGER PS5: LAV DESTRÓI BLINDADO E SEGURA A USINA",
    "description_after": "Arma Reforger PS5 em uma operação de combate combinado: o LAV apoia a infantaria, destrói um blindado inimigo e segura a usina sob contra-ataque.\nGameplay milsim em português no servidor brasileiro J4CKASS.\n\n#ArmaReforger #ArmaReforgerPS5 #Milsim #Gameplay",
    "tags_after": ["Arma Reforger","Arma Reforger PS5","Arma Reforger gameplay","Arma Reforger Brasil","Arma Reforger milsim","LAV Arma Reforger","blindado Arma Reforger","usina Arma Reforger","combate combinado","servidor J4CKASS","milsim Brasil","gameplay PS5","tactical shooter","arma reforger pvp"],
}

async def main():
    detailed = await fetch_video_details(VIDEO_ID)
    snapshot = write_snapshot(VIDEO_ID, detailed)
    result = write_changeset(VIDEO_ID, detailed, PROPOSAL, snapshot)
    print(result["changeset_id"])

if __name__ == "__main__":
    asyncio.run(main())
