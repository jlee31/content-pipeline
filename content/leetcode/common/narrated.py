"""Base scene for narrated animations. Put `from common.narrated import *` in content/leetcode/<slug>/scene.py
(after adding content/leetcode/ to sys.path) and subclass NarratedScene.

    self.say("intro")   # start audio/intro.wav; the previous line is allowed to finish first
    ...animations...    # play under that line
    self.sync()         # wait for the current line to end (say() does this for you)
"""
import json
from pathlib import Path

from manimlib import *

PURE_RED = "#FF0000"
PURE_GREEN = "#00FF00"
PURE_BLUE = "#0000FF"
TRUE_C = "#2EAA5A"
FALSE_C = "#DC3C3C"
GAP = 0.35  # silence after each line


class NarratedScene(Scene):
    def setup(self):
        super().setup()
        folder = Path(type(self).construct.__code__.co_filename).resolve().parent
        self.folder = folder
        self.audio_dir = folder / "audio"
        self.images_dir = folder / "images"
        self.durations = json.loads((self.audio_dir / "durations.json").read_text())
        self.deadline = 0
        self.key = None

    def say(self, key):
        self.sync()
        self.add_sound(str(self.audio_dir / f"{key}.wav"))
        self.key = key
        self.deadline = self.time + self.durations[key] + GAP

    def sync(self):
        if self.time < self.deadline:
            self.wait(self.deadline - self.time)
        elif self.deadline and self.time > self.deadline + 0.05:
            print(f"[timing] '{self.key}' animations overran its audio by {self.time - self.deadline:.2f}s")

    def image(self, name, height=None, width=None):
        im = ImageMobject(str(self.images_dir / f"{name}.png"))
        return im.set_width(width) if width else im.set_height(height or 1)


def tile(ch, size=0.9, fill=YELLOW_C):
    """The house style for a character/number cell: yellow square, red border, black text."""
    sq = Square(side_length=size, fill_opacity=1, fill_color=fill, color=PURE_RED, stroke_width=6)
    t = Text(str(ch), color=BLACK, font_size=int(64 * size))
    t.move_to(sq)
    return VGroup(sq, t)


def tiles_for(seq, size=0.9):
    return VGroup(*[tile(c, size) for c in seq]).arrange(RIGHT, buff=0)


def complexity_card(time_val, time_note, space_val, space_note=None):
    """The closing 'Time Complexity / Space Complexity' screen, as a group to Write in."""
    t_title = Text("Time Complexity", font_size=56, color=PURE_GREEN).shift(UP * 2.3)
    t_val = Text(time_val, font_size=72).next_to(t_title, DOWN, buff=0.4)
    t_note = Text(time_note, font_size=32, color=GREY_B).next_to(t_val, DOWN, buff=0.25)
    s_title = Text("Space Complexity", font_size=56, color=PURE_GREEN).next_to(t_note, DOWN, buff=0.7)
    s_val = Text(space_val, font_size=72).next_to(s_title, DOWN, buff=0.4)
    parts = [t_title, t_val, t_note, s_title, s_val]
    if space_note:
        parts.append(Text(space_note, font_size=32, color=GREY_B).next_to(s_val, DOWN, buff=0.25))
    return VGroup(*parts)
