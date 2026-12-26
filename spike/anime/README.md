# animeStudio animation spike (scratch, not wired into the app)

Goal: find out if the open source engine [denerFernandes/animeStudio](https://github.com/denerFernandes/animeStudio) can give Engine 3 richer stick-figure motion on the free GitHub Actions ubuntu runner (CPU only, no GPU).

This folder is a self-contained proof. Nothing in `backend/` or `mobile/` uses it.

## What is here

| File | Purpose |
|---|---|
| `stick.toon.json` | Hand-written stick-figure rig: hips, spine, head, two arm chains (shoulder, elbow, hand), two leg chains (hip, knee, foot), IK on hands and feet, eyebrow/eye/mouth switches, blink and breathe behaviours. |
| `stick.scene.json` | 10 s portrait 1080x1920 @ 30 fps clip: 3 pull-ups with easing, a hang (tired face), drop-off, walk-off with a stride-matched walk clip. Three caption layers (`MOTIVATION`, `DISCIPLINE`, `HELL NAH`) timed to beats with opacity tracks. Glow filter on the actor. |
| `stick70.scene.json` | Same scene with `duration: 70` for a full 70 s render-time probe. |
| `remotion/` | Same scene as a Remotion composition (`ToonComposition` + `toonMetadata`). |
| `fonts/` | DejaVu Sans fonts used by the captions (resvg needs a font file; the runner also has fonts-dejavu-core). |

## Commands

```bash
cd spike/anime
npm ci
npx @anime-studio/cli validate stick.scene.json
npx @anime-studio/cli render stick.scene.json --time 1.2 --fonts fonts -o out/frame.png
npx @anime-studio/cli video stick.scene.json -o out/toon.mp4 --fonts fonts --workers 2 --crf 18
npx remotion browser ensure
npx remotion render remotion/index.tsx StickPullup out/remotion.mp4 --codec=h264 --crf=18
```

Needs Node.js 22+ and ffmpeg. `toon video` renders each frame with resvg in Node worker threads and pipes PNG frames to ffmpeg: it needs **no browser and no GPU**.

## Measured on GitHub Actions `ubuntu-24.04` (4 vCPU, Node 22.23.5)

| Step | Time |
|---|---|
| apt install ffmpeg + fonts + fontconfig | 29 s |
| `npm ci` (all packages) | 5 s |
| `toon video` 10 s clip, 300 frames, 2 workers, CRF 18 | 15 s |
| `toon video` 70 s probe, 2100 frames, 4 workers, CRF 18 | 80 s (two runs: 79 s, 84 s) |
| `remotion browser ensure` (headless shell) | 2-3 s |
| Remotion still (1 frame) | 13 s |
| Remotion 10 s render, 300 frames | 32 s |

Install weight: `node_modules` is about 30 MB for `@anime-studio/core` + `cli` + `rigid`. Adding `remotion`, `@remotion/cli`, `@anime-studio/remotion`, `react` and `react-dom` makes it about 250 MB, and Remotion's Chrome Headless Shell adds about 243 MB in `node_modules/.remotion`.

Local VM (2 vCPU, no fontconfig): `toon video` 10 s clip took 35.7 s (119 ms/frame). Remotion could not start there because Chrome needs system libraries such as `libnspr4.so`; the GitHub runner has them.

## How Engine 3 would feed it

1. Keep the Kokoro voice work. After the audio is cut, we already have each beat's start time and length in seconds (same values used for the `.srt`).
2. Our worker writes one `scene.json` per video from the script beats: actors (stick rigs), script actions with `at` = beat start time, `duration` = beat length, `ease` (or spring) per action, and `walkTo` for walks. Caption layers are created per caption chunk, with `layers.<id>.opacity` tracks keyed at beat start/end.
3. Render with `npx @anime-studio/cli video scene.json -o video.mp4 --mute --workers 4` (or render PNG frames), then mux our existing `mix.wav` with `ffmpeg -c:v copy -c:a aac -shortest`. The existing 64-75 s check stays in `rules.py`.
4. The worker workflow needs a setup-node step and `npm ci` for the spike package; no Chrome is needed if we use `toon video`.

Remotion works on the runner too, but it is about twice as slow as `toon video` for this clip and adds a 243 MB browser. Use it only if we want React overlays in the same timeline.
