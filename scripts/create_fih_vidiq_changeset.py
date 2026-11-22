import asyncio
from src.application.services.optimization_flow import fetch_video_details, write_changeset, write_snapshot
VIDEO_ID="fihUa6DYBxg"
PROPOSAL={"title_after":"ARMA REFORGER PS5: ASSALTO DE HELICÓPTERO E C4 NA BASE","description_after":"A equipe desembarca de helicóptero, invade a base e usa C4 para destruir um blindado no Arma Reforger PS5.\nOperação tática em português no servidor brasileiro J4CKASS.\n\n#ArmaReforger #ArmaReforgerPS5 #C4 #Milsim","tags_after":["Arma Reforger","Arma Reforger PS5","Arma Reforger gameplay","Arma Reforger Brasil","assalto de helicóptero","C4 Arma Reforger","destruir blindado","captura de base","milsim","milsim Brasil","servidor J4CKASS","gameplay PS5","tactical shooter","arma reforger pvp"]}
async def main():
 v=await fetch_video_details(VIDEO_ID); print(write_changeset(VIDEO_ID,v,PROPOSAL,write_snapshot(VIDEO_ID,v))["changeset_id"])
if __name__=="__main__": asyncio.run(main())
