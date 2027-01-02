// Timed speed changes in a meme draft: `ramp: 3-5 0.5x, 9-10 2x`.
// Ranges are footage seconds into the clip at 1x. storypipe/ramp.py renders and validates them.
"use strict";
const Ramp = (() => {
  const LOW = 0.5, HIGH = 4, SHORTEST = 0.2;
  const secs = (text) => String(text).trim().split(":").reduce((total, part) => total * 60 + Number(part), 0);
  const num = (n) => String(Math.round(n * 100) / 100);

  // [{start, end, rate}] sorted by start. Malformed items are skipped; the renderer reports them.
  function parse(text) {
    return String(text || "").split(",").map((item) => item.trim()).filter(Boolean).map((item) => {
      const match = item.match(/^([\d:.]+)\s*-\s*([\d:.]+)\s+([\d.]+)x?$/i);
      return match && { start: secs(match[1]), end: secs(match[2]), rate: Number(match[3]) };
    }).filter((r) => r && Number.isFinite(r.start) && r.end > r.start && r.rate >= LOW && r.rate <= HIGH && r.rate !== 1)
      .sort((a, b) => a.start - b.start);
  }

  function format(ramps) {
    return ramps.map((r) => `${num(r.start)}-${num(r.end)} ${num(r.rate)}x`).join(", ");
  }

  // Add a range, replacing any ranges it overlaps. Throws with a message for the user.
  function add(ramps, start, end, rate) {
    if (!(end - start >= SHORTEST)) throw Error(`Speed ranges need an end at least ${SHORTEST}s after the start`);
    if (!(rate >= LOW && rate <= HIGH) || rate === 1) throw Error(`Pick a speed from ${LOW}x to ${HIGH}x`);
    const kept = ramps.filter((r) => r.end <= start || r.start >= end);
    return [...kept, { start, end, rate }].sort((a, b) => a.start - b.start);
  }

  // Output seconds (before the global speed) for footage second t.
  function output(ramps, t) {
    let out = t;
    for (const r of ramps) {
      if (r.start >= t) break;
      const span = Math.min(t, r.end) - r.start;
      out += span / r.rate - span;
    }
    return out;
  }

  // Footage second shown at output second `out` (inverse of output).
  function footage(ramps, out) {
    let at = 0, elapsed = 0;
    for (const r of ramps) {
      if (out <= elapsed + (r.start - at)) break;
      elapsed += r.start - at;
      const span = (r.end - r.start) / r.rate;
      if (out <= elapsed + span) return r.start + (out - elapsed) * r.rate;
      elapsed += span;
      at = r.end;
    }
    return at + (out - elapsed);
  }

  // Preserve the footage frame behind each output-time cue. Studio subtitles
  // already use footage time and are converted by the renderer.
  function retime(draft, before, after, oldRate, newRate) {
    const split = draft.search(/^---[ \t]*$/m);
    if (split < 0) return draft;
    function convert(stamp) {
      const time = secs(stamp);
      const next = output(after, footage(before, time * oldRate)) / newRate;
      return Math.abs(next - time) < 1e-9 ? stamp : String(Number(next.toFixed(3)));
    }
    const cue = /^([ \t]*)([\d:.]+)(?:([ \t]*-[ \t]*)([\d:.]+))?(?=[ \t]*\|[ \t]*(?:M|F|sfx|reaction|edit|fx):)/gmi;
    return draft.slice(0, split) + draft.slice(split).replace(cue, (_, indent, start, dash, end) =>
      indent + convert(start) + (end ? dash + convert(end) : ""));
  }

  function rateAt(ramps, t) {
    return ramps.find((r) => t >= r.start && t < r.end)?.rate ?? 1;
  }

  return { parse, format, add, output, footage, retime, rateAt, LOW, HIGH, SHORTEST };
})();
if (typeof module !== "undefined") module.exports = Ramp;
