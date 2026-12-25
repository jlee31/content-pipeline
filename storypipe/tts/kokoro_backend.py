import warnings

import numpy as np

warnings.filterwarnings("ignore", module="torch")


class KokoroBackend:
    sample_rate = 24000

    def __init__(self, tts_cfg):
        from kokoro import KPipeline
        self.voice = tts_cfg["voice"]
        self.speed = tts_cfg["speed"]
        self.pipeline = KPipeline(lang_code=self.voice[0], repo_id="hexgrad/Kokoro-82M")

    def speak(self, text, *, voice=None):
        chunks, words, offset = [], [], 0.0
        for result in self.pipeline(text, voice=voice or self.voice, speed=self.speed):
            audio = result.audio.numpy()
            words += merge_tokens(result.tokens, offset)
            chunks.append(audio)
            offset += len(audio) / self.sample_rate
        return np.concatenate(chunks), words


def merge_tokens(tokens, offset):
    """Kokoro splits punctuation and symbols into their own tokens ("woman", ",").
    Glue tokens back into on-screen words using the whitespace flag."""
    words, cur = [], None
    for t in tokens:
        if cur is None:
            cur = {"text": "", "start": None, "end": None}
        cur["text"] += t.text
        if t.start_ts is not None:
            cur["start"] = cur["start"] if cur["start"] is not None else t.start_ts + offset
            cur["end"] = t.end_ts + offset
        if t.whitespace:
            words.append(cur)
            cur = None
    if cur:
        words.append(cur)
    # pure punctuation tokens with no letters attach to the previous word
    out = []
    for w in words:
        if out and not any(c.isalnum() for c in w["text"]):
            out[-1]["text"] += w["text"]
            if w["end"] is not None:
                out[-1]["end"] = w["end"]
        elif w["start"] is not None:
            out.append(w)
    return out
