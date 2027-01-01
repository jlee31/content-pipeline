"use strict";
// Run the embedded board in an isolated DOM. The Go test serves the real HTTP
// routes over stdin/stdout, including the Python and FFmpeg workers.
const { JSDOM } = require("jsdom");
const readline = require("node:readline");
const assert = require("node:assert/strict");
const vm = require("node:vm");

const pending = [];
const replies = readline.createInterface({input:process.stdin});
replies.on("line", line => pending.shift()(JSON.parse(line)));
async function request(path, options = {}) {
  const data = await new Promise(resolve => {
    pending.push(resolve);
    process.stdout.write(JSON.stringify({path, body:options.body || ""}) + "\n");
  });
  return new Response(data.body, {status:data.code});
}
async function exercise() {
  const dom = new JSDOM(await (await request("/")).text(),
    {url:"http://127.0.0.1:7790/",runScripts:"outside-only",pretendToBeVisual:true});
  const w = dom.window;
  const get = selector => w.document.querySelector(selector);
  const op = name => get(`#studio-dialog [data-op="${name}"]`);
  const until = async (check, step) => {
    const deadline = Date.now()+15000;
    while (!check()) {
      const err = get("#st-status.st-error")?.textContent;
      if (err || Date.now()>deadline) throw Error(step + " failed. " + (err || get("#st-status")?.textContent || ""));
      await new Promise(resolve=>setTimeout(resolve,25));
    }
  };
  try {
    w.localStorage.setItem("sfx","0");
    w.fetch = (path,options) => path.startsWith("sfx/") ? Promise.resolve(new Response("")) : request(path,options);
    w.HTMLDialogElement.prototype.showModal = function(){ this.open = true; };
    w.HTMLDialogElement.prototype.close = function(){ this.open = false; this.onclose?.(); };
    w.HTMLMediaElement.prototype.pause = w.HTMLMediaElement.prototype.load = w.HTMLElement.prototype.scrollIntoView = () => {};
    w.HTMLMediaElement.prototype.play = async () => {};
    for (const node of w.document.scripts) {
      const file = await request(new URL(node.src).pathname);
      assert.equal(file.status,200);
      vm.runInContext(await file.text(), dom.getInternalVMContext(), {filename:node.src});
    }
    await until(()=>get("#rec.ok"),"initial board");
    get('[data-tab="clips"]').click();
    await until(()=>get('[data-project="x"]'),"clips list");
    get('[data-project="x"]').click();
    await until(()=>get("#bb-actions [data-studio]"),"project toolbar");
    get("#bb-actions [data-studio]").click();
    await until(()=>get("#st-work") && !get("#st-work").disabled, "recording");
    assert.equal(get("#st-out").value,"0:03.000");
    get("#st-in").value="0:01.5";
    get("#st-out").value="0:02.5";
    op("apply").click();
    op("repeat").click();
    get("#st-in").value="0";
    get("#st-out").value="1";
    op("apply").click();
    assert.equal(get("#st-total").textContent,"0:02.000");
    get('[data-op="tab"][data-value="style"]').click();
    get("#st-caption").value="Watch this";
    get("#st-frame").value="wide";
    get("#st-type").value="zoom_pulse";
    op("effect").click();
    get("#st-name").value="board-flow";
    op("preview").click();
    await until(()=>get("#st-player").src.includes("meme-preview/studio-"),"vertical preview");
    const video = new URL(get("#st-player").src).pathname;
    assert.equal((await request(video)).status,200);
    op("save").click();
    await until(()=>op("draft"),"save to Clip to Edit");
    assert.ok(get('[data-open="meme"][data-key="studio-x-board-flow"]'));
    op("draft").click();
    await until(()=>get("#meme-draft"),"board draft");
    const requestBefore = w.fetch;
    let sent;
    w.fetch = (url,opts) => {
      if (url !== "/api/act") return requestBefore(url,opts);
      sent = JSON.parse(opts.body);
      return Promise.resolve(new Response("{}"));
    };
    const field = get("#meme-draft"), saved = field.value;
    field.value += "\n0 | UNSAVED";
    get('[data-meme-tool="meme-open-capcut"]').click();
    assert.equal(sent.do,"meme-open-capcut");
    assert.ok(sent.key && !sent.key.includes("/"));
    assert.equal(JSON.parse(sent.text).draft,field.value);
    field.value = saved;
    w.fetch = requestBefore;
    assert.match(get("#meme-draft").value,/fx:zoom_pulse/);
    const seconds = get("#meme-caption-seconds");
    const draft = get("#meme-draft");
    const original = draft.value;
    seconds.value = "5";
    seconds.dispatchEvent(new w.Event("input", {bubbles:true}));
    assert.match(draft.value, /^caption_seconds: 5$/m);
    draft.value = draft.value.replace("caption_seconds: 5", "caption_seconds: 2.5");
    draft.dispatchEvent(new w.Event("input", {bubbles:true}));
    assert.equal(seconds.value, "2.5");
    seconds.value = "";
    seconds.dispatchEvent(new w.Event("input", {bubbles:true}));
    assert.equal(draft.value, original);
    await until(()=>get("#meme-preview-player")?.src.includes("meme-preview"),"joined source preview");
    get("[data-studio-draft]").click();
    await until(()=>get("#st-name")?.value==="board-flow-v2","reopen");
    assert.equal(get("#st-cuts").children.length,2);
    assert.equal(get("#st-caption").value,"Watch this");
    assert.equal(get("#st-frame").value,"wide");
    assert.equal(get("#st-effects").children.length,1);
    assert.equal(get("#st-total").textContent,"0:02.000");
  } finally {
    dom.window.close();
  }
}
exercise().then(()=>process.exit(0)).catch(error=>{ console.error(error); process.exit(1); });
