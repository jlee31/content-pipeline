"use strict";
// Optional DOM pass: NODE_PATH=<path to jsdom 26> node --test testdata/studio-dom.test.js
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
let JSDOM;
try { ({JSDOM} = require("jsdom")); } catch (e) {
  if (e.code !== "MODULE_NOT_FOUND") throw e;
}
const editorTest = JSDOM ? test : test.skip;
const src = name => fs.readFileSync(path.join(__dirname,"../ui",name),"utf8");

async function fixture(t) {
  const page = new JSDOM(src("index.html"), {runScripts:"outside-only",url:"http://localhost/"});
  const w = page.window, calls = [];
  t.after(() => w.close());
  w.S = {data:{projects:[{video:"raw.mov", name:"Test <clip>", slug:"x"}]}};
  w.$ = (s, root = w.document) => root.querySelector(s);
  w.file = x => "/file/" + x;
  w.esc = x => String(x).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll('"',"&quot;");
  w.pausePreviews = w.releasePreviewMedia = w.poll = w.selectProject = () => {};
  w.openOverlay = (type,key) => { w.opened = [type,key]; };
  w.HTMLDialogElement.prototype.showModal = function(){this.open = true;};
  w.HTMLDialogElement.prototype.close = function(){this.open = false; this.onclose();};
  w.HTMLMediaElement.prototype.play = async () => {};
  w.HTMLMediaElement.prototype.pause = w.HTMLElement.prototype.scrollIntoView = () => {};
  w.setTimeout = fn => queueMicrotask(fn);
  const info = {duration:335.733,words:[[1,51.2,51.5,"No"],[1,51.51,51.9,"way!"],[2,64,65,"<script>"]],
    tracks:2, source:"v1", provider:"local",ready:true,scenes:[],picks:[
      {kind:"combined",start:50,end:58,score:75,visual:"one turn",speech:"no way"}]};
  const replies = {open:info,save:{draft:"studio-x-sample",srt:"sample.srt",duration:150},
    preview:{video:"preview.mp4",duration:150,effects:[]},scenes:{...info,scanned:true,scenes:[52,61.3]},
    rank:{picks:[{...info.picks[0],score:89,why:"Unexpected reversal"}]}, hooks:{hooks:["Oh no!","Why?"]}};
  w.fetch = async (_,request) => {
    const a = JSON.parse(request.body);
    if (a.do === "studio") calls.push([a.notes,JSON.parse(a.text)]);
    const op = a.do === "studio-result" ? calls.at(-1)[0] : a.notes;
    const message = a.do === "studio" && !["open","snap"].includes(op) ? "1" : JSON.stringify(replies[op]);
    return {ok:true, json:async () => ({message})};
  };
  w.eval(src("studio-timeline.js") + "\n" + src("studio.js") + "\nwindow.editor=Studio;");
  const flush = () => new Promise(r => setImmediate(r));
  const el = key => w.$("#st-"+key);
  const click = async (op, value, shiftKey = false) => {
    const b = w.$(`[data-op="${op}"]` + (value == null ? "" : `[data-value="${value}"]`));
    assert.ok(b, op);
    assert.equal(b.matches(":disabled"),false,op);
    b.dispatchEvent(new w.MouseEvent("click",{bubbles:true,shiftKey}));
    await flush();
  };
  const input = (id,value) => {
    el(id).value = value;
    el(id).dispatchEvent(new w.Event("input",{bubbles:true}));
  };
  await w.editor.open("raw.mov");
  assert.equal(el("work").disabled,false,el("status").textContent);
  return {w,el,click,input,calls,flush,replies};
}

editorTest("play, join, style, preview and save a full 2:30 cut", async t => {
  const {el,click,input,calls,w} = await fixture(t);
  input("in","0:51");
  input("out","3:21");
  await click("apply");
  assert.equal(el("total").textContent,"2:30.000");
  await click("tab","picks");
  await click("plus",0);
  assert.equal(el("total").textContent,"2:38.000");
  await click("back");
  await click("remove");
  await click("tab","style");
  input("frame","action");
  input("type","zoom_pulse");
  await click("effect");
  await click("preview");
  assert.deepEqual(calls.at(-1)[1].cuts, [{start:51,end:201}]);
  assert.deepEqual(calls.at(-1)[1].effects,[{start:0,end:1,type:"zoom_pulse"}]);
  assert.equal(calls.at(-1)[1].frame,"action");
  assert.match(el("player").src,/preview\.mp4$/);
  input("caption","New hook");
  assert.match(el("player").src,/raw\.mov$/);
  input("name","sample");
  await click("save");
  assert.equal(calls.at(-1)[1].caption,"New hook");
  assert.match(el("saved").textContent,/Show SRT/);
  await click("draft");
  assert.deepEqual(w.opened,["meme","studio-x-sample"]);
});

editorTest("phrase and Shift selection, single-word correction, explicit AI only", async t => {
  const {el,click,input,calls,w} = await fixture(t);
  assert.equal(el("lines").querySelector("script"),null);
  input("find","no way");
  assert.equal(el("hits").textContent,"1/1");
  await click("use");
  assert.equal(el("in").value,"0:50.850");
  await click("word",0);
  await click("word",1,true);
  assert.equal(el("lines").querySelectorAll(".st-selected").length,2);
  await click("word",1);
  input("word","chance!");
  input("word-in","51.55");
  input("word-out","52.2");
  await click("correct");
  assert.ok(el("lines").textContent.includes("chance!"));
  await click("tab","picks");
  await click("scenes");
  assert.match(el("picks").textContent,/2 possible/);
  assert.deepEqual(calls.map(x=>x[0]),["open","open","scenes"]);
  await click("rank");
  assert.match(el("picks").textContent,/Unexpected reversal/);
  await click("tab","style");
  await click("hooks");
  await click("hook",0);
  assert.equal(el("caption").value,"Oh no!");
  assert.equal(calls.at(-1)[1].provider,"local");
  assert.deepEqual(calls.at(-1)[1].corrections,{"1":"chance!"});
  assert.deepEqual(calls.at(-1)[1].wordTimes,{"1":[51.55,52.2]});
  await click("close");
  await w.editor.open("raw.mov");
  assert.equal(el("caption").value,"Oh no!");
  assert.ok(el("player").onerror, "media errors must remain visible after reopening");
});

editorTest("rejects bad ranges and overlapping zoom effects without submitting jobs", async t => {
  const {el,click,input,calls} = await fixture(t);
  input("out","3:21");
  await click("preview");
  assert.match(el("status").textContent,/180/);
  assert.equal(calls.length,1);
  input("out","0:10");
  await click("apply");
  await click("tab","style");
  await click("effect");
  await click("effect");
  assert.match(el("status").textContent,/separate/);
  assert.equal(el("effects").children.length,1);
  await click("editFx",0);
  input("a","1.5");
  input("b","4");
  await click("effect");
  await click("preview");
  assert.deepEqual(calls.at(-1)[1].effects,[{type:"punch_in",start:1.5,end:4}]);
});

editorTest("zoom duration uses editor millisecond precision at the eight second limit", async t => {
  const {el,click,input} = await fixture(t);
  input("out","20");
  await click("apply");
  await click("tab","style");
  input("a","8.001");
  input("b","16.002");
  await click("effect");
  assert.match(el("status").textContent,/8 seconds/);
  assert.equal(el("effects").children.length,0);
  input("b","16.001");
  await click("effect");
  assert.equal(el("effects").children.length,1);
});

editorTest("return to saved source cuts as a new version, preserving the earlier draft", async t => {
  const {w,el,click,calls,replies} = await fixture(t);
  await click("close");
  const cuts = [{start:61,end:63},{start:50,end:55}];
  replies.open = {...replies.open,changed:true,edit:{
    name:"mix", cuts, track:2, corrections:{"0":"Not"}, frame:"wide", subtitles:"pop",
    caption:"There it goes", autoPunch:true, effects:[{type:"color_pop",start:3,end:5}]
  }};
  await w.editor.open("raw.mov","studio-x-mix");
  assert.deepEqual(calls.at(-1),["open",{draft:"studio-x-mix"}]);
  assert.equal(el("name").value,"mix-v2");
  assert.equal(el("total").textContent,"0:07.000");
  assert.equal(el("track").value,"2");
  assert.match(el("lines").textContent,/Not/);
  assert.match(el("status").textContent,/later draft edits/i);
  await click("preview");
  assert.deepEqual(calls.at(-1)[1].cuts,cuts);
  assert.equal(calls.at(-1)[1].frame,"wide");
  assert.equal(calls.at(-1)[1].autoPunch,true);
  assert.equal(calls.at(-1)[1].effects[0].type,"color_pop");
});
