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


async def rank_clip_candidates(candidates, transcripts, game=""):
    """Ask the configured chat model to rank only the supplied transcript-backed windows."""
    if not settings.ai_base_url or not settings.ai_model or not any(str(t).strip() for t in transcripts):
        return None
    windows=[]
    for index,(candidate,transcript) in enumerate(zip(candidates,transcripts)):
        windows.append({
            "index":index,
            "start_seconds":round(candidate.start_seconds,1),
            "end_seconds":round(candidate.end_seconds,1),
            "activity_score":candidate.score,
            "speech":str(transcript)[:1800],
        })
    prompt=(
        "Choose the strongest short-form gaming creator moment from these supplied candidate windows. "
        "Prefer clear jokes, surprise, tension, strong reactions, funny exchanges, clutch/conflict language, "
        "or a satisfying story beat. Do not infer visual gameplay events that are not in the speech. "
        "Return JSON only: {\"index\": integer, \"reason\": string}. "
        "The index must be one of the supplied indices. If the speech is uninformative, choose the highest activity_score. "
        "Game/context: "+(game or "gaming")+"\nCandidates: "+json.dumps(windows,ensure_ascii=False)
    )
    try:
        async with httpx.AsyncClient(timeout=35) as client:
            response=await client.post(
                settings.ai_base_url.rstrip("/")+"/chat/completions",
                headers={"Authorization":"Bearer "+settings.ai_api_key} if settings.ai_api_key else {},
                json={"model":settings.ai_model,"messages":[{"role":"user","content":prompt}],"temperature":0.1},
            )
            response.raise_for_status()
            match=re.search(r"\{.*\}",response.json()["choices"][0]["message"]["content"],re.S)
            if not match: return None
            result=json.loads(match.group(0))
            index=int(result.get("index"))
            if index<0 or index>=len(candidates): return None
            return {"index":index,"reason":str(result.get("reason") or "Transcript-based ranking")[:300]}
    except Exception:
        return None
