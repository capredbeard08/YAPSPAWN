# YAPSPAWN Architecture

## Runtime boundaries

- **Phone PWA:** creator registry, monitoring controls, job queue, clip review and publishing approvals. No media processing.
- **Control plane:** FastAPI, PostgreSQL, creator intelligence and durable jobs/worker leases.
- **Acquisition:** yt-dlp downloads supported YouTube, Twitch and Kick URLs in the remote worker.
- **Analysis:** FFmpeg extracts one-second audio energy and detects visual scene changes. If configured, a transcription endpoint transcribes each candidate window and an AI chat model ranks the supplied dialogue for likely standout moments. This is speech-aware, not visual gameplay understanding.
- **Rendering:** FFmpeg creates vertical MP4 output from the highest-ranked candidate.
- **Packaging:** YAPSPAWN creates hook/caption/tags through an optional OpenAI-compatible endpoint; deterministic fallback is used when no model is configured.
- **Publishing:** Postiz Public API lists connected channels, imports media from the stored signed URL, and creates drafts/scheduled/immediate posts. It requires user-supplied Postiz credentials and connected social accounts.
- **Storage:** Neon PostgreSQL plus Neon S3-compatible object storage. Do not rely on ephemeral worker disk for completed outputs.

## Processing flow

1. Register or discover creators.
2. Monitor YouTube RSS and Twitch archived VODs on scheduled worker loops; Kick creator monitoring remains a future provider integration.
3. Queue newly discovered or manually submitted source URLs.
4. Worker acquires source media using yt-dlp.
5. Activity analyzer ranks candidate moments using audio energy and scene-change density.
6. FFmpeg renders a vertical clip and stores it in object storage.
7. Packaging generates caption metadata.
8. Human reviews the clip and caption.
9. Postiz uploads the clip and saves a draft, schedules or publishes on selected connected channels.

## Release gates

Do not claim the product is production-ready until a real worker processes a representative source end-to-end, output playback is verified, Postiz publishing is tested for each target platform, and clip ranking is evaluated against manually labelled gaming footage.
