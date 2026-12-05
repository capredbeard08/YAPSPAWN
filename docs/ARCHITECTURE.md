# YAPSPAWN Architecture

- Android-installable PWA: creator search, queue monitoring, review and control.
- FastAPI control plane: authenticated API and durable state.
- PostgreSQL: creators, jobs, worker leases and results.
- PeakCut: discovery, live creator workspaces, clipping, captions, rendering and connected-account publishing.
- YAPSPAWN intelligence: creator ranking, workflow decisions and optional model-based packaging.
- Worker: claims jobs, delegates to PeakCut, polls results and reports status.
- Rising monitor: optionally polls PeakCut's YouTube rising feed and imports unseen rising uploads.

## Data flow
1. Search queries go to PeakCut discovery and optionally YouTube Data API.
2. User imports selected creators.
3. Follow creates or updates the PeakCut creator workspace and can enable live auto-watch.
4. Video jobs enter PostgreSQL.
5. Worker claims a job, asks PeakCut to process it, polls status and stores the result.
6. User reviews clips and requests publishing through PeakCut's connected-account queue.

## Boundaries
PeakCut remains the media engine; YAPSPAWN does not duplicate its FFmpeg/transcription pipeline. PeakCut already has creator discovery, live discovery, creator profiles, game-aware clipping, YouTube rising feed and social posting. A remote worker must be able to reach PeakCut; a Termux localhost service on the phone is not remotely reachable by a cloud worker. No foundation model is trained from scratch. Serverless control-plane hosting is not a substitute for long-running video processing. Jobs remain durable while workers are offline.
