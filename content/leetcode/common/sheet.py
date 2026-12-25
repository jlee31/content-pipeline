"""Contact sheet of a rendered video, to eyeball layout problems (overlaps, text off-screen).
Usage: .venv/bin/python content/leetcode/common/sheet.py content/leetcode/<slug>/output/<Scene>.mp4 [frames=15]
Writes <video dir>/sheet.png (3 columns, timestamps burned in) and prints its path."""
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

video = Path(sys.argv[1]).resolve()
n = int(sys.argv[2]) if len(sys.argv) > 2 else 15
dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                     "-of", "csv=p=0", str(video)]).decode())
frames = []
with tempfile.TemporaryDirectory() as tmp:
    for k in range(n):
        t = dur * (k + 0.5) / n
        out = Path(tmp) / f"{k}.png"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                        "-vf", "scale=560:-1", str(out)], check=True)
        im = Image.open(out).convert("RGB")
        ImageDraw.Draw(im).text((8, 6), f"{t:5.1f}s", fill=(255, 255, 0))
        frames.append(im)
w, h = frames[0].size
sheet = Image.new("RGB", (w * 3, h * ((n + 2) // 3)))
for k, im in enumerate(frames):
    sheet.paste(im, ((k % 3) * w, (k // 3) * h))
dest = video.parent / "sheet.png"
sheet.save(dest)
print(dest)
