// The two sounds Storydesk makes: a chime when something finishes and ui/sfx/fail.mp3 when it fails.
// The switch is in Settings.
"use strict";

const SFX = (() => {
  let ctx = null, failed = null;
  let on = true;
  try { on = localStorage.getItem("sfx") !== "0"; } catch {}

  function audio() {
    if (!ctx) ctx = new (window.AudioContext || window.webkitAudioContext)();
    if (ctx.state === "suspended") ctx.resume();
    return ctx;
  }
  // WebKit only lets a page make sound after a click or key, and a video can finish long after that
  for (const type of ["pointerdown", "keydown"]) document.addEventListener(type, () => on && audio(), true);

  async function load() {
    try {
      failed = await audio().decodeAudioData(await (await fetch("sfx/fail.mp3")).arrayBuffer());
    } catch {}
  }

  function note(freq, delay) {
    const a = audio(), t = a.currentTime + delay, o = a.createOscillator(), g = a.createGain();
    o.type = "sine";
    o.frequency.value = freq;
    g.gain.setValueAtTime(0.12, t);
    g.gain.exponentialRampToValueAtTime(0.0001, t + 0.35);
    o.connect(g).connect(a.destination);
    o.start(t);
    o.stop(t + 0.37);
  }

  const SOUNDS = {
    done: () => [659, 880].forEach((f, i) => note(f, i * 0.12)),
    fail: () => {
      if (!failed) return [392, 294].forEach((f, i) => note(f, i * 0.14));
      const a = audio(), src = a.createBufferSource(), g = a.createGain();
      g.gain.value = 0.6;
      src.buffer = failed;
      src.connect(g).connect(a.destination);
      src.start();
    },
  };

  function play(name) {
    if (!on) return;
    try { SOUNDS[name](); } catch {}
  }

  function toggle() {
    on = !on;
    try { localStorage.setItem("sfx", on ? "1" : "0"); } catch {}
    play("done");
    return on;
  }

  return { load, play, toggle, get on() { return on; } };
})();
