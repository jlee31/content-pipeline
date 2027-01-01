// A clip draft is a small text file (see "GTA 6 clips" in AGENTS.md). Edit's controls read and change it here;
// storypipe/meme.py reads the result, and tests/test_desk_draft.py runs one through the other.
"use strict";

const Draft = (() => {
  const Speed = typeof module === "undefined" ? Ramp : require("./ramp.js");
  const SEP = /^---[ \t]*$/m;

  function split(draft) {
    const at = draft.search(SEP);
    return at < 0 ? [draft, ""] : [draft.slice(0, at), draft.slice(at)];
  }

  const seconds = (time) => String(time).split(":").reduce((total, part) => total * 60 + Number(part), 0);

  // Number from a seconds field someone is still typing. null = leave the saved value alone so "3."
  // on the way to 3.5 is not rewritten as 3 (which snaps the field on redraw).
  function typedNumber(raw) {
    const s = String(raw ?? "").trim();
    if (!s || /\.$/.test(s) || s.includes(":")) return null;
    const n = Number(s);
    return Number.isFinite(n) && n >= 0 ? n : null;
  }

  // 751.5 -> "12:31.5"
  function clock(n) {
    n = Math.round(Math.max(0, n) * 100) / 100;
    const h = Math.floor(n / 3600), m = Math.floor(n / 60) % 60;
    const s = String(Math.round((n % 60) * 100) / 100);
    const pad = (v) => (v.split(".")[0].length < 2 ? "0" + v : v);
    return h ? `${h}:${pad(String(m))}:${pad(s)}` : `${m}:${pad(s)}`;
  }

  function fields(draft) {
    return Object.fromEntries(split(draft)[0].split("\n").filter((line) => line.includes(":")).map((line) => {
      const colon = line.indexOf(":");
      return [line.slice(0, colon).trim().toLowerCase(), line.slice(colon + 1).split("  #")[0].trim()];
    }));
  }

  function set(draft, name, value) {
    const [head, body] = split(draft);
    const field = new RegExp(`^[ \\t]*${name}:[^\\r\\n]*`, "im");
    const line = `${name}: ${String(value).replace(/[\r\n]+/g, " ").trim()}`;
    return field.test(head) ? head.replace(field, () => line) + body : `${head.trimEnd()}\n${line}\n${body || "---\n"}`;
  }

  function remove(draft, name) {
    const [head, body] = split(draft);
    return head.replace(new RegExp(`^[ \\t]*${name}:[^\\r\\n]*(\\r?\\n|$)`, "gim"), "") + body;
  }

  // Where the clip sits in the recording and how long the finished video is, or null while start, end or speed
  // isn't usable. `ramps` are the parts with their own speed, in footage seconds into the clip. at() turns
  // one of those into a second of the finished video and seek() turns it back. `range` tries out new values.
  function timing(draft, range = {}) {
    const { start = "", end = "", speed, ramp } = fields(draft);
    const was = seconds(start), from = range.start ?? was, to = range.end ?? seconds(end);
    const rate = range.rate ?? Number(speed || 1), length = to - from;
    if (!start || !end || !(rate >= Speed.LOW && rate <= Speed.HIGH) || !(length > 0)) return null;
    const moved = range.start != null || range.end != null;
    const ramps = (range.ramps || Speed.parse(ramp)).map((r) => (moved ? { ...r, start: Math.max(0, r.start + was - from), end: Math.min(length, r.end + was - from) } : r))
      .filter((r) => r.end - r.start >= Speed.SHORTEST - 0.001 && r.end <= length + 0.001);
    const at = (t) => Speed.output(ramps, t) / rate;
    return { start: from, end: to, rate, length, ramps, duration: at(length), at, seek: (out) => Speed.footage(ramps, out * rate) };
  }

  // Background track: sound: + drop:, where drop is the output second the beat lands on. audio: music mutes the game.
  function music(draft, name, drop, muteGame) {
    if (!name) return ["sound", "drop", "audio"].reduce(remove, draft);
    draft = set(set(draft, "sound", name), "drop", Math.max(0, Number(drop) || 0));
    return fitDrop(muteGame ? set(draft, "audio", "music") : remove(draft, "audio"));
  }

  // storypipe refuses a beat drop outside the clip.
  function fitDrop(draft) {
    const t = timing(draft), { drop } = fields(draft);
    if (!t || !drop || seconds(drop) < t.duration) return draft;
    return set(draft, "drop", Math.floor(Math.max(0, t.duration - 0.1) * 100) / 100);
  }

  // Everything timed under the --- line. `line` is its position there, `kind` is sfx, reaction, m, f, edit, fx, sub or text.
  // Times are seconds of the finished video, except for sub (spoken words), which counts footage seconds into the clip.
  function cues(draft) {
    return split(draft)[1].split("\n").slice(1).flatMap((raw, line) => {
      const m = raw.match(/^\s*([\d:.]+)(?:\s*-\s*([\d:.]+))?\s*\|\s*(?:(sfx|reaction|edit|fx|sub|m|f):)?\s*(.*?)\s*$/i);
      return m && m[4] ? [{ line, at: seconds(m[1]), end: m[2] ? seconds(m[2]) : null, kind: (m[3] || "text").toLowerCase(), value: m[4] }] : [];
    });
  }

  const cueLine = ({ at, end, kind, value }) => {
    const exact = kind === "sub" || kind === "fx" ? 1000 : 100; // Shorts Studio times words to the millisecond
    const t = (n) => String(Math.round(Math.max(0, n) * exact) / exact);
    const prefix = kind === "text" ? "" : (/^[mf]$/.test(kind) ? kind.toUpperCase() : kind) + ": ";
    return `${t(at)}${end == null ? "" : "-" + t(end)} | ${prefix}${String(value).replace(/\s+/g, " ").trim()}`;
  };

  function addCue(draft, cue) {
    const [head, body] = split(draft);
    return `${head.trimEnd()}\n${(body || "---").trimEnd()}\n${cueLine(cue)}\n`;
  }

  // change: an object to merge into the cue, or null to take it out
  function editCue(draft, line, change) {
    const [head, body] = split(draft);
    const lines = body.split("\n");
    const cue = cues(draft).find((c) => c.line === line);
    if (!cue) return draft;
    if (change) lines[line + 1] = cueLine({ ...cue, ...change });
    else lines.splice(line + 1, 1);
    return head + lines.join("\n");
  }

  // Trim or change the speed. Effects are timed from the start of the video, so they move with the footage:
  // a sound that was on the crash stays on the crash, and one whose footage is cut off the front goes with it.
  function retime(draft, { start, end, rate, ramps }) {
    const old = timing(draft);
    const next = timing(draft, { start, end, rate, ramps }) || { start: start ?? 0, end: end ?? 0, rate: rate ?? 1, ramps: ramps || [] };
    if (old) {
      const shift = old.start - next.start; // spoken words are timed in footage, so only a new start moves them
      const move = (t, kind) => (kind === "sub" ? t + shift : next.at(old.seek(t) + shift));
      if (shift || next.rate !== old.rate || Speed.format(next.ramps) !== Speed.format(old.ramps)) {
        for (const cue of cues(draft).reverse()) { // last first, so taking one out leaves the other line numbers alone
          if (cue.kind === "sub" && !shift) continue;
          const at = move(cue.at, cue.kind), end = cue.end == null ? null : move(cue.end, cue.kind);
          draft = editCue(draft, cue.line, at > -0.005 || end > 0 ? { at, end } : null);
        }
        const { drop } = fields(draft);
        if (drop) draft = set(draft, "drop", Math.round(Math.max(0, move(seconds(drop))) * 100) / 100);
      }
    }
    draft = set(set(draft, "start", clock(next.start)), "end", clock(next.end));
    draft = next.ramps.length ? set(draft, "ramp", Speed.format(next.ramps)) : remove(draft, "ramp");
    return fitDrop(next.rate === 1 ? remove(draft, "speed") : set(draft, "speed", next.rate));
  }

  // Timed things the renderer would refuse or never show, because the video ends first.
  function late(draft) {
    const t = timing(draft);
    return t ? cues(draft).filter((c) => c.at >= (c.kind === "sub" ? t.length : t.duration)) : [];
  }

  // How long a YouTube title is once storypipe has turned its dashes into commas (clean.py, human).
  const titleLength = (title) => title.trim().replace(/(\d)\s*[\u2013\u2014]\s*(\d)/g, "$1-$2").replace(/\s*[\u2013\u2014]+\s*/g, ", ")
    .replace(/^,\s*|,\s*$/gm, "").replace(/,\s*([,.!?:;])/g, "$1").length;

  return { titleLength, late, split, seconds, typedNumber, clock, fields, set, remove, timing, music, cues, addCue, editCue, retime };
})();

if (typeof module !== "undefined") module.exports = Draft;
