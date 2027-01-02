"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const Ramp = require("../ui/ramp.js");

test("output and footage invert across slow and fast ranges", () => {
  const ramps = Ramp.parse("6-8 2x, 2-4 0.5x");
  assert.deepEqual(ramps.map((r) => r.start), [2, 6]);
  assert.equal(Ramp.output(ramps, 10), 11);
  for (const t of [0, 1.5, 2, 3.3, 4, 5, 6.5, 8, 9.9]) {
    assert.ok(Math.abs(Ramp.footage(ramps, Ramp.output(ramps, t)) - t) < 1e-9, `t=${t}`);
  }
  assert.equal(Ramp.rateAt(ramps, 3), 0.5);
  assert.equal(Ramp.rateAt(ramps, 5), 1);
});

test("adding a range replaces the ones it overlaps and writes the header format", () => {
  let ramps = Ramp.parse("1-3 0.5x, 5-6 2x");
  ramps = Ramp.add(ramps, 2.5, 4, 1.5);
  assert.equal(Ramp.format(ramps), "2.5-4 1.5x, 5-6 2x");
  assert.throws(() => Ramp.add(ramps, 7, 7.1, 0.5), /0.2s/);
  assert.throws(() => Ramp.add(ramps, 7, 8, 1), /speed/);
});

test("normal-speed 1x ranges are dropped when reading a draft", () => {
  assert.deepEqual(Ramp.parse("2-4 0.5x, 20-28 1x, 30-32 2x").map((r) => [r.start, r.end, r.rate]),
    [[2, 4, 0.5], [30, 32, 2]]);
  assert.deepEqual(Ramp.parse("20-28 1.0x"), []);
});

test("the editor's header matches what the renderer parses", () => {
  assert.equal(Ramp.format(Ramp.parse("0:02-0:06.5 2X")), "2-6.5 2x");
});

test("changing speed keeps dialogue and effects on their footage frames", () => {
  const fast = Ramp.parse("0-109.5 1.5x");
  const draft = "caption_seconds: 3\n---\n75.92 | F: look at this\n107.64 | reaction: son.png\n0:03 | sfx: boom.mp3\n3-6 | sub: words\n";
  assert.equal(Ramp.retime(draft, [], fast, 1, 1),
    "caption_seconds: 3\n---\n50.613 | F: look at this\n71.76 | reaction: son.png\n2 | sfx: boom.mp3\n3-6 | sub: words\n");
  const partial = Ramp.parse("2-4 0.5x");
  const cue = "---\n2-8 | reaction: x.png\n6 | M: hey\n";
  const changed = Ramp.retime(cue, partial, [], 1, 2);
  assert.equal(changed, "---\n1-3 | reaction: x.png\n2 | M: hey\n");
  assert.equal(Ramp.retime(changed, [], partial, 2, 1), cue);
});

test("fast presets round-trip through the draft and preview", () => {
  for (const rate of [2.5, 3, 3.5, 4]) {
    const ramps = Ramp.parse(Ramp.format(Ramp.add([], 0, 4, rate)));
    assert.equal(Ramp.rateAt(ramps, 1), rate);
    assert.ok(Math.abs(Ramp.output(ramps, 4) - 4 / rate) < 1e-9);
  }
  assert.throws(() => Ramp.add([], 0, 4, 4.1), /speed/);
});
