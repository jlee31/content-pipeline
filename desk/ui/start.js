// Loaded last, once every screen has registered itself.
"use strict";

// The Mac app's frameless window: the page leaves a strip at the top for the window buttons, and the app
// drags the window from it (desk/macos/StorydeskApp.swift).
const shell = window.webkit?.messageHandlers?.shell;
if (shell) {
  document.documentElement.classList.add("shell");
  shell.postMessage(JSON.stringify({ h: 30, holes: [] }));
}

let hovered = null;
document.addEventListener("mouseover", (e) => {
  const el = e.target.closest("button");
  if (el && el !== hovered && !el.disabled) SFX.play("hover");
  hovered = el;
});

poll();
setInterval(() => document.hidden || poll(), 1500);
