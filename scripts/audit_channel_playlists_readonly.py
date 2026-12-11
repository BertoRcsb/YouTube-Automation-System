import asyncio
import json
from src.infrastructure.secrets import get_secret_provider
from src.infrastructure.youtube.youtube_oauth import YouTubeOAuthClient
from src.infrastructure.youtube.youtube_client import YouTubeClient

async def main():
    credentials = await YouTubeOAuthClient(get_secret_provider()).get_authenticated_service()
    client = YouTubeClient(credentials)
    channel = await client.get_authenticated_channel()
    print(json.dumps({"channel": channel.__dict__, "playlists": await client.list_playlists()}, ensure_ascii=False, default=str, indent=2))

if __name__ == "__main__":
    asyncio.run(main())
