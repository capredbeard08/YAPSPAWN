import math
import struct
import wave

from app.adapters.clipping import _audio_energy


def test_audio_energy_reads_one_second_pcm_windows(tmp_path):
    path = tmp_path / "audio.wav"
    rate = 16000
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(rate)
        samples = [int(12000 * math.sin(2 * math.pi * 440 * i / rate)) for i in range(rate * 2)]
        output.writeframes(b"".join(struct.pack("<h", sample) for sample in samples))
    values = _audio_energy(path)
    assert len(values) == 2
    assert all(0.2 < value < 0.4 for value in values)
