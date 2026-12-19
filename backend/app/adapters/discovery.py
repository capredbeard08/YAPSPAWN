"""Creator discovery using the optional YouTube Data API."""
import httpx
from app.config import settings
from app.adapters.twitch import TwitchUnavailable, search_twitch_channels

async def search_creators(query: str, include_stats: bool = True) -> list[dict]:
    if not settings.youtube_api_key and not (settings.twitch_client_id and settings.twitch_client_secret):
        raise RuntimeError("Creator search needs YOUTUBE_API_KEY or Twitch app credentials; channels can still be added manually.")
    rows=[]
    if settings.youtube_api_key:
        async with httpx.AsyncClient(timeout=12) as client:
            response=await client.get("https://www.googleapis.com/youtube/v3/search",params={"part":"snippet","type":"channel","q":query[:80],"maxResults":25,"key":settings.youtube_api_key})
            response.raise_for_status()
            items=response.json().get("items",[])
            channel_ids=[str((item.get("id") or {}).get("channelId") or "") for item in items]
            stats_by_id={}
            valid_ids=[channel_id for channel_id in channel_ids if channel_id]
            if valid_ids and include_stats:
                try:
                    stats_response=await client.get(
                        "https://www.googleapis.com/youtube/v3/channels",
                        params={"part":"statistics","id":",".join(valid_ids),"key":settings.youtube_api_key},
                    )
                    stats_response.raise_for_status()
                    stats_by_id={item["id"]:item.get("statistics") or {} for item in stats_response.json().get("items",[])}
                except httpx.HTTPError:
                    # Discovery still works if optional public statistics are unavailable.
                    stats_by_id={}
            for item in items:
                snippet=item.get("snippet") or {}; cid=(item.get("id") or {}).get("channelId")
                if not cid: continue
                stats=stats_by_id.get(cid,{})
                url="https://www.youtube.com/channel/"+cid
                rows.append({
                    "platform":"youtube",
                    "platform_creator_id":cid,
                    "display_name":str(snippet.get("title") or cid)[:250],
                    "profile_url":url,
                    "channels":{"youtube":url},
                    "metadata_json":{
                        "source":"youtube-data-api",
                        "followers":int(stats.get("subscriberCount") or 0),
                        "video_count":int(stats.get("videoCount") or 0),
                        "hidden_subscriber_count":bool(stats.get("hiddenSubscriberCount",False)),
                    },
                })
    if settings.twitch_client_id and settings.twitch_client_secret:
        try:
            rows.extend(await search_twitch_channels(query))
        except Exception:
            pass
    return rows

DISCOVERY_TERMS=[
    "variety creator", "comedy creator", "stand up comedy clips", "sketch comedy creator",
    "podcast highlights", "interview highlights", "celebrity interviews", "reaction creator",
    "viral internet moments", "internet culture commentary", "movie discussion creator",
    "TV show discussion creator", "anime discussion creator", "music commentary creator",
    "music performance creator", "sports commentary creator", "football creator",
    "basketball creator", "reality television commentary", "food creator",
    "cooking tutorial creator", "travel vlogger", "lifestyle creator", "fashion creator",
    "beauty creator", "fitness creator", "wellness creator", "technology creator",
    "tech review creator", "AI technology creator", "science explainer creator",
    "education explainer creator", "history documentary creator", "language learning creator",
    "business creator", "entrepreneurship creator", "personal finance creator",
    "economics commentary creator", "current events commentary creator", "news explainer creator",
    "political commentary creator", "DIY creator", "home improvement creator",
    "art and design creator", "photography creator", "book review creator",
    "parenting family creator", "pet creator", "nature wildlife creator",
    "automotive creator", "car review creator", "outdoor adventure creator",
    "documentary creator", "live event highlights",
    "GTA VI streamer", "GTA 6 roleplay", "GTA RP streamer", "Fortnite streamer",
    "Minecraft streamer", "Valorant streamer", "Call of Duty Warzone streamer",
    "EA Sports FC streamer", "FIFA streamer", "Roblox streamer", "Apex Legends streamer",
    "Rocket League streamer", "Counter-Strike 2 streamer", "Overwatch streamer",
    "Rainbow Six Siege streamer", "PUBG streamer", "horror game streamer",
    "racing game streamer", "variety gaming streamer", "gaming livestream"
]

async def discover_many():
    if not settings.youtube_api_key and not (settings.twitch_client_id and settings.twitch_client_secret): return []
    import asyncio
    semaphore=asyncio.Semaphore(12)
    async def one(term):
        async with semaphore:
            try: return await search_creators(term, include_stats=False)
            except Exception: return []
    groups=await asyncio.gather(*(one(term) for term in DISCOVERY_TERMS))
    merged=[]; seen=set()
    for group in groups:
        for item in group:
            key=(item["platform"],item["platform_creator_id"])
            if key not in seen: seen.add(key); merged.append(item)
    return merged
