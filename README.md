# YAPSPAWN

Phone-operated creator intelligence and remote video-processing platform. The Android PWA is a control surface; yt-dlp and FFmpeg run in a separate remote worker container.

## Current working slice

- FastAPI creator registry and durable PostgreSQL job queue.
- Optional YouTube Data API creator search; manual channel addition remains available.
- YouTube channel RSS monitoring through an explicit monitor action.
- Remote yt-dlp source acquisition.
- FFmpeg vertical 30-second preview rendering.
- Cloudflare R2 upload for completed previews on the Vercel worker path.
- Optional AI caption packaging with deterministic fallback.
- Postiz adapter boundary (publishing awaits live API verification).
- Docker Compose path remains available for a conventional remote Docker host.

**Current limitation:** the first render is a basic first-30-seconds preview, not an AI-selected gaming highlight. Gaming moment detection, ClipsAI evaluation and Postiz live publishing remain subsequent milestones.

## Vercel deployment layout

The repository is prepared for a Vercel FastAPI function plus a Vercel Daemon media worker:

- `api/index.py` exposes the FastAPI application.
- `vercel.json` routes requests to the FastAPI function and declares one 2 GiB media-worker daemon.
- The daemon runs yt-dlp and FFmpeg remotely, then uploads the finished preview to Cloudflare R2.
- The database must be an external PostgreSQL service. Vercel's function filesystem and daemon filesystem are not persistent media storage.
- Set the Vercel project Root Directory to the **repository root** (`.`), not `backend`, so the function, worker Dockerfile, and root Vercel configuration are all included.

### Required Vercel environment variables

Set these for Production before enabling the daemon:

- `APP_TOKEN`: long random secret used by the phone dashboard.
- `WORKER_TOKEN`: a different long random secret used only by the media daemon.
- `DATABASE_URL`: PostgreSQL URL in SQLAlchemy asyncpg form, e.g. `postgresql+asyncpg://...?...ssl=require`.
- `YAPSPAWN_API_URL`: deployed project URL, e.g. `https://your-project.vercel.app`.
- `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`, `R2_PUBLIC_BASE_URL`: Cloudflare R2 upload configuration. The bucket must have a public base URL configured for preview playback.

Optional:

- `YOUTUBE_API_KEY` enables YouTube Data API creator discovery.
- `AI_BASE_URL`, `AI_API_KEY`, `AI_MODEL` configure an OpenAI-compatible model endpoint if one is selected.
- Postiz settings remain unused until its API integration is verified.

Do not commit real secrets to GitHub. The example file contains placeholders only.

### Safe rollout sequence

1. Create/link the Vercel project from the repository root, without deploying until environment and storage are ready.
2. Provision an external PostgreSQL database and Cloudflare R2 bucket.
3. Add the required environment variables in Vercel.
4. Deploy the project and verify `/health` and `/ready`.
5. Verify the media daemon is running, then queue one small test video.
6. Confirm that the preview URL points to R2 and plays before enabling broader creator monitoring.

Vercel Hobby Daemon quotas are intended for limited testing, not continuous high-volume production. Check current plan limits before relying on always-on processing.

## Conventional remote Docker host

The original Docker Compose deployment remains available:

1. Copy `backend/.env.example` to `backend/.env`.
2. Set unique strong `APP_TOKEN`, `WORKER_TOKEN` and `POSTGRES_PASSWORD`.
3. From repository root run:

```sh
docker compose --env-file backend/.env -f backend/docker-compose.yml up --build -d
```

A remote Docker host and persistent storage are required for this path. The phone never processes videos.
