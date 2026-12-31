// A clip draft is a small text file (see "GTA 6 clips" in AGENTS.md). Edit's controls read and change it here;
// storypipe/meme.py reads the result, and tests/test_desk_draft.py runs one through the other.
"use strict";

const Draft = (() => {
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

  // Length of the finished video, or null while start, end or speed isn't usable.
  function timing(draft) {
    const { start = "", end = "", speed } = fields(draft);
    const rate = Number(speed || 1);
    const from = seconds(start), to = seconds(end);
    const duration = (to - from) / rate;
    if (!start || !end || !(rate >= 0.5 && rate <= 2) || !(duration > 0)) return null;
    return { start: from, end: to, rate, duration };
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

  // Everything timed under the --- line. `line` is its position there, `kind` is sfx, reaction, m, f, edit or text.
  function cues(draft) {
    return split(draft)[1].split("\n").slice(1).flatMap((raw, line) => {
      const m = raw.match(/^\s*([\d:.]+)(?:\s*-\s*([\d:.]+))?\s*\|\s*(?:(sfx|reaction|edit|m|f):)?\s*(.*?)\s*$/i);
      return m && m[4] ? [{ line, at: seconds(m[1]), end: m[2] ? seconds(m[2]) : null, kind: (m[3] || "text").toLowerCase(), value: m[4] }] : [];
    });
  }

  const cueLine = ({ at, end, kind, value }) => {
    const t = (n) => String(Math.round(Math.max(0, n) * 100) / 100);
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
  function retime(draft, { start, end, rate }) {
    const old = timing(draft);
    const next = { start: start ?? old?.start ?? 0, end: end ?? old?.end ?? 0, rate: rate ?? old?.rate ?? 1 };
    if (old) {
      const move = (t) => (old.start + t * old.rate - next.start) / next.rate;
      if (move(0) !== 0 || next.rate !== old.rate) {
        for (const cue of cues(draft).reverse()) { // last first, so taking one out leaves the other line numbers alone
          const at = move(cue.at), end = cue.end == null ? null : move(cue.end);
          draft = editCue(draft, cue.line, at > -0.005 || end > 0 ? { at, end } : null);
        }
        const { drop } = fields(draft);
        if (drop) draft = set(draft, "drop", Math.round(Math.max(0, move(seconds(drop))) * 100) / 100);
      }
    }
    draft = set(set(draft, "start", clock(next.start)), "end", clock(next.end));
    return fitDrop(next.rate === 1 ? remove(draft, "speed") : set(draft, "speed", next.rate));
  }

  // Timed things the renderer would refuse or never show, because the video ends first.
  function late(draft) {
    const t = timing(draft);
    return t ? cues(draft).filter((c) => c.at >= t.duration) : [];
  }

  return { late, split, seconds, typedNumber, clock, fields, set, remove, timing, music, cues, addCue, editCue, retime };
})();

if (typeof module !== "undefined") module.exports = Draft;
