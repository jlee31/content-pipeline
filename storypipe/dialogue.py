"""Timed Kokoro dialogue for gameplay clips."""
import hashlib
import math
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import soundfile as sf

from storypipe.tts.kokoro_backend import KokoroBackend
from storypipe.voice import resolve_voice


def synthesize(cfg, cues, duration, dest):
    """Place each line at its output timestamp. Return subtitle windows for the same audio."""
    cache = cfg["work_dir"] / "meme-preview" / "voices"
    cache.mkdir(parents=True, exist_ok=True)
    rate = KokoroBackend.sample_rate
    pipelines = {}
    subtitles = []
    with sf.SoundFile(dest, "w", samplerate=rate, channels=1) as track:
        for start, speaker, text in sorted(cues):
            voice = resolve_voice(cfg, "male" if speaker == "M" else "female")
            spoken = text.replace("’", "'")
            key = f"{voice}\n{cfg['tts']['speed']}\n{spoken}"
            path = cache / (hashlib.sha256(key.encode()).hexdigest() + ".wav")
            if not path.exists():
                if voice[0] not in pipelines:
                    pipelines[voice[0]] = KokoroBackend({**cfg["tts"], "voice": voice})
                audio, _ = pipelines[voice[0]].speak(spoken, voice=voice)
                # Remove Kokoro's lead-in so speech starts where the editor marked it.
                active = np.flatnonzero(np.abs(audio) > 0.005)
                if not len(active):
                    raise SystemExit(f"No speech for {speaker} at {start:g}s. Try another line.")
                audio = audio[max(0, active[0] - rate // 50):active[-1] + rate // 20]
                with NamedTemporaryFile(dir=cache, suffix=".wav", delete=False) as tmp:
                    temporary = Path(tmp.name)
                try:
                    sf.write(temporary, audio, rate)
                    temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)
            audio, _ = sf.read(path, dtype="float32")
            offset = round(start * rate)
            if offset < track.tell():
                earliest = math.ceil(track.tell() / rate * 100) / 100
                raise SystemExit(f"{speaker} at {start:g}s overlaps the previous line. Move it to {earliest:g}s or later.")
            end = (offset + len(audio)) / rate
            if end > duration:
                raise SystemExit(f"{speaker} at {start:g}s ends at {end:.2f}s. Move it earlier or extend the clip.")
            track.seek(offset)
            track.write(audio)
            subtitles.append((start, end, speaker, text))
    return subtitles
