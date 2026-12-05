# Hosting requirements and portability

YAPSPAWN must remain portable across providers. Do not bind application logic to a vendor-specific queue, database, object store, or deployment API.

## Workload separation

- **Control plane:** FastAPI API, phone PWA, creator registry, durable job metadata and orchestration.
- **Media engine:** PeakCut. Keep its source and persistent media data on a host that can run its full Docker stack.
- **Database:** PostgreSQL for YAPSPAWN. PeakCut manages its own database and data layout.
- **Storage:** persistent volume or S3-compatible object storage. Temporary media must not be written to an ephemeral container filesystem.
- **Worker:** long-running process that can poll/claim jobs, renew leases, and survive restarts.

## Minimum acceptance checks for a host

A candidate is not approved until it passes all of these:

1. No credit card, payment method, trial conversion, or paid commitment required.
2. Published free allowance and usage limits are documented.
3. Docker or a compatible Linux runtime is available.
4. Background processes are allowed; no forced sleep while a job is running.
5. Persistent disk or external object storage is available.
6. Enough memory, CPU and disk for PeakCut's actual model and FFmpeg workload.
7. Secrets can be stored server-side and are not baked into images or logs.
8. HTTPS or a secure tunnel can expose the phone dashboard.
9. Data export and backup are possible.
10. The provider's terms permit our intended creator-monitoring and media-processing workload.

## Resource reality

PeakCut's upstream deployment guide recommends 8+ CPU cores, 16 GB RAM and 200+ GB disk for several users. Those are not a guaranteed minimum for a single-user test, but they show why 512 MiB free containers are unsuitable for real clipping. We must benchmark a single video before setting production concurrency.

## Hosting categories

- **Open-source infrastructure software** (OpenStack, CloudStack, Proxmox, OpenNebula) is free to install, but it does not supply compute. Someone must provide the physical server or funded VM.
- **Open-source deployment software** (Coolify, CapRover, Dokku) manages a server; it is not a hosting provider.
- **Free proprietary PaaS tiers** can host a lightweight dashboard or API, but they are not automatically suitable for a persistent FFmpeg worker.
- **Community or sponsored compute** is the best target for a genuinely no-card, no-cost worker. Treat every offer as untrusted until its limits, uptime and terms are verified.

## Portability rule

Keep Dockerfiles, Compose, environment variables, and health checks as the deployment contract. Provider-specific manifests belong in separate folders and must not become required application dependencies.
