// Every screen is a string of HTML built from the board. morph() changes only what differs, so a poll every
// second and a half never restarts a playing video, moves the scroll position or eats what someone is typing.
"use strict";

function morph(el, html) {
  if (el._html === html) return;
  el._html = html;
  const next = document.createElement("template");
  next.innerHTML = html;
  morphChildren(el, next.content);
}

// a removed video keeps downloading unless its source goes too
function releaseMedia(el) {
  for (const media of [el, ...el.querySelectorAll("video, audio")]) {
    if (!media.pause) continue;
    media.pause();
    media.removeAttribute("src");
    media.load();
  }
}
function dropNode(node) {
  if (node.nodeType === 1) releaseMedia(node);
  node.remove();
}

function morphChildren(el, from) {
  const key = (n) => (n.nodeType === 1 ? n.dataset.k || n.id : "");
  const keyed = new Map([...el.childNodes].filter(key).map((n) => [key(n), n]));
  let at = el.firstChild;
  for (const want of [...from.childNodes]) {
    const k = key(want);
    let have = k ? keyed.get(k) : at;
    while (!k && have && key(have)) have = have.nextSibling; // keyed nodes only match their own key
    if (have && have.nodeName === want.nodeName && have.nodeType === want.nodeType) {
      if (have !== at) el.insertBefore(have, at);
      else at = at.nextSibling;
      if (k) keyed.delete(k);
      morphNode(have, want);
    } else el.insertBefore(want, at);
  }
  while (at) {
    const rest = at.nextSibling;
    dropNode(at);
    at = rest;
  }
}

function morphNode(have, want) {
  if (have.nodeType !== 1) {
    if (have.data !== want.data) have.data = want.data;
    return;
  }
  // data-live: a script moves this element (a playhead, a drag handle), so leave its style alone
  const live = "live" in want.dataset;
  // a field keeps what was typed until the board has a new value for it
  const before = fieldValue(have);
  for (const { name } of [...have.attributes]) if (!want.hasAttribute(name) && !(live && name === "style")) have.removeAttribute(name);
  for (const { name, value } of [...want.attributes]) {
    if (have.getAttribute(name) !== value && !(live && name === "style")) have.setAttribute(name, value);
  }
  if (have.nodeName === "TEXTAREA") {
    if (have.defaultValue !== want.defaultValue) have.defaultValue = want.defaultValue;
  } else morphChildren(have, want);
  const after = fieldValue(have);
  if (before === after || after == null) return;
  if (have.type === "checkbox" || have.type === "radio") have.checked = after;
  else if (have.value !== after) have.value = after;
}

// what the HTML says a field holds, as opposed to what it holds now
function fieldValue(el) {
  if (el.nodeName === "TEXTAREA") return el.defaultValue;
  if (el.nodeName === "INPUT") return el.type === "checkbox" || el.type === "radio" ? el.hasAttribute("checked") : el.getAttribute("value") ?? "";
  if (el.nodeName === "SELECT") return (el.querySelector("option[selected]") || el.querySelector("option"))?.value ?? "";
  return null;
}
