import asyncio
from src.application.services.optimization_flow import fetch_video_details, write_changeset, write_snapshot

VIDEO_ID = "BSbaTt_8j3Y"
PROPOSAL = {
    "title_after": "ARMA REFORGER PS5: DEFESA NO TORREÃO SOB ATAQUE",
    "description_after": "Defesa prolongada no Arma Reforger PS5: posição elevada, tiros de sniper, contra-ataques e logística de helicóptero sob fogo inimigo.\nGameplay milsim em português no servidor brasileiro J4CKASS.\n\n#ArmaReforger #ArmaReforgerPS5 #Sniper #Milsim",
    "tags_after": ["Arma Reforger","Arma Reforger PS5","Arma Reforger gameplay","Arma Reforger Brasil","sniper Arma Reforger","defesa de base","torre de observação","contra-ataque","helicóptero Arma Reforger","milsim","milsim Brasil","servidor J4CKASS","gameplay PS5","tactical shooter"],
}

async def main():
    video = await fetch_video_details(VIDEO_ID)
    snapshot = write_snapshot(VIDEO_ID, video)
    print(write_changeset(VIDEO_ID, video, PROPOSAL, snapshot)["changeset_id"])

if __name__ == "__main__":
    asyncio.run(main())
