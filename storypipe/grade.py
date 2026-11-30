"""Color grades for gameplay clips: preset looks as ffmpeg filter chains, or any .cube LUT.

`grade <clip|folder> [--look a,b,...]` writes output/cuts/graded/<stem>/<look>.mp4 per look (audio copied) plus
grid.mp4: every look side by side, labelled, to pick a favourite.
"""
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

LOOKS = {
    "original": "null",
    # "4K CC" edit look: denoise, big-radius unsharp = local contrast/clarity, crushed blacks,
    # bright warm highlights, then fine sharpening. Three strengths.
    "cc-light": "hqdn3d=1.5:1.5:3:3,unsharp=13:13:0.6:5:5:0,"
                "curves=all='0/0 0.12/0.06 0.5/0.5 0.88/0.94 1/1',eq=saturation=1.2,cas=0.5:planes=1",
    "cc": "hqdn3d=2:2:4:4,unsharp=13:13:1.0:5:5:0,unsharp=7:7:0.5:5:5:0,"
          "curves=all='0/0 0.15/0.04 0.5/0.5 0.85/0.97 1/1',colorbalance=rh=0.05:bh=-0.05,"
          "eq=saturation=1.35,cas=0.8:planes=1",
    "cc-strong": "hqdn3d=2.5:2.5:5:5,unsharp=13:13:1.3:5:5:0,unsharp=7:7:0.8:5:5:0,"
                 "curves=all='0/0 0.15/0.04 0.5/0.52 0.8/0.97 1/1',colorbalance=rh=0.08:bh=-0.08,"
                 "eq=saturation=1.5:contrast=1.05,cas=0.9:planes=1",
}


def look_filter(look):
    """Filter chain for a preset name or a path to a .cube LUT."""
    if look in LOOKS:
        return LOOKS[look]
    if look.endswith(".cube") and Path(look).exists():
        return f"lut3d=file='{look}'"
    raise SystemExit(f"unknown look '{look}': {', '.join(LOOKS)} or a .cube file")


def look_name(look):
    return Path(look).stem if look.endswith(".cube") else look


def encode(src, dest, vf, length=None, extra_inputs=(), complex_graph=False):
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(src)]
    for x in extra_inputs:
        cmd += ["-i", str(x)]
    if length:
        cmd += ["-t", f"{length:.2f}"]
    cmd += (["-filter_complex", vf, "-map", "[out]", "-map", "0:a?"] if complex_graph else ["-vf", vf])
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac",
            "-movflags", "+faststart", str(dest)]
    subprocess.run(cmd, check=True)
    return dest


def apply(src, dest, look, length=None):
    """One graded copy of src."""
    return encode(src, dest, look_filter(look), length)


def label_png(text, path, w, h=44):
    img = Image.new("RGBA", (w, h), (0, 0, 0, 150))
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 28)
    except OSError:
        font = ImageFont.load_default()
    ImageDraw.Draw(img).text((14, 7), text.upper(), font=font, fill="white")
    img.save(path)
    return path


def grid(src, dest, looks, length=None, tile=(640, 360), cols=3):
    """Every look on the same clip in one labelled grid video (audio from the clip)."""
    tw, th = tile
    rows = -(-len(looks) // cols)
    with tempfile.TemporaryDirectory() as tmp:
        labels = [label_png(look_name(lk), Path(tmp) / f"{i}.png", tw) for i, lk in enumerate(looks)]
        parts = [f"[0:v]scale={tw}:{th},split={len(looks)}" + "".join(f"[s{i}]" for i in range(len(looks)))]
        for i, lk in enumerate(looks):
            parts.append(f"[s{i}]{look_filter(lk)}[g{i}];[g{i}][{i + 1}:v]overlay=0:0[t{i}]")
        cells = [f"{(i % cols) * tw}_{(i // cols) * th}" for i in range(len(looks))]
        blank = rows * cols - len(looks)
        if blank:
            parts.append(f"color=black:s={tw}x{th}[pad]")
        ins = "".join(f"[t{i}]" for i in range(len(looks))) + ("[pad]" if blank else "")
        if blank:
            cells.append(f"{(len(looks) % cols) * tw}_{(len(looks) // cols) * th}")
        parts.append(f"{ins}xstack=inputs={len(looks) + (1 if blank else 0)}:layout={'|'.join(cells)}"
                     f":fill=black:shortest=1[out]")
        return encode(src, dest, ";".join(parts), length, labels, complex_graph=True)


def run(cfg, target, looks=None, length=None):
    """Grade a clip or every .mp4/.mov/.mkv in a folder with each look, plus a comparison grid each."""
    looks = looks or list(LOOKS)
    target = Path(target)
    clips = sorted(p for p in target.iterdir() if p.suffix.lower() in (".mp4", ".mov", ".mkv")) \
        if target.is_dir() else [target]
    out_root = cfg["cuts_dir"] / "graded"
    for clip in clips:
        out = out_root / clip.stem
        for lk in looks:
            apply(clip, out / f"{look_name(lk)}.mp4", lk, length)
        grid(clip, out / "grid.mp4", looks, length)
        print(f"graded {clip.name}: {len(looks)} looks -> {out}/ (grid.mp4 to compare)")
