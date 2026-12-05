# YAPSPAWN

Phone-operated creator intelligence and remote video-processing platform. The Android PWA is a control surface; yt-dlp and FFmpeg run in a separate remote worker container.

## Working slice
- FastAPI + PostgreSQL creator registry and durable job queue.
- Optional YouTube Data API creator search; manual channel addition remains available.
- YouTube channel RSS monitoring.
- Remote yt-dlp source acquisition.
- FFmpeg vertical 30-second preview rendering.
- Optional AI caption packaging with deterministic fallback.
- Postiz adapter boundary (publishing awaits live API verification).
- Docker Compose with separate API and media-worker images, persistent media volume and optional temporary HTTPS tunnel.

**Current limitation:** the first render is a basic first-30-seconds preview, not an AI-selected gaming highlight. Gaming moment detection, ClipsAI evaluation and Postiz live publishing remain subsequent milestones.

## Run on a remote Docker host
1. Copy `backend/.env.example` to `backend/.env`.
2. Set unique strong `APP_TOKEN`, `WORKER_TOKEN` and `POSTGRES_PASSWORD`.
3. Optional: set `YOUTUBE_API_KEY` for creator search. Manually added YouTube channels can be monitored via RSS.
4. From repository root run:

```sh
docker compose --env-file backend/.env -f backend/docker-compose.yml up --build -d
```

5. Open `http://HOST:8000` and enter APP_TOKEN. For a temporary HTTPS address, add `--profile tunnel` and read the Cloudflare Quick Tunnel URL from logs.

A remote Docker host and persistent storage are still required. This repository does not provision free compute or guarantee 24/7 hosting. The phone never processes videos.

