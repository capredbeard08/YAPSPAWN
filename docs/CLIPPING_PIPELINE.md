# YAPSPAWN clipping pipeline

| Stage | Component | Current behavior |
|---|---|---|
| Acquisition | yt-dlp | Downloads supported YouTube, Twitch and Kick source URLs |
| Activity analysis | FFmpeg + YAPSPAWN | One-second audio energy and visual scene-change density rank candidate windows |
| Gaming interpretation | Not yet semantic | Current score does not understand kills, jokes, wins, fails, reactions or speech |
| Rendering | FFmpeg | Vertical 720x1280 MP4 from the highest-ranked candidate |
| Packaging | YAPSPAWN intelligence | Optional model-generated hook/caption/tags; deterministic fallback without a model |
| Storage | Neon Object Storage | S3-compatible upload and seven-day signed playback URL |
| Publishing | Postiz Public API | Upload from URL, create draft, schedule or publish; requires credentials and connected channels |

## Acceptance gates

1. yt-dlp downloads a representative source video into the worker workspace.
2. Metadata, duration and output file are verified.
3. Candidate timestamps are inside source duration.
4. The activity ranker is evaluated against manually selected gaming highlights; scores are not treated as semantic truth.
5. FFmpeg output passes ffprobe checks for duration, dimensions, audio and non-zero size.
6. Captions do not invent events; a model must receive verified transcript/context before being trusted.
7. Postiz media upload and test publishing succeed for every intended platform.
8. A completed job is playable from the phone dashboard after object-storage upload.

No job should be described as an AI-selected gaming highlight until a semantic model has been implemented and evaluated on a representative sample set.
