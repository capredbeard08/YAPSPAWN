# Hosting requirements and portability

YAPSPAWN must remain portable. The phone is a control surface, never the media worker.

## Workload separation

- Control plane: FastAPI, PWA, creator registry, durable jobs and orchestration.
- Media worker: yt-dlp, FFmpeg, transcription and visual analysis; isolated from the API image.
- Clipping: gaming-aware candidate ranking plus optional ClipsAI assistance. Do not treat transcript-only extraction as sufficient.
- Publishing: Postiz or another replaceable adapter, with server-side credentials.
- Storage: persistent volume or S3-compatible object storage for source and output media.

## No-card host acceptance checks

A host is not approved until it confirms: no card/payment method/trial conversion; documented free allowance; Docker or compatible Linux; background worker allowed; persistent storage; enough CPU/RAM/disk for one-video benchmark; server-side secrets; HTTPS; backups/export; and terms compatible with the workload.

## Resource reality

WhisperX/PyTorch and FFmpeg can be resource intensive. Benchmark a single representative gaming video before setting concurrency. Tiny 512 MiB containers are not suitable for the media worker. Cloudflare Workers/D1, GitHub Actions and Codespaces may help with control-plane or temporary development tasks but are not always-on FFmpeg hosts.

## Portability

Keep Dockerfiles, Compose, environment variables and health checks as the deployment contract. Provider-specific manifests must not become application dependencies.
