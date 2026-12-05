# YAPSPAWN

Phone-operated creator intelligence and remote clipping platform. The Android PWA is the control surface; all acquisition, analysis and rendering run in a remote worker.

## Implemented in this branch

- FastAPI control plane with PostgreSQL-backed creator registry and durable job queue.
- Manual creator registration for YouTube, Twitch and Kick profiles.
- Optional YouTube Data API and Twitch Helix creator search/scheduled discovery (requires `YOUTUBE_API_KEY` and/or Twitch app credentials).
- YouTube RSS and Twitch VOD monitoring; scheduled monitoring and discovery loops run in the worker process. Kick creator registration is manual and does not yet have automated monitoring.
- Remote yt-dlp acquisition restricted to YouTube, Twitch and Kick URLs.
- FFmpeg audio-energy and scene-change candidate ranking; with a configured transcription endpoint and chat model, speech from candidate windows is transcribed and AI-ranked. This is speech-aware ranking, not visual gameplay understanding.
- FFmpeg vertical clip rendering from the highest-ranked candidate.
- Optional OpenAI-compatible caption packaging with deterministic fallback.
- Neon S3-compatible object-storage upload with short-lived signed playback URLs.
- Postiz Public API adapter: list connected channels, import finished clip media from its signed URL, save drafts, schedule or publish immediately. Requires a Postiz API key and connected social channels.

## Still requiring external configuration or validation

- Postiz cannot publish until a Postiz instance/API key and at least one social channel are connected.
- YouTube creator search/automatic discovery requires a YouTube Data API key. Scheduled upload monitoring currently supports YouTube RSS; Twitch and Kick creators can be registered manually, but their ongoing discovery/monitoring providers are not wired yet.
- Captions and speech-aware ranking use optional OpenAI-compatible chat/transcription endpoints. Without those credentials, the system falls back to activity ranking and deterministic captions.
- The clip ranker is not a gaming-semantic AI. It scores audio energy and scene-change density; a human must review the result. A real gameplay-event model requires a chosen model/provider and representative evaluation set.
- A real end-to-end worker test (claim, acquire, analyze, render, Neon upload, dashboard playback) is a release gate, not assumed from a successful image build.

## Vercel layout

- `api/index.py` exposes FastAPI.
- `vercel.json` declares the media worker daemon.
- Neon PostgreSQL stores control-plane data.
- Neon Object Storage stores finished clips.
- The worker runs yt-dlp and FFmpeg remotely; the phone never processes source video.

Set Vercel Production environment variables before production activation:

- `APP_TOKEN`, `WORKER_TOKEN` (different strong secrets)
- `DATABASE_URL`
- `YAPSPAWN_API_URL`
- `AWS_ENDPOINT_URL_S3`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_REGION`, `AWS_S3_BUCKET`
- `POSTIZ_API_KEY` when ready to connect Postiz

Optional:
- `YOUTUBE_API_KEY` and/or `TWITCH_CLIENT_ID`, `TWITCH_CLIENT_SECRET`
- `AI_BASE_URL`, `AI_API_KEY`, `AI_MODEL`, `TRANSCRIPTION_BASE_URL`, `TRANSCRIPTION_API_KEY`, `TRANSCRIPTION_MODEL`
- `POSTIZ_BASE_URL` (defaults to `https://api.postiz.com/public/v1`; set a self-hosted Public API URL to override)

Keep all secrets in Vercel environment variables, never in Git.

## Local/remote Docker deployment

Use a remote Docker host with persistent PostgreSQL and media storage. From the repository root:

```sh
docker compose --env-file backend/.env -f backend/docker-compose.yml up --build -d
```

The phone remains a control and review device. Vercel Hobby resources are suitable for a limited pilot, not sustained high-volume video processing.


## YouTube cloud acquisition

YouTube may block cloud-hosted yt-dlp requests with a bot check. YAPSPAWN supports an optional authenticated session cookie export:

1. Export a signed-in YouTube browser session as a Netscape-format `cookies.txt` file using a trusted local browser extension or browser tooling.
2. Base64-encode the file locally (do not paste its contents into chat, source control, or logs).
3. Add the result to the Vercel project's **Production** environment as the sensitive variable `YOUTUBE_COOKIES_B64`.
4. Redeploy the worker so the new environment is loaded. Refresh the cookie export if YouTube rejects it.

The worker writes the cookie file into a private temporary directory with owner-only permissions and deletes it when the job finishes. Cookies are used only for YouTube URLs, never Twitch/Kick/Facebook. Treat the export like a password and revoke the browser session if it is exposed. This support does not bypass video privacy, age, region, or account-permission restrictions.
