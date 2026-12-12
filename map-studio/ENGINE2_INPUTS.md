# Engine 2 — repeatable documentary inputs

The checked-in Amazon/Sahara film remains the default. To render a different documentary, run **Actions → Engine 2 render → Run workflow** and paste a complete JSON film specification into `film_spec_json`.

Use `film-spec.example.json` as the starting template. The input must contain:

- `topic`: documentary subject/title.
- `narration`: the complete factual voiceover script (at least 20 words).
- `film`: visual timeline data consumed by the map engine: canvas size, fps, base duration, camera keyframes and scene layers.

The workflow validates the input before generating audio. Invalid or incomplete inputs fail before the expensive TTS step. Word-level Whisper timestamps drive captions. Camera keyframes and timed layer boundaries are scaled together to fit the generated narration; narration is never sped up.

Supported scene layer types: `country`, `zone`, `icon`, `label`, `title`, `ring`, `wind`, `arrow`, `pulse`, `counter`, `grade`, `source`.

Important: the renderer does not yet invent researched scenes from a topic. Each new documentary needs a matching camera/layer plan in the JSON. This prevents a new voiceover from being paired with unrelated Amazon visuals.
