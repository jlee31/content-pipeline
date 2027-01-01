// Loaded last, once every screen has registered itself.
"use strict";

// The Mac app's frameless window: the page leaves a strip at the top for the window buttons, and the app
// drags the window from it (desk/macos/StorydeskApp.swift).
const shell = window.webkit?.messageHandlers?.shell;
if (shell) {
  document.documentElement.classList.add("shell");
  shell.postMessage(JSON.stringify({ h: 30, holes: [] }));
}

let hovered = null, hoverX, hoverY;
document.addEventListener("mousemove", (e) => {
  // the board can redraw under a still pointer, and WebKit then sends the event again
  const moved = e.clientX !== hoverX || e.clientY !== hoverY;
  hoverX = e.clientX;
  hoverY = e.clientY;
  const el = e.target.closest("button");
  if (moved && el && el !== hovered && !el.disabled) SFX.play("hover");
  hovered = el;
});

poll();
setInterval(() => document.hidden || poll(), 1500);
