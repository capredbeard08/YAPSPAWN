# YAPSPAWN Architecture

YAPSPAWN is a modular creator-intelligence and media operations platform.

## Runtime boundaries

- **Phone PWA:** creator registry, monitoring controls, job queue, review and publishing approvals. No media processing.
- **Control plane:** FastAPI, PostgreSQL, creator intelligence, durable jobs and worker leases.
- **Acquisition adapter:** yt-dlp runs remotely and stores source media on persistent worker storage.
- **Clipping layer:** provider-neutral candidate/render contracts. ClipsAI is optional, not assumed to be a gaming-event detector. Gaming ranking must combine transcript context with audio/visual signals and be evaluated on real gaming samples before production activation.
- **Packaging layer:** YAPSPAWN creates hooks, captions and tags with deterministic fallback; optional model providers are replaceable.
- **Publishing adapter:** Postiz is the preferred open-source scheduling/publishing candidate. It is not considered connected until a real instance, API token and test post are verified.
- **Storage:** persistent media volume or S3-compatible object storage; never rely on ephemeral container disk for completed outputs.

## Processing flow

1. Discover creators and persist candidates in the registry.
2. Monitor configured creator sources independently from creator discovery.
3. Import a new source URL into the durable job queue.
4. Worker acquires source media using yt-dlp.
5. Analysis produces timestamped clip candidates. Candidate ranking must be gaming-aware; transcript-only candidates are insufficient.
6. FFmpeg renders vertical outputs and stores them persistently.
7. YAPSPAWN generates packaging metadata.
8. Human review precedes publishing through the Postiz adapter.
9. Store provider IDs, output locations and performance feedback for later ranking.

## Current implementation boundary

The yt-dlp acquisition adapter and provider boundaries are being introduced first. ClipsAI and Postiz are not yet production-connected. The legacy PeakCut code remains in the draft branch only as a compatibility path while API routes and the worker are migrated; it is not the target architecture. Do not mark a job complete or claim a clip exists until acquisition, analysis, render and output verification all succeed.

## Deployment

The API and media worker are separate containers. Heavy dependencies (FFmpeg, transcription and visual analysis) belong only in the worker image. Keep Docker/Compose and environment-variable contracts portable across providers. A phone-hosted Termux process is not a production worker.
