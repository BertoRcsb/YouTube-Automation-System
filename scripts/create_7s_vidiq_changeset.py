import asyncio
from src.application.services.optimization_flow import fetch_video_details, write_changeset, write_snapshot
VIDEO_ID="7sF7SiDJGKQ"
PROPOSAL={"title_after":"ARMA REFORGER PS5: ASSALTO NOTURNO DE HELICÓPTERO","description_after":"Uma operação completa de Arma Reforger PS5 com transporte aéreo, visão noturna, queda sob fogo e reorganização para voltar ao combate.\nGameplay milsim em português no servidor brasileiro J4CKASS.\n\n#ArmaReforger #ArmaReforgerPS5 #VisãoNoturna #Milsim","tags_after":["Arma Reforger","Arma Reforger PS5","Arma Reforger gameplay","Arma Reforger Brasil","assalto noturno","helicóptero Arma Reforger","visão noturna","base sob ataque","combate tático","milsim","milsim Brasil","servidor J4CKASS","gameplay PS5","tactical shooter"]}
async def main():
 v=await fetch_video_details(VIDEO_ID); print(write_changeset(VIDEO_ID,v,PROPOSAL,write_snapshot(VIDEO_ID,v))["changeset_id"])
if __name__=="__main__": asyncio.run(main())
