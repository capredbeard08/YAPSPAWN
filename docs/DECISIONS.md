# Architecture Decisions

## ADR-001: YAPSPAWN is not Syncral
YAPSPAWN is a modular creator-intelligence and clipping platform. It does not inherit Syncral's pipeline, assumptions or implementation. Components are independently replaceable and communicate through the YAPSPAWN API and durable records.

## ADR-002: Phone is control plane only
The Android app manages and monitors work. Media acquisition, transcription, analysis and rendering run remotely. Avoid large media downloads and local model inference on the phone.

## ADR-003: PostgreSQL is the initial source of truth
Creator records, video records, job state, review decisions and publishing metadata are persisted centrally. The initial queue is database-backed to avoid requiring Redis before scale demonstrates a need.

## ADR-004: PeakCut is retained pending inspection
The existing PeakCut installation is valuable prior work. Do not reinstall, replace or duplicate it until its actual repository, capabilities, API and runtime are inspected. Integrate through an adapter.

## ADR-005: Discovery differs from monitoring
Search providers discover new creators and videos. Feed/source adapters monitor known creators. The two functions have separate interfaces and can be replaced independently.

## ADR-006: Publishing is a separate subsystem
Inspect PeakCut publishing first. Postiz remains an optional candidate, not a mandatory dependency. Keep platform credentials server-side and use supported authorisation flows.

## ADR-007: Zero upfront cost is a hard constraint
Do not introduce paid hosting, paid model APIs, paid schedulers or card-dependent trials as required infrastructure. Free tiers and community compute must be verified against current limits. A free worker may be intermittent; the durable queue must tolerate that.

## ADR-008: Build the intelligence layer, do not train a foundation model
YAPSPAWN owns its orchestration, ranking logic, feedback loop and provider interfaces. Existing open models may provide inference. No assumption that a large model must run continuously or on the phone.
