# YAPSPAWN

Phone-operated creator intelligence and clipping control plane. It discovers creators, tracks channels, queues video jobs, delegates processing to PeakCut and routes approved clips to PeakCut's connected social accounts.

## Included
- Android-installable PWA.
- FastAPI API and PostgreSQL creator/job store.
- PeakCut adapter for discovery, creator follow, clipping and publishing.
- Optional YouTube Data API search.
- Creator ranking and optional OpenAI-compatible packaging model.
- Remote worker and optional rising-upload monitor.
- Docker Compose and GitHub Actions checks.

## Configure
1. Copy backend/.env.example to backend/.env.
2. Set strong unique APP_TOKEN, WORKER_TOKEN and POSTGRES_PASSWORD.
3. Set PEAKCUT_BASE_URL to a PeakCut server reachable from the API and worker (do not use localhost unless PeakCut runs in the same container).
4. Set PEAKCUT_COOKIE to your authenticated PeakCut session cookie header. Keep it server-side; never commit it.
5. Configure PeakCut's own AI provider. YAPSPAWN's optional model can remain unset.
6. From repository root run: docker compose --env-file backend/.env -f backend/docker-compose.yml up --build.

Open the server in Android Chrome, enter APP_TOKEN, then install from the browser menu. For a temporary HTTPS address without buying a domain, start the optional tunnel profile with docker compose --profile tunnel --env-file backend/.env -f backend/docker-compose.yml up --build; read the generated trycloudflare.com URL from the tunnel logs. Quick Tunnels are temporary and not a permanent production host.

## Operating boundary
The phone is a control device, not a video worker. If PeakCut only runs inside Termux on the phone, a remote cloud worker cannot reach its localhost address. Put PeakCut and the worker on a shared reachable host/network before remote processing.

No paid host or paid model is a required dependency. This does not create unlimited free compute: jobs queue while workers are offline. Free compute limits, storage and uptime must be verified before promising 24/7 service.

This is a private single-owner deployment foundation, not a public multi-user SaaS. Before public launch, add per-user tenancy, secret encryption/rotation, Alembic migrations, backups, rate limits and a security review.
