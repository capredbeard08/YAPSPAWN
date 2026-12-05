# Architecture Decisions

## ADR-001: YAPSPAWN is not Syncral
YAPSPAWN is a modular creator-intelligence and clipping platform. Components are independently replaceable and communicate through stable internal contracts and durable records.

## ADR-002: Phone is control plane only
The Android app manages and monitors work. Acquisition, transcription, analysis and rendering run remotely.

## ADR-003: PostgreSQL is the source of truth
Creator records, video records, job state, review decisions and publishing metadata are persisted centrally. The initial queue is database-backed.

## ADR-004: Replace PeakCut as the planned media dependency
The target stack is yt-dlp for acquisition, a YAPSPAWN-owned gaming-aware analysis/ranking layer with optional ClipsAI assistance, FFmpeg for rendering, YAPSPAWN intelligence for packaging, and Postiz for publishing. Legacy PeakCut references are temporary migration debt, not an architectural dependency.

## ADR-005: Discovery differs from monitoring
Search providers discover new creators and videos. Feed/source adapters monitor known creators. These functions have separate interfaces and can be replaced independently.

## ADR-006: Publishing is separate
Postiz is the preferred open-source publishing candidate. Its API contract and each target platform must be verified before activation. Credentials remain server-side.

## ADR-007: Zero upfront cost is a hard constraint
Do not introduce paid hosting, paid model APIs, paid schedulers or card-dependent trials as required infrastructure. The durable queue must tolerate intermittent free compute.

## ADR-008: Build the intelligence layer, do not train a foundation model
YAPSPAWN owns orchestration, ranking logic, feedback and provider interfaces. Existing open models may provide inference; no large model runs on the phone.
