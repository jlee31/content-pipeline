"""Render content/leetcode/<slug>/narration.py to <slug>/audio/<key>.wav + durations.json.
Usage (project venv, it has Kokoro): .venv/bin/python content/leetcode/common/tts.py content/leetcode/<slug>

narration.py defines LINES = [(key, text), ...] and optionally VOICE (default am_michael), SPEED (1.1)."""
import importlib.util
import json
import sys
from pathlib import Path

import soundfile as sf

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from storypipe.tts.kokoro_backend import KokoroBackend  # noqa: E402

folder = Path(sys.argv[1]).resolve()
spec = importlib.util.spec_from_file_location("narration", folder / "narration.py")
narration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(narration)

out = folder / "audio"
out.mkdir(exist_ok=True)
old = {}
if (out / "durations.json").exists():
    old = json.loads((out / "durations.json").read_text())
texts_file = out / "texts.json"
old_texts = json.loads(texts_file.read_text()) if texts_file.exists() else {}

tts = KokoroBackend({"voice": getattr(narration, "VOICE", "am_michael"), "speed": getattr(narration, "SPEED", 1.1)})
durations, texts = {}, {}
for key, text in narration.LINES:
    texts[key] = text
    wav = out / f"{key}.wav"
    if old_texts.get(key) == text and key in old and wav.exists():  # unchanged line: keep its audio
        durations[key] = old[key]
        continue
    audio, _ = tts.speak(text)
    sf.write(wav, audio, tts.sample_rate)
    durations[key] = round(len(audio) / tts.sample_rate, 3)
    print(f"{key:14s} {durations[key]:6.2f}s")
(out / "durations.json").write_text(json.dumps(durations, indent=2))
texts_file.write_text(json.dumps(texts, indent=2))
print(f"narration total {sum(durations.values()):.1f}s over {len(durations)} lines")
