"""Stage 3: script.json -> voice.wav + words.json (word-level timestamps)."""
import numpy as np
import soundfile as sf

from storypipe.config import read_json, write_json
from storypipe.tts import get_backend


def run(cfg, d):
    script = read_json(d / "script.json")
    tts = get_backend(cfg)
    sr = tts.sample_rate
    pieces = [(script["title"], cfg["tts"]["title_pause"])]
    pieces += [(p, cfg["tts"]["paragraph_pause"]) for p in script["paragraphs"]]

    audio, words, t = [], [], 0.0
    title_end = None
    for i, (text, pause) in enumerate(pieces):
        clip, ws = tts.speak(text)
        for w in ws:
            words.append({"text": w["text"], "start": round(w["start"] + t, 3), "end": round(w["end"] + t, 3)})
        audio += [clip, np.zeros(int(pause * sr), dtype=np.float32)]
        t += len(clip) / sr + pause
        if i == 0:
            title_end = round(t, 3)
        print(f"  [{i + 1}/{len(pieces)}] {t:6.1f}s  {text[:60]}")

    sf.write(d / "voice.wav", np.concatenate(audio), sr)
    write_json(d / "words.json", {"duration": round(t, 3), "title_end": title_end, "words": words})
    lo, hi = cfg["length"]["min"], cfg["length"]["max"]
    flag = "" if lo <= t <= hi else f"  ** OUTSIDE {lo}-{hi}s TARGET **"
    print(f"voice: {t:.1f}s, {len(words)} words{flag}")
