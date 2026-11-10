"""Runs inside .venv-tts (Chatterbox needs its own torch). One JSON request per stdin line:
{"text", "out"} -> writes a 24 kHz wav to `out`, replies {"words": [...]} timed by faster-whisper."""
import json
import os
import sys
import warnings

warnings.filterwarnings("ignore")
os.environ.setdefault("TQDM_DISABLE", "1")


def main():
    # replies go to the real stdout; everything libraries print (Python or C level) goes to stderr
    reply = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    import soundfile as sf
    import torch
    from chatterbox.tts import ChatterboxTTS
    from faster_whisper import WhisperModel

    opts = json.loads(sys.argv[1])
    model = ChatterboxTTS.from_pretrained(device="mps" if torch.backends.mps.is_available() else "cpu")
    whisper = WhisperModel(opts.get("whisper", "small.en"), device="cpu", compute_type="int8")
    for line in sys.stdin:
        req = json.loads(line)
        kw = {"exaggeration": opts.get("exaggeration", 0.5), "cfg_weight": opts.get("cfg_weight", 0.5)}
        if opts.get("voice_prompt"):
            kw["audio_prompt_path"] = opts["voice_prompt"]
        wav = model.generate(req["text"], **kw).squeeze().cpu().numpy()
        sf.write(req["out"], wav, model.sr)
        segs, _ = whisper.transcribe(req["out"], word_timestamps=True, language="en",
                                     initial_prompt=req["text"])
        words = [{"text": w.word.strip(), "start": round(w.start, 3), "end": round(w.end, 3)}
                 for s in segs for w in s.words if w.word.strip()]
        reply.write(json.dumps({"words": words, "sr": model.sr}) + "\n")
        reply.flush()


if __name__ == "__main__":
    main()
