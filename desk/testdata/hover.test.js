const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");

test("replacing a button beneath a stationary pointer stays silent", () => {
  const listeners = {}, sounds = [];
  const document = {addEventListener(type, fn) { listeners[type] = fn; }};
  const source = fs.readFileSync("ui/start.js", "utf8");
  vm.runInNewContext(source.slice(source.indexOf("let hovered"), source.indexOf("\npoll();")), {
    document, SFX: {play: name => sounds.push(name)}
  });
  function enter(button, clientX) {
    const event = {target: {closest: () => button}, clientX, clientY: 20};
    listeners.mouseover?.(event);
    listeners.mousemove?.(event);
  }
  enter({}, 10);
  enter({}, 10);
  assert.deepEqual(sounds, ["hover"]);
  enter({}, 30);
  assert.deepEqual(sounds, ["hover", "hover"]);
});
