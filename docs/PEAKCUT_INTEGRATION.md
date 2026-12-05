# PeakCut integration contract

YAPSPAWN talks to the authenticated PeakCut web API over HTTPS. It does not duplicate PeakCut's media pipeline.

## Current API routes used

- `GET /api/status` — authenticated connection check.
- `GET /api/discover/search?q=...` — creator search.
- `GET /api/discover/famous` — featured creator suggestions.
- `GET /api/discover/live` — live discovery.
- `POST /api/discover/follow` — create/update a creator workspace and optionally enable auto-recording.
- `POST /api/jobs` and `GET /api/jobs/{id}` — submit and poll video processing.
- `GET /api/accounts` — connected publishing accounts.
- `POST /api/posts` — enqueue a completed clip to selected accounts.
- `GET /api/rising` — rising YouTube videos.

## Authentication

PeakCut's routes use its authenticated session. Set `PEAKCUT_COOKIE` to the complete Cookie header value from the signed-in PeakCut session. It is server-side only. Never put it in the PWA, commit it, or include it in diagnostics. If the session expires, refresh it and restart/reload the YAPSPAWN API.

The integration status endpoint checks `GET /api/status`. A successful health check confirms the URL and session; it does not prove that a video can be downloaded, transcribed, rendered or published.

## End-to-end acceptance test

1. Verify the PeakCut connection.
2. Search for a creator and add it to the YAPSPAWN registry.
3. Follow the creator through PeakCut.
4. Submit one public test video.
5. Confirm PeakCut returns a job ID.
6. Poll until the job is complete and inspect its clip list.
7. Publish only after a human review, using a connected account.
8. Confirm the post appears in PeakCut's queue and inspect the platform result.

Do not report the integration as production-ready until this test succeeds on the selected host.
