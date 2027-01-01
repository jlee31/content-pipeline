// All editing is in source seconds. Effect times and the preview player use sequence seconds.
"use strict";
const StudioTimeline = (() => {
  const ms = n => Math.round(n * 1000) / 1000;
  const length = cuts => ms(cuts.reduce((n, c) => n + (c.end - c.start), 0));
  const pad = n => String(n).padStart(2, "0");

  function stamp(n) {
    const ticks = Math.round(n * 1000);
    return `${Math.floor(ticks/60000)}:${pad(Math.floor(ticks/1000) % 60)}.${String(ticks % 1000).padStart(3, "0")}`;
  }

  function parseTime(value) {
    const text = value.trim();
    const parts = text.split(":").map(Number);
    if (!/^(?:\d+:){0,2}\d+(?:\.\d+)?$/.test(text) || parts.slice(1).some(x => x >= 60)) {
      throw Error("Use seconds or a time like 1:23.500.");
    }
    return ms(parts.reduce((n, x) => n * 60 + x, 0));
  }

  class Timeline {
    constructor(duration, start = 0) {
      if (duration < .5) throw Error("The recording must be at least half a second long.");
      this.duration = ms(duration);
      const end = ms(Math.min(this.duration, Math.max(0, start) + 8));
      this.cuts = [{start: ms(Math.max(0, end - 8)), end}];
      this.active = 0;
      this.history = [];
    }
    get current() { return this.cuts[this.active]; }
    get total() { return length(this.cuts); }
    outputTime(t) {
      return ms(length(this.cuts.slice(0, this.active)) + Math.min(Math.max(t, this.current.start), this.current.end) - this.current.start);
    }
    set(cuts, active = this.active) {
      if (cuts.length < 1 || cuts.length > 12) throw Error("Keep between 1 and 12 cuts.");
      if (cuts.some(({start, end}) => !Number.isFinite(start + end) || start < 0 || end > this.duration || ms(end - start) < .5)) {
        throw Error(`Use at least 0.5s within the recording (0:00 to ${stamp(this.duration)}).`);
      }
      if (length(cuts) > 180) throw Error("The sequence can be up to 180 seconds long.");
      if (JSON.stringify(cuts) === JSON.stringify(this.cuts) && active === this.active) return;
      this.history.push({cuts:this.cuts, active:this.active});
      if (this.history.length > 60) this.history.shift();
      this.cuts = cuts;
      this.active = active;
    }
    replace(cut) { this.set(this.cuts.map((v, i) => i === this.active ? cut : v)); }
    append(cut) { this.set([...this.cuts, cut], this.cuts.length); }
    repeat() {
      const next = this.cuts.slice();
      next.splice(this.active + 1, 0, {...this.current});
      this.set(next, this.active + 1);
    }
    move(delta) {
      const i = this.active + delta;
      if (i < 0 || i >= this.cuts.length) return;
      const next = this.cuts.slice();
      [next[i], next[this.active]] = [next[this.active], next[i]];
      this.set(next, i);
    }
    remove() {
      const next = this.cuts.filter((_, i) => i !== this.active);
      this.set(next, Math.min(this.active, next.length - 1));
    }
    undo() {
      const prev = this.history.pop();
      if (prev) Object.assign(this, prev);
    }
  }

  const tokens = text => text.toLowerCase().replace(/['’]/g, "").match(/[\p{L}\p{N}]+/gu) || [];
  function searchWords(words, query) {
    const wanted = tokens(query);
    if (!wanted.length) return [];
    const list = words.flatMap((w, i) => tokens(w[3]).map(text => ({text, i})));
    const matches = [];
    for (let p = 0; p <= list.length - wanted.length; p++) {
      if (wanted.every((v, j) => list[p+j].text === v &&
          (!j || words[list[p+j].i][1] - words[list[p+j-1].i][2] <= 2))) {
        matches.push([list[p].i, list[p+wanted.length-1].i]);
      }
    }
    return matches;
  }

  function wordRange(words, first, last, duration) {
    const a = Math.min(first, last), b = Math.max(first, last);
    const end = ms(Math.min(duration, Math.max(.5, words[b][2] + .45)));
    return {start: ms(Math.max(0, Math.min(end - .5, words[a][1] - .35))), end};
  }
  return { Timeline, stamp, parseTime, searchWords, wordRange, ms };
})();
if (typeof module !== "undefined") module.exports = StudioTimeline;
