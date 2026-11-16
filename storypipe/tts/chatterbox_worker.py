"""Runs inside .venv-tts (Chatterbox needs its own torch). One JSON request per stdin line:
{"text", "out"} -> writes a 24 kHz wav to `out`, replies {"words": [...]} timed by faster-whisper.

Long inputs are split into sentence chunks of at most MAX_CHARS: Chatterbox's attention memory grows with
input length, and a whole 400-word paragraph on MPS was taking 30 GB. The MPS cache is released after
every chunk."""
import json
import os
import re
import sys
import warnings

warnings.filterwarnings("ignore")
os.environ.setdefault("TQDM_DISABLE", "1")

MAX_CHARS = 250


def chunks(text, limit=MAX_CHARS):
    """Sentences packed into pieces of at most `limit` chars (a single longer sentence stays whole)."""
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    out, cur = [], ""
    for s in sentences:
        if cur and len(cur) + 1 + len(s) > limit:
            out.append(cur)
            cur = s
        else:
            cur = f"{cur} {s}".strip()
    if cur:
        out.append(cur)
    return out


def main():
    # replies go to the real stdout; everything libraries print (Python or C level) goes to stderr
    reply = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    import numpy as np
    import soundfile as sf
    import torch
    from chatterbox.tts import ChatterboxTTS
    from faster_whisper import WhisperModel

    opts = json.loads(sys.argv[1])
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    model = ChatterboxTTS.from_pretrained(device=device)
    whisper = WhisperModel(opts.get("whisper", "small.en"), device="cpu", compute_type="int8")
    gap = np.zeros(int(0.12 * model.sr), dtype=np.float32)  # short breath between chunks
    for line in sys.stdin:
        req = json.loads(line)
        kw = {"exaggeration": opts.get("exaggeration", 0.5), "cfg_weight": opts.get("cfg_weight", 0.5)}
        if opts.get("voice_prompt"):
            kw["audio_prompt_path"] = opts["voice_prompt"]
        parts = []
        for piece in chunks(req["text"]):
            with torch.inference_mode():
                wav = model.generate(piece, **kw).squeeze().cpu().numpy().astype(np.float32)
            parts += [wav, gap]
            if device == "mps":
                torch.mps.empty_cache()
        sf.write(req["out"], np.concatenate(parts[:-1]), model.sr)
        segs, _ = whisper.transcribe(req["out"], word_timestamps=True, language="en",
                                     initial_prompt=req["text"])
        words = [{"text": w.word.strip(), "start": round(w.start, 3), "end": round(w.end, 3)}
                 for s in segs for w in s.words if w.word.strip()]
        reply.write(json.dumps({"words": words, "sr": model.sr}) + "\n")
        reply.flush()


if __name__ == "__main__":
    main()
