"""Resolve caption fonts so Mac paths in config.yaml still work on Linux agents."""
from pathlib import Path

# Preferred stand-ins when a configured Mac font file is missing (Cloud Agent / Linux CI).
_FALLBACKS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)


def resolve(path):
    """Return path if it exists, else a bundled system font. Empty/None stays empty."""
    if not path:
        return path
    p = Path(path)
    if p.is_file():
        return str(p)
    for candidate in _FALLBACKS:
        if Path(candidate).is_file():
            return candidate
    return str(p)


def resolve_cfg(cfg):
    """Rewrite missing font paths in a loaded config in place."""
    memes = cfg.get("memes") or {}
    for key in ("font", "beat_font", "edit_font"):
        if key in memes:
            memes[key] = resolve(memes[key])
    captions = cfg.get("captions") or {}
    if "font" in captions:
        captions["font"] = resolve(captions["font"])
    return cfg
