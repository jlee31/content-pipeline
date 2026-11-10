"""TTS backends. Each one implements speak(text) -> (audio float32 @ SAMPLE_RATE, words),
where words are [{"text", "start", "end"}] in seconds relative to that audio."""


def get_backend(cfg):
    name = cfg["tts"]["backend"]
    if name == "kokoro":
        from storypipe.tts.kokoro_backend import KokoroBackend
        return KokoroBackend(cfg["tts"])
    if name == "chatterbox":
        from storypipe.tts.chatterbox_backend import ChatterboxBackend
        return ChatterboxBackend(cfg["tts"])
    raise SystemExit(f"unknown tts backend '{name}'")
