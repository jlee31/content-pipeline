// Click sounds: starting a job plays ui/sfx/retro-arcade-button.wav, a failure plays ui/sfx/fail.mp3; everything else is a small
// synthesized blip. Toggle with ♪ SFX in the top bar.
"use strict";

const SFX = (() => {
  let ctx = null;
  const buffers = {}; // role -> AudioBuffer
  let on = true;
  try { on = localStorage.getItem("sfx") !== "0"; } catch {}

  const FILES = { shoot: "sfx/retro-arcade-button.wav", fail: "sfx/fail.mp3" }; // role -> bundled file; other roles are synthesized
  const VOL = { shoot: 0.5, fail: 0.6 };

  function audio() {
    if (!ctx) ctx = new (window.AudioContext || window.webkitAudioContext)();
    if (ctx.state === "suspended") ctx.resume();
    return ctx;
  }

  async function load() {
    for (const [role, url] of Object.entries(FILES)) {
      if (buffers[role] !== undefined) continue;
      buffers[role] = null;
      try {
        const data = await (await fetch(url)).arrayBuffer();
        buffers[role] = await audio().decodeAudioData(data);
      } catch {}
    }
  }

  // tiny synth: an 8-bit-ish blip
  function blip(f0, f1, dur, type = "square", vol = 0.06, delay = 0) {
    const a = audio();
    const t = a.currentTime + delay;
    const o = a.createOscillator();
    const g = a.createGain();
    o.type = type;
    o.frequency.setValueAtTime(f0, t);
    o.frequency.exponentialRampToValueAtTime(f1, t + dur);
    g.gain.setValueAtTime(vol, t);
    g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    o.connect(g).connect(a.destination);
    o.start(t);
    o.stop(t + dur + 0.02);
  }

  const SYNTH = {
    click: () => blip(880, 660, 0.05),
    hover: () => blip(1400, 1300, 0.02, "square", 0.012),
    tab: () => { blip(660, 660, 0.05); blip(990, 990, 0.07, "square", 0.06, 0.05); },
    open: () => blip(300, 900, 0.09, "triangle", 0.09),
    close: () => blip(900, 300, 0.08, "triangle", 0.07),
    arm: () => { blip(400, 1200, 0.25, "sawtooth", 0.05); },
    shoot: () => { blip(220, 40, 0.18, "sawtooth", 0.12); blip(1800, 200, 0.06, "square", 0.05); },
    boom: () => blip(120, 30, 0.6, "sine", 0.4),
    slap: () => blip(200, 80, 0.12, "square", 0.1),
    win: () => [523, 659, 784, 1047].forEach((f, i) => blip(f, f, 0.09, "square", 0.06, i * 0.08)),
    fail: () => [392, 330, 262].forEach((f, i) => blip(f, f * 0.97, 0.14, "square", 0.06, i * 0.12)),
  };

  let lastHover = 0;
  function play(role, force) {
    if (!on && !force) return;
    try {
      if (role === "hover") {
        if (performance.now() - lastHover < 60) return;
        lastHover = performance.now();
      }
      const buf = buffers[role];
      if (buf) {
        const a = audio();
        const src = a.createBufferSource();
        const g = a.createGain();
        g.gain.value = VOL[role] ?? 0.5;
        src.buffer = buf;
        src.connect(g).connect(a.destination);
        src.start();
      } else SYNTH[role]?.();
    } catch {}
  }

  function toggle() {
    on = !on;
    try { localStorage.setItem("sfx", on ? "1" : "0"); } catch {}
    if (on) play("click");
    return on;
  }

  return { load, play, toggle, get on() { return on; } };
})();
