"""Chatterbox TTS (Resemble AI, MIT). Lives in .venv-tts because it pins an older torch, so it runs as
a long-lived worker process. Word timings come from faster-whisper on the generated audio."""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import soundfile as sf

from storypipe.config import ROOT

PYTHON = ROOT / ".venv-tts" / "bin" / "python"


class ChatterboxBackend:
    sample_rate = 24000

    def __init__(self, tts_cfg):
        if not PYTHON.exists():
            raise SystemExit("Chatterbox needs .venv-tts (see README: Other TTS)")
        opts = tts_cfg.get("chatterbox", {})
        if opts.get("voice_prompt"):
            opts = {**opts, "voice_prompt": str(ROOT / opts["voice_prompt"])}
        self.tmp = Path(tempfile.mkdtemp(prefix="chatterbox-"))
        self.proc = subprocess.Popen(
            [str(PYTHON), str(Path(__file__).with_name("chatterbox_worker.py")), json.dumps(opts)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.n = 0

    def speak(self, text):
        self.n += 1
        out = self.tmp / f"{self.n}.wav"
        self.proc.stdin.write(json.dumps({"text": text, "out": str(out)}) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            raise SystemExit("chatterbox worker died (see output above)")
        audio, sr = sf.read(out, dtype="float32")
        assert sr == self.sample_rate, sr
        return audio, json.loads(line)["words"]

    def close(self):
        """Stop the worker (it holds the model in memory; batch would otherwise leave one running per story)."""
        if self.proc.poll() is None:
            self.proc.stdin.close()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass
