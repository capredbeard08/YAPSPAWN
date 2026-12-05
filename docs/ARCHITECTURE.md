# YAPSPAWN Architecture

## Design objective
A phone-operated platform with remote execution. The phone is a thin control surface; it must not perform source-video downloads, transcription, rendering or bulk media storage.

## System map
\`\`\`mermaid
flowchart TD
    A[Android app] --> B[Central API]
    B --> C[(PostgreSQL)]
    B --> D[Intelligence services]
    E[Discovery adapters] --> B
    B --> F[Durable job queue]
    F --> G[Remote worker]
    G --> H[PeakCut adapter]
    H --> I[Object storage]
    I --> B
    B --> J[Publishing adapters]
    J --> K[Social platforms]
    K --> L[Performance signals]
    L --> D
\`\`\`

## Service responsibilities

### Central API
Owns identities, creator records, discovered videos, job state, review decisions, publishing records and system configuration. It is the source of truth.

### Discovery adapters
Adapters search or monitor external sources. Initial candidate sources:
- YouTube Data API for channel/video discovery, subject to API quota and platform constraints.
- RSSHub for supported feed monitoring.
- Additional adapters only after source coverage, reliability and cost are evaluated.

Discovery expands the creator registry; monitoring checks known creators for new uploads.

### Intelligence engine
A YAPSPAWN-owned decision layer, not a single chatbot. It coordinates replaceable model providers and deterministic scoring:
- creator relevance and quality scoring;
- video/topic prioritisation;
- clip candidate ranking;
- caption/title/tag generation;
- review feedback and performance-informed ranking.

Model inference is an implementation detail behind a provider interface. Do not require a large model to run on the phone.

### Production workers
Workers claim durable jobs and invoke the existing PeakCut installation through a dedicated adapter. The adapter contract must be verified against the actual PeakCut source and runtime before implementation is marked complete.

Workers upload outputs to object storage and report metadata/status to the API. Temporary source and intermediate files should be deleted according to retention policy.

### Publishing adapters
Publishing is independent from clipping. First inspect PeakCut's existing posting features. Evaluate Postiz as an optional integration; do not operate two schedulers without a clear need. Social account authorisation and publishing capabilities vary by platform.

### Android app
A Flutter app is the proposed control surface. It displays status and previews, manages creators and review decisions, and sends commands to the API. It does not process media locally.

## Data flow
1. Discovery adapter finds a creator or new video.
2. API deduplicates and stores the record.
3. Intelligence layer scores it and decides whether to enqueue processing.
4. Durable job is claimed by an available remote worker.
5. Worker delegates to PeakCut.
6. Outputs and metadata are stored remotely.
7. Intelligence layer packages and ranks clips.
8. User reviews/approves in Android app.
9. Publishing adapter posts approved output when supported.
10. Performance and user feedback inform later ranking.

## Reliability requirements
- Idempotent discovery and job creation.
- Durable queue; no in-memory-only job state.
- Worker leases and retry limits.
- Explicit job states and failure reasons.
- Per-adapter timeouts and circuit breakers.
- Storage retention and cleanup.
- Database backup and restore procedure.
- No assumption of always-on free compute.

## Deployment boundary
Cloudflare or another free control-plane host may serve lightweight APIs or static app assets where compatible. Python/FFmpeg/PeakCut execution requires a separate worker environment with sufficient CPU, memory, disk and runtime duration. The project must remain functional with workers offline: jobs wait safely until a worker returns.
