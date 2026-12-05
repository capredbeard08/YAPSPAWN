from urllib.parse import urlparse
import httpx
from app.config import settings
from app.adapters.peakcut import PeakCutClient
def _slug(url):
    parts = [p for p in urlparse(url).path.split("/") if p]
    return (parts[-1] if parts else urlparse(url).netloc)[:240]
def normalize_peakcut(row):
    channels = row.get("channels") or {}
    if not channels: return None
    platform = next((p for p in ("youtube", "twitch", "kick") if p in channels), "unknown")
    profile_url = channels.get(platform) or next(iter(channels.values()))
    return {"platform": platform, "platform_creator_id": _slug(profile_url),
        "display_name": str(row.get("name") or _slug(profile_url))[:250], "profile_url": profile_url,
        "channels": channels, "metadata_json": {"followers": row.get("followers"), "live": row.get("live"),
        "source": "peakcut-discovery", "group": row.get("group"), "avatar": row.get("pic")}}
async def search_creators(query):
    rows = await PeakCutClient().search(query)
    out = [c for c in (normalize_peakcut(r) for r in rows) if c]
    if settings.youtube_api_key:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get("https://www.googleapis.com/youtube/v3/search",
                params={"part":"snippet","type":"channel","q":query,"maxResults":10,"key":settings.youtube_api_key})
            response.raise_for_status()
            for item in response.json().get("items", []):
                snippet = item.get("snippet") or {}
                cid = (item.get("id") or {}).get("channelId")
                if cid:
                    url = "https://www.youtube.com/channel/" + cid
                    out.append({"platform":"youtube","platform_creator_id":cid,"display_name":str(snippet.get("title") or cid)[:250],
                        "profile_url":url,"channels":{"youtube":url},"metadata_json":{"source":"youtube-data-api"}})
    unique, seen = [], set()
    for item in out:
        key = (item["platform"], item["platform_creator_id"].lower())
        if key not in seen: seen.add(key); unique.append(item)
    return unique[:30]
