# Syncral — Autonomous Entertainment Media Engine

Autonomous, phone-operated entertainment clipping and publishing platform. The Android app is the command centre; acquisition, analysis, rendering and publishing run in the remote worker. Syncral requires explicit one-time owner activation before discovery, processing or publishing begins.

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
- First-party YouTube publishing API: Google OAuth channel connection, encrypted refresh-token storage, resumable video uploads, privacy controls, scheduled publication and upload-processing status. Requires a Google Cloud OAuth client and YouTube Data API v3 enabled.

## Still requiring external configuration or validation

- YouTube publishing requires a Google Cloud OAuth client, YouTube Data API v3 enabled, a configured callback URL, and the encryption/state secrets below. Real channel authorization and an end-to-end upload remain release-gate tests.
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
- `Syncral_API_URL`
- `AWS_ENDPOINT_URL_S3`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_REGION`, `AWS_S3_BUCKET`
- `YOUTUBE_OAUTH_CLIENT_ID`, `YOUTUBE_OAUTH_CLIENT_SECRET`, `YOUTUBE_OAUTH_REDIRECT_URI` (for example `https://YOUR_API_HOST/oauth/youtube/callback`)
- `YOUTUBE_OAUTH_STATE_SECRET` (long random secret)
- `YOUTUBE_TOKEN_ENCRYPTION_KEY` (generate once with `Fernet.generate_key()`; keep stable or stored tokens cannot be decrypted)

Optional:
- `YOUTUBE_API_KEY` and/or `TWITCH_CLIENT_ID`, `TWITCH_CLIENT_SECRET`
- `AI_BASE_URL`, `AI_API_KEY`, `AI_MODEL`, `TRANSCRIPTION_BASE_URL`, `TRANSCRIPTION_API_KEY`, `TRANSCRIPTION_MODEL`


Keep all secrets in Vercel environment variables, never in Git.

## Local/remote Docker deployment

Use a remote Docker host with persistent PostgreSQL and media storage. From the repository root:

```sh
docker compose --env-file backend/.env -f backend/docker-compose.yml up --build -d
```

The phone remains a control and review device. Vercel Hobby resources are suitable for a limited pilot, not sustained high-volume video processing.


## YouTube cloud acquisition

YouTube may block cloud-hosted yt-dlp requests with a bot check. Syncral supports an optional authenticated session cookie export:

1. Export a signed-in YouTube browser session as a Netscape-format `cookies.txt` file using a trusted local browser extension or browser tooling.
2. Base64-encode the file locally (do not paste its contents into chat, source control, or logs).
3. Add the result to the Vercel project's **Production** environment as the sensitive variable `YOUTUBE_COOKIES_B64`.
4. Redeploy the worker so the new environment is loaded. Refresh the cookie export if YouTube rejects it.

The worker writes the cookie file into a private temporary directory with owner-only permissions and deletes it when the job finishes. Cookies are used only for YouTube URLs, never Twitch/Kick/Facebook. Treat the export like a password and revoke the browser session if it is exposed. This support does not bypass video privacy, age, region, or account-permission restrictions.


## First-party YouTube publishing

1. In Google Cloud Console, create an OAuth 2.0 **Web application** client and enable YouTube Data API v3.
2. Add the exact `YOUTUBE_OAUTH_REDIRECT_URI` as an authorized redirect URI on that client.
3. Configure the five `YOUTUBE_OAUTH_*` / `YOUTUBE_TOKEN_ENCRYPTION_KEY` environment variables above. Generate the Fernet key locally with Python's `Fernet.generate_key()`; never commit it or paste it into chat.
4. Call `GET /v1/youtube/connect` with the Syncral app token, open the returned `authorization_url`, and grant `youtube.upload` and `youtube.readonly` permissions (uploading and identifying the connected channel).
5. The callback stores the refresh token encrypted in PostgreSQL. List connected channels with `GET /v1/youtube/connections`.
6. Queue a completed stored clip with `POST /v1/jobs/{job_id}/publish/youtube`, passing `channel_id`, optional title/description/tags, and either a privacy status or a future ISO-8601 `publish_at` value. The API stores a durable task; the remote media worker downloads the private clip and performs the resumable upload outside the serverless request. Scheduled uploads are created as private videos with YouTube's `publishAt` field.
7. Check task progress with `GET /v1/youtube/publish-tasks/{task_id}`. After upload, check YouTube processing with `GET /v1/youtube/videos/{video_id}/status?channel_id=...`.

Uploads use YouTube's resumable upload client. A successful API upload is not the same as a fully processed or publicly viewable video; check processing status before treating publication as complete. YouTube API projects can be subject to verification and quota restrictions. No Postiz service or API key is required.


## Syncral autonomous operation

- Owner activation is explicit and one-time: connect a YouTube channel, select it in the app, and confirm autonomous operation.
- Before activation, creator discovery, source monitoring, job processing and YouTube publishing remain gated off.
- After activation, Syncral prepares content in the background. Publishing is disabled until the owner saves a schedule; the owner chooses every daily publishing time and therefore controls the number of posts. An empty schedule means no automatic publishing. There is no preset four-post timetable or daily quota.
- Four is a hard daily maximum, not a quota. A slot is skipped when no completed, unpublished clip is available.
- The owner can pause and resume autonomous operation from the Android command centre.
- The initial implementation uses the existing YouTube/Twitch discovery and monitoring providers. All-entertainment classification and additional source/provider coverage remain separate implementation work; the UI must not imply that every category is already supported.
