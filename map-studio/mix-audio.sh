#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
# Use the exact aligned film length.  The old formula (ceil + 2s) left a long
# silent tail after the voice ended.  The aligned video already includes a
# 0.12s tail for the audio fade.
DURATION="$(python - <<'PY'
import json
from pathlib import Path
import soundfile as sf
path = Path('out/caption-timing.json')
if path.exists():
    try:
        print(f"{float(json.loads(path.read_text(encoding='utf-8'))['duration']):.3f}")
        raise SystemExit(0)
    except (KeyError, ValueError, TypeError, json.JSONDecodeError):
        pass
x, s = sf.read('narration.wav')
print(f"{len(x) / s + 0.12:.3f}")
PY
)"
VOICE_SECONDS="$(ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 narration.wav)"
echo "Natural narration: ${VOICE_SECONDS}s; final timeline: ${DURATION}s (tight tail, no dead air)"
ffmpeg -y -loglevel error -i narration.wav \
  -af "loudnorm=I=-16:TP=-1.5:LRA=11,apad,atrim=duration=${DURATION}" \
  -ar 48000 -ac 2 voice.wav
SWEEP1="$(python -c "d=float('${DURATION}'); print(max(0, int(d * 280)))")"
SWEEP2="$(python -c "d=float('${DURATION}'); print(max(0, int(d * 500)))")"
BED_FADE_START="$(python -c "d=float('${DURATION}'); print(f'{max(0.0, d - 1.5):.3f}')")"
ffmpeg -y -loglevel error \
  -f lavfi -i "anoisesrc=color=pink:amplitude=0.025:duration=${DURATION}:sample_rate=48000" \
  -f lavfi -i "anoisesrc=color=white:amplitude=0.10:duration=2.4:sample_rate=48000" \
  -f lavfi -i "anoisesrc=color=white:amplitude=0.10:duration=2.8:sample_rate=48000" \
  -filter_complex \
  "[0:a]highpass=f=100,lowpass=f=650,volume=0.16,afade=t=in:st=0:d=0.6,afade=t=out:st=${BED_FADE_START}:d=1.5[bed];[1:a]highpass=f=800,lowpass=f=6500,afade=t=in:st=0:d=0.2,afade=t=out:st=1.4:d=1,volume=0.20,adelay=${SWEEP1}|${SWEEP1}[w1];[2:a]highpass=f=500,lowpass=f=5000,afade=t=in:st=0:d=0.3,afade=t=out:st=1.8:d=1,volume=0.18,adelay=${SWEEP2}|${SWEEP2}[w2];[bed][w1][w2]amix=inputs=3:duration=longest:normalize=0,alimiter=limit=0.8[sfx]" \
  -map "[sfx]" -t "${DURATION}" -ar 48000 -ac 2 ambience.wav
ffmpeg -y -loglevel error -i voice.wav -i ambience.wav \
  -filter_complex "[0:a]volume=1.0[voice];[1:a]volume=0.22[sfx];[voice][sfx]amix=inputs=2:duration=longest:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11[mix]" \
  -map "[mix]" -t "${DURATION}" -ar 48000 -ac 2 final-audio.wav
ffmpeg -y -loglevel error -i out/video.mp4 -i final-audio.wav \
  -map 0:v:0 -map 1:a:0 -c:v copy -c:a aac -b:a 192k -shortest -movflags +faststart out/engine2-final.mp4
test -s out/engine2-final.mp4
echo "FINAL_VIDEO=out/engine2-final.mp4"
