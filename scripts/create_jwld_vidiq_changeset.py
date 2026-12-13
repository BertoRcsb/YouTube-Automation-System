import asyncio
from src.application.services.optimization_flow import fetch_video_details, write_changeset, write_snapshot
VIDEO_ID="JWLDusxIaWw"
PROPOSAL={"title_after":"ARMA REFORGER PS5: DEFESA DA BASE TERMINA EM EMBOSCADA","description_after":"A equipe captura e defende uma base no Arma Reforger PS5, trata feridos, constrói fortificações e acaba surpreendida por uma emboscada.\nGameplay milsim em português no servidor brasileiro J4CKASS.\n\n#ArmaReforger #ArmaReforgerPS5 #Milsim #Gameplay","tags_after":["Arma Reforger","Arma Reforger PS5","Arma Reforger gameplay","Arma Reforger Brasil","defesa de base","emboscada Arma Reforger","medic gameplay","fortificação","combate tático","milsim","milsim Brasil","servidor J4CKASS","gameplay PS5","tactical shooter"]}
async def main():
 v=await fetch_video_details(VIDEO_ID); print(write_changeset(VIDEO_ID,v,PROPOSAL,write_snapshot(VIDEO_ID,v))["changeset_id"])
if __name__=="__main__": asyncio.run(main())
