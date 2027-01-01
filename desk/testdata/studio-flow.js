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
    await until(()=>get('[data-a="project"][data-v="x"]'),"project card");
    get('[data-a="project"][data-v="x"]').click();
    if (!get('[data-a="studio"]')) get('[data-a="step"][data-v="moments"]').click();
    await until(()=>get('[data-a="studio"]'),"Studio button");
    get('[data-a="studio"]').click();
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
    await until(()=>op("draft"),"save to Edit");
    op("draft").click();
    await until(()=>get("#caption"),"the clip in Edit");
    assert.equal(get("#caption").value,"Watch this");
    const type = (selector, value) => {
      get(selector).value = value;
      get(selector).dispatchEvent(new w.Event("input", {bubbles:true}));
    };
    const saved = () => w.eval('draftOf(pickedClip())');
    const original = saved();
    assert.match(original,/fx:zoom_pulse/);

    // the other editors get what's on screen, saved or not
    const requestBefore = w.fetch;
    let sent;
    w.fetch = (url,opts) => {
      if (url !== "/api/act") return requestBefore(url,opts);
      const body = JSON.parse(opts.body);
      if (body.do.startsWith("meme-open-")) sent = body;
      return Promise.resolve(new Response("{}"));
    };
    type("#caption-seconds","2.5");
    assert.match(saved(),/^caption_seconds: 2.5$/m);
    get('[data-a="menu"][data-v="clip"]').click();
    get('[data-a="openEdited"][data-v="meme-open-capcut"]').click();
    assert.equal(sent.do,"meme-open-capcut");
    assert.ok(sent.key && !sent.key.includes("/"));
    assert.equal(JSON.parse(sent.text).draft,saved());
    type("#caption-seconds","");
    assert.equal(saved(),original);

    // a part with its own speed
    await until(()=>w.eval("previews[pickedClip().id]?.src || previews[pickedClip().id]?.error"),"clip preview");
    w.eval("S.editTab = 'trim'; setRamps(Ramp.add([], 0, 1, 0.5)); render()");
    assert.match(saved(),/^ramp: 0-1 0.5x$/m);
    get('[data-a="rampRemove"]').click();
    assert.ok(!/^ramp:/m.test(saved()));
    w.fetch = requestBefore;
    get('[data-a="studio"]').click();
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
