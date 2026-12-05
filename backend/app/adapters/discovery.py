"""Creator discovery using the optional YouTube Data API."""
import httpx
from app.config import settings

async def search_creators(query: str) -> list[dict]:
    if not settings.youtube_api_key:
        raise RuntimeError("Creator search needs a YouTube Data API key; channels can still be added manually.")
    async with httpx.AsyncClient(timeout=20) as client:
        response=await client.get("https://www.googleapis.com/youtube/v3/search",params={"part":"snippet","type":"channel","q":query[:80],"maxResults":25,"key":settings.youtube_api_key})
        response.raise_for_status()
        rows=[]
        for item in response.json().get("items",[]):
            snippet=item.get("snippet") or {}; cid=(item.get("id") or {}).get("channelId")
            if not cid: continue
            url="https://www.youtube.com/channel/"+cid
            rows.append({"platform":"youtube","platform_creator_id":cid,"display_name":str(snippet.get("title") or cid)[:250],"profile_url":url,"channels":{"youtube":url},"metadata_json":{"source":"youtube-data-api"}})
        return rows

DISCOVERY_TERMS=["GTA VI streamer","GTA 6 roleplay","GTA RP streamer","Fortnite streamer","Minecraft streamer","Valorant streamer","Call of Duty streamer","gaming livestream","variety streamer","Twitch gaming","Kick gaming"]

async def discover_many():
    if not settings.youtube_api_key: return []
    import asyncio
    semaphore=asyncio.Semaphore(3)
    async def one(term):
        async with semaphore:
            try: return await search_creators(term)
            except Exception: return []
    groups=await asyncio.gather(*(one(term) for term in DISCOVERY_TERMS))
    merged=[]; seen=set()
    for group in groups:
        for item in group:
            key=(item["platform"],item["platform_creator_id"])
            if key not in seen: seen.add(key); merged.append(item)
    return merged
