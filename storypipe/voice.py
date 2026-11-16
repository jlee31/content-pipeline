"""Stage 3: script.json -> voice.wav + words.json (word-level timestamps)."""
import subprocess

import numpy as np
import soundfile as sf

from storypipe.config import read_json, write_json
from storypipe.tts import get_backend


def resolve_voice(cfg, wanted):
    """Script header `voice:` may be an alias from tts.voices (male/female) or a backend voice name."""
    if not wanted:
        return cfg["tts"]["voice"]
    return cfg["tts"].get("voices", {}).get(wanted.lower(), wanted)


def length_range(cfg, story):
    """Target seconds: the script's `length: 90-150` header, else config length."""
    return story.get("length") or (cfg["length"]["min"], cfg["length"]["max"])


def speed_up(path, factor):
    """Time-stretch the narration in place (pitch kept), for the sped-up-voice style."""
    tmp = path.with_suffix(".tmp.wav")
    tempo = []
    while factor > 2:  # atempo takes at most 2 per stage
        tempo.append("atempo=2")
        factor /= 2
    tempo.append(f"atempo={factor}")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(path), "-af", ",".join(tempo), str(tmp)], check=True)
    tmp.replace(path)


def run(cfg, d):
    script = read_json(d / "script.json")
    story = read_json(d / "story.json")
    voice = resolve_voice(cfg, story.get("voice"))
    backend = story.get("tts") or cfg["tts"]["backend"]
    tts = get_backend({**cfg, "tts": {**cfg["tts"], "voice": voice, "backend": backend}})
    sr = tts.sample_rate
    pieces = [(script["title"], cfg["tts"]["title_pause"])]
    pieces += [(p, cfg["tts"]["paragraph_pause"]) for p in script["paragraphs"]]

    audio, words, t = [], [], 0.0
    title_end = None
    try:
        for i, (text, pause) in enumerate(pieces):
            clip, ws = tts.speak(text)
            for w in ws:
                words.append({"text": w["text"], "start": round(w["start"] + t, 3), "end": round(w["end"] + t, 3)})
            audio += [clip, np.zeros(int(pause * sr), dtype=np.float32)]
            t += len(clip) / sr + pause
            if i == 0:
                title_end = round(t, 3)
            print(f"  [{i + 1}/{len(pieces)}] {t:6.1f}s  {text[:60]}")
    finally:
        getattr(tts, "close", lambda: None)()  # a worker-backed TTS holds its model until closed

    sf.write(d / "voice.wav", np.concatenate(audio), sr)
    speed = story.get("speed") or cfg["tts"].get("playback", 1)
    if speed != 1:
        speed_up(d / "voice.wav", speed)
        t, title_end = t / speed, round(title_end / speed, 3)
        words = [{**w, "start": round(w["start"] / speed, 3), "end": round(w["end"] / speed, 3)} for w in words]
    write_json(d / "words.json", {"duration": round(t, 3), "title_end": title_end, "words": words})
    lo, hi = length_range(cfg, story)
    flag = "" if lo <= t <= hi else f"  ** OUTSIDE {lo}-{hi}s TARGET **"
    print(f"voice: {backend}/{voice}{f' x{speed}' if speed != 1 else ''}, {t:.1f}s, {len(words)} words{flag}")
