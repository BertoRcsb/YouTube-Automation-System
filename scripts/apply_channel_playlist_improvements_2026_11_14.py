import asyncio, json
from pathlib import Path
from src.infrastructure.secrets import get_secret_provider
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
from src.infrastructure.youtube.youtube_client import YouTubeClient

CHANNEL_ID="UC6nfEaEIdeBvJzt_jTfE0Dw"
DESCRIPTION="""BertoRCSBPlays | Arma Reforger PS5, MILSIM e guerra tática em português.

Lives e replays completos no servidor brasileiro J4CKASS MISSIONS [PVE][CROSSPLAY], com operações de captura de bases, resgates, sniper, C4, veículos e combate combinado.

Aqui você encontra:
🎖️ Arma Reforger PS5 ao vivo e replays completos
🎯 Shorts com os melhores momentos de combate
🚁 Operações MILSIM, visão noturna, resgates e ataques táticos
🏁 Gran Turismo 7 e outros jogos realistas no console

Lives de Arma Reforger todos os dias. Inscreva-se e ative o sino para acompanhar as próximas operações.

#ArmaReforger #ArmaReforgerPS5 #Milsim #GranTurismo7"""
PLAYLISTS={
 "Comece aqui — Arma Reforger PS5":["sswNFnmWuRM","FqFWfVIl8Pw","BSbaTt_8j3Y","fihUa6DYBxg","7sF7SiDJGKQ","JWLDusxIaWw"],
 "Lives completas — J4CKASS PvE":["MArtzj6xVUk","VB27fkLBLQw","cbLzosl27fQ","qlMsP-kC3ZY","HEisVgWgjhg"],
 "Shorts — melhores momentos":["t3Sbmz5s4J0","cqpOzx4Qa3Y","ObmXGIYerrE","Ma523pjBimU","OKY26zC_7M4"],
 "Snipers, C4 e combate tático":["FqFWfVIl8Pw","fihUa6DYBxg","OKY26zC_7M4","YBth-V1dTUI","X73sEkI5ERA"],
}
OUT=Path("storage/working/channel_audit/channel_playlist_improvements_2026-11-14.json")

async def main():
 c=await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service(); api=YouTubeClient(c).service
 before=api.channels().list(part="snippet,brandingSettings",id=CHANNEL_ID).execute()["items"][0]
 snap={"channel_before":before,"playlists_before":api.playlists().list(part="snippet",mine=True,maxResults=50).execute().get("items",[])}
 results=[]
 api.channels().update(part="brandingSettings",body={"id":CHANNEL_ID,"brandingSettings":{"channel":{"description":DESCRIPTION}}}).execute()
 check=api.channels().list(part="brandingSettings",id=CHANNEL_ID).execute()["items"][0].get("brandingSettings",{}).get("channel",{})
 if check.get("description")!=DESCRIPTION: raise RuntimeError("channel description readback mismatch")
 for title,ids in PLAYLISTS.items():
  existing=[x for x in snap["playlists_before"] if x.get("snippet",{}).get("title")==title]
  if existing: pid=existing[0]["id"]; status="EXISTING"
  else:
   p=api.playlists().insert(part="snippet,status",body={"snippet":{"title":title,"description":f"Seleção de Arma Reforger PS5 e MILSIM do BertoRCSBPlays — {title}."},"status":{"privacyStatus":"public"}}).execute(); pid=p["id"]; status="CREATED"
  added=[]
  for vid in ids:
   try:
    r=api.playlistItems().insert(part="snippet",body={"snippet":{"playlistId":pid,"resourceId":{"kind":"youtube#video","videoId":vid}}}).execute(); added.append(vid)
   except Exception as e:
    if "duplicate" not in str(e).lower(): raise
  results.append({"title":title,"playlist_id":pid,"status":status,"videos_requested":ids,"videos_added":added})
 OUT.parent.mkdir(parents=True,exist_ok=True); OUT.write_text(json.dumps({"status":"VERIFIED","channel_id":CHANNEL_ID,"description_verified":True,"playlists":results},ensure_ascii=False,indent=2)+"\n")
 print(json.dumps({"status":"VERIFIED","playlists":results},ensure_ascii=False))
try:
    from scripts._remote_write_handoff import refuse
except ModuleNotFoundError:
    from _remote_write_handoff import refuse

if __name__ == "__main__":
    refuse("apply_channel_playlist_improvements_2026_11_14.py", supported="Channel and playlist writes are not represented by PublicationGateway.")

