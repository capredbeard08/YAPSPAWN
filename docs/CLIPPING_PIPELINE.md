# YAPSPAWN clipping pipeline

## Component responsibilities

| Stage | Component | Responsibility |
|---|---|---|
| Acquisition | yt-dlp | Resolve supported source URLs, inspect metadata, download source media |
| Transcription | WhisperX / faster-whisper (optional worker profile) | Timestamped speech and speaker/context signals |
| Candidate generation | ClipsAI (optional) + YAPSPAWN analyzers | Suggest candidate ranges; ClipsAI is not assumed to detect game events |
| Gaming ranking | YAPSPAWN | Combine transcript context, audio peaks/reactions, scene changes and visual activity |
| Rendering | FFmpeg | Trim, normalize, crop/reframe to vertical output and verify media |
| Packaging | YAPSPAWN intelligence | Hook, caption, tags and description with deterministic fallback |
| Publishing | Postiz | Schedule/publish to verified connected platform accounts |

## Acceptance gates

1. yt-dlp downloads a representative source video into persistent storage.
2. Metadata and duration are verified; invalid/empty files are rejected.
3. Candidate timestamps are within media duration and preserve enough lead-in/lead-out context.
4. Candidate quality is manually reviewed across a varied gaming sample set.
5. FFmpeg output passes ffprobe checks for duration, dimensions, audio and non-zero size.
6. Captions do not invent events and are generated from verified transcript/context.
7. Postiz test publishing succeeds for each intended platform before enabling automation.

No production job may be marked complete before all required stages succeed.
