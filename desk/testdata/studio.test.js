"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { Timeline, stamp, parseTime, searchWords, wordRange } = require("../ui/studio-timeline.js");

test("a 150 second edit survives trim, reorder and replay", () => {
  const t = new Timeline(335.733, 0);
  t.replace({start:parseTime("00:51"),end:parseTime("3:21")});
  assert.equal(t.total,150);
  t.append({start:322.5,end:329});
  t.move(-1);
  assert.equal(t.cuts[0].start,322.5);
  assert.equal(t.active,0);
  t.repeat();
  assert.equal(t.total,163);
  t.replace({start:318,end:324});
  assert.equal(t.cuts[0].start,322.5);
  t.remove();
  assert.equal(t.total,156.5);
  assert.throws(()=>t.append({start:10,end:60}),/180/);
  assert.throws(()=>t.replace({start:9,end:350}));
  assert.equal(t.total,156.5);
  assert.equal(stamp(59.9999),"1:00.000");
  assert.equal(parseTime("1:02:03.123"),3723.123);
  for (const v of ["-1","1e2","","1:60","0:","NaN"]) assert.throws(()=>parseTime(v));
});

test("search finds a phrase across lines, ignores punctuation and stops at long pauses", () => {
  const words = [[1, .1,.4,"Don't"],[2,.5,.9,"stop!"],[2,4,5,"now"],[3,5,6,"stop!"]];
  assert.deepEqual(searchWords(words, "DON’T stop"), [[0,1]]);
  assert.deepEqual(searchWords(words, "stop now"), []);
  assert.deepEqual(searchWords(words, "stop"), [[1,1],[3,3]]);
  assert.deepEqual(wordRange(words,1,0,6), {start:0,end:1.35});
  assert.deepEqual(wordRange(words,3,3,6), {start:4.65,end:6});
});

test("safe edit boundaries and reversible operations",()=>{
  const t=new Timeline(10,9.9);
  assert.deepEqual(t.current, {start:2,end:10});
  assert.throws(()=>t.replace({start:1,end:1.1}));
  assert.throws(()=>t.replace({start:NaN,end:2}));
  for(let i=0;i<11;i++) t.repeat();
  assert.throws(()=>t.repeat(),/12/);
  t.undo();
  assert.equal(t.cuts.length,11);
  assert.equal(t.outputTime(4),82);
});
