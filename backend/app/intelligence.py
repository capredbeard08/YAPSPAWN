import json, re, httpx
from app.config import settings
GAME_TAGS={"gta":["GTA6","GTA6Game","ViceCity","RockstarGames"],"fortnite":["Fortnite","FortniteClips","BattleRoyale"],"minecraft":["Minecraft","MinecraftClips"],"valorant":["Valorant","FPS"],"gaming":["Gaming","GamingClips","StreamHighlights"]}
def creator_score(candidate):
    meta=candidate.get("metadata_json") or {}
    followers=max(0,int(meta.get("followers") or 0))
    live=meta.get("live") or {}
    viewers=max(0,int(live.get("viewers") or 0))
    score=min(45.0,len(str(followers))*5.0 if followers else 0.0)
    score+=min(45.0,len(str(viewers))*9.0 if viewers else 0.0)
    if live: score+=10.0
    return round(min(100.0,score),1)
async def package_clip(transcript,game="",context=""):
    tags=list(dict.fromkeys(GAME_TAGS.get(game.lower(),GAME_TAGS["gaming"])+re.findall(r"[A-Za-z0-9]{3,24}",(game+" "+transcript).lower())))[:12]
    fallback={"hook":(context or transcript or "The moment you missed").strip()[:70],"caption":(context or transcript or "Watch the full moment.")[:220],"hashtags":tags}
    if not settings.ai_base_url or not settings.ai_model: return fallback
    prompt=("Return JSON with hook (max 8 words), caption (one concise sentence), hashtags (5-10 tags without #). Do not invent events. Game: "+(game or "unknown")+". Transcript: "+transcript[:2500]+". Context: "+context[:500])
    try:
        async with httpx.AsyncClient(timeout=35) as client:
            response=await client.post(settings.ai_base_url.rstrip("/")+"/chat/completions",headers={"Authorization":"Bearer "+settings.ai_api_key} if settings.ai_api_key else {},json={"model":settings.ai_model,"messages":[{"role":"user","content":prompt}],"temperature":0.4})
            response.raise_for_status()
            match=re.search(r"\{.*\}",response.json()["choices"][0]["message"]["content"],re.S)
            if not match: return fallback
            data=json.loads(match.group(0))
            return {"hook":str(data.get("hook") or fallback["hook"])[:70],"caption":str(data.get("caption") or fallback["caption"])[:220],"hashtags":[str(t).lstrip("#")[:30] for t in data.get("hashtags",tags)[:12]]}
    except Exception: return fallback
