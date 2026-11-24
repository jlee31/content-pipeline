"""Draws the 1024px app icon: the ▞ mark on a dark grid, crimson. Run with the project .venv (Pillow)."""
import sys

from PIL import Image, ImageDraw, ImageFilter

S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
pad, r = 100, 185
d.rounded_rectangle((pad, pad, S - pad, S - pad), r, fill=(14, 12, 20, 255), outline=(70, 30, 45, 255), width=6)
grid = Image.new("RGBA", (S, S), (0, 0, 0, 0))
g = ImageDraw.Draw(grid)
for x in range(pad, S - pad, 64):
    g.line((x, pad, x, S - pad), fill=(244, 63, 94, 22), width=2)
    g.line((pad, x, S - pad, x), fill=(244, 63, 94, 22), width=2)
mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle((pad, pad, S - pad, S - pad), r, fill=255)
img.paste(grid, (0, 0), Image.composite(grid, Image.new("RGBA", (S, S)), mask))
c, b = (244, 63, 94, 255), 190  # the ▞ quadrants
glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
gd = ImageDraw.Draw(glow)
for box in [(S // 2 - b - 10, S // 2 - b - 10, S // 2 - 10, S // 2 - 10), (S // 2 + 10, S // 2 + 10, S // 2 + b + 10, S // 2 + b + 10)]:
    gd.rectangle(box, fill=c)
img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(40)))
img.alpha_composite(glow)
d.rectangle((pad + 6, pad + 6, S - pad - 6, pad + 14), fill=(244, 63, 94, 200))  # the window-edge strip
img.save(sys.argv[1])
