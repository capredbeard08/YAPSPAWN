# YAPSPAWN

YAPSPAWN is a modular creator-intelligence and video-clipping platform operated from an Android app while discovery, coordination, processing and storage run remotely.

It is intentionally **not** a linear video factory. Independent services communicate through a central API and durable job records.

## Product boundaries
- **Discovery:** find and monitor creator accounts and their new uploads.
- **Intelligence:** rank creators, videos and candidate clips; generate packaging metadata; learn from review outcomes.
- **Production:** delegate video processing to the existing PeakCut installation through a replaceable worker adapter.
- **Publishing:** connect social accounts through replaceable platform integrations; do not assume one scheduler is mandatory.
- **Control:** Android app for configuration, monitoring, review and approvals.

## Current implementation
The first backend slice provides PostgreSQL-backed creator records, a durable video-processing job queue, a worker claim endpoint with lease semantics, and health/readiness endpoints.

External integrations are deliberately adapter-based and are not represented as complete until individually tested.

## Architecture
See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/DECISIONS.md](docs/DECISIONS.md).

## Local backend development
1. Copy \`.env.example\` to \`.env\` inside the backend directory.
2. Set a PostgreSQL connection URL and a long random worker token.
3. Install dependencies from \`backend/requirements.txt\`.
4. Run the API from the backend directory:

\`\`\`bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
\`\`\`

The API creates initial tables on startup for this prototype. A migration system will replace startup table creation before production deployment.

## Zero-cost operating constraint
The project targets ₦0 upfront. The control plane and heavy video workers are separate because serverless application hosting cannot be assumed to provide long-running Python/FFmpeg compute. No paid hosting, paid API, or card-dependent trial is a required dependency.

Free compute availability, limits and uptime must be verified before promising continuous processing.

## Security
- Never commit credentials, access tokens, cookies or \`.env\` files.
- Worker endpoints require a separate worker token.
- Social account credentials must be stored server-side, encrypted at rest, and never shipped in the Android app.
- Keep repository and third-party integration permissions to the minimum required.
