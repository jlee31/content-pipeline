// Embedded in Storydesk. The modal stays mounted across board polls.
"use strict";
const Studio = (() => {
  const { Timeline, stamp, parseTime, searchWords, wordRange, ms } = StudioTimeline;
  const fxNames = {punch_in:"Punch in", zoom_in:"Zoom in", zoom_pulse:"Zoom pulse", color_pop:"Color pop",
    bw_moment:"Black & white", vignette:"Vignette", flash:"Flash"};
  const zoom = t => ["punch_in","zoom_in","zoom_pulse"].includes(t);
  const options = names => Object.entries(names).map(([k,v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join("");
  const button = (op, text, value = "", attrs = "") =>
    `<button class="btn" data-op="${op}" data-value="${esc(value)}" ${attrs}>${esc(text)}</button>`;
  const dlg = () => $("#studio-dialog");
  const el = id => $("#st-" + id);
  let current;

  async function post(payload) {
    const response = await fetch("/api/act", {
      method: "POST", headers: {"Content-Type":"application/json"}, body: JSON.stringify(payload)
    });
    const result = await response.json();
    if (!response.ok) throw Error(result.error || response.statusText);
    return result.message || "";
  }

  function shell(project) {
    return `<header class="st-row st-head">
      <h2 id="st-title">Shorts Studio</h2><span class="st-project">${esc(project.name)}</span>
      <span id="st-info"></span><div class="st-fill"></div>
      ${button("close", "Close", "", 'aria-label="Close Shorts Studio"')}
    </header>
    <fieldset id="st-work" disabled>
      <section class="st-main">
        <div class="st-row st-monitor">
          ${button("source","Recording")}${button("result","9:16 preview")}
          <span class="st-fill"></span><span id="st-clock" class="st-time"></span>
        </div>
        <div id="st-screen"><video id="st-player" controls playsinline preload="metadata"></video></div>
        <div id="st-rail" aria-label="Seek in recording"><div id="st-marks"></div><i id="st-cursor"></i></div>
        <div class="st-row st-trim">
          <label>In<input id="st-in" autocomplete="off" aria-label="Source start"></label>
          ${button("mark","Set in","in",'title="Use recording playhead (I)"')}
          <label>Out<input id="st-out" autocomplete="off" aria-label="Source end"></label>
          ${button("mark","Set out","out",'title="Use recording playhead (O)"')}
          ${button("apply","Apply")}${button("play","▶ Play cut")}
        </div>
        <div class="st-row st-controls">
          <h3>Sequence</h3><span id="st-total" class="st-time"></span><div class="st-fill"></div>
          ${button("new","+ Cut")}${button("repeat","Replay")}${button("undo","Undo")}
        </div>
        <div id="st-cuts"></div>
        <div class="st-row st-controls">
          ${button("back","←","",'aria-label="Move cut earlier"') }${button("forward","→","",'aria-label="Move cut later"')}
          ${button("remove","Remove")}<span class="st-fill"></span>${button("snap","Snap to words")}
        </div>
      </section>
      <section class="st-side">
        <div class="st-row st-tabs" aria-label="Editor tools">
          ${button("tab","Transcript","words")}${button("tab","Clip picks","picks")}${button("tab","Style & FX","style")}
        </div>
        <section class="st-tab" id="st-words">
          <div id="st-audio" class="st-row"></div>
          <div id="st-search" class="st-row">
            <input id="st-find" type="search" placeholder="Find a phrase…" aria-label="Search transcript">
            <span id="st-hits"></span>${button("hit","↑",-1,'aria-label="Previous match"')}${button("hit","↓",1,'aria-label="Next match"')}
          </div>
          <p id="st-word-tip" class="st-note">Click a word, then Shift-click the last word. Select a time to take the whole line.</p>
          <div id="st-lines" class="st-scroll"></div>
          <div id="st-selection" hidden>
            <div class="st-row"><span id="st-span" class="st-time"></span><span class="st-fill"></span>
              ${button("use","Use range")}${button("add","+ Append")}</div>
            <div id="st-fix">
              <div class="st-row">
                <input id="st-word" maxlength="90" aria-label="Correct selected word" placeholder="Clear to hide this word">
                ${button("correct","Correct word")}${button("restore","Restore")}
              </div>
              <div class="st-row">
                <label>Word in<input id="st-word-in" autocomplete="off"></label>
                <label>Word out<input id="st-word-out" autocomplete="off"></label>
                ${button("audition","▶ Listen")}
              </div>
            </div>
          </div>
        </section>
        <section class="st-tab st-scroll" id="st-picks" hidden></section>
        <section class="st-tab st-scroll" id="st-style" hidden>
          <h3>Picture & subtitles</h3>
          <div class="st-grid">
            <label>Framing<select id="st-frame">${options({center:"Center crop", action:"Follow action", wide:"Full width · blurred fill", left:"Left crop", right:"Right crop"})}</select></label>
            <label>Color<select id="st-cc">${options({"":"Original",natural:"Natural",punchy:"Punchy",warm:"Warm",crisp:"Crisp",ultra:"Ultra"})}</select></label>
            <label>Spoken words<select id="st-subtitles">${options({highlight:"Highlight each word",pop:"Pop one word",plain:"Plain phrases",off:"Off"})}</select></label>
            <label>Hook style<select id="st-captionStyle">${options({auto:"Automatic",white:"White",badge:"Badge",tweet:"Tweet"})}</select></label>
          </div>
          <p id="st-sub-note" class="st-note"></p>
          <label>Opening hook<input id="st-caption" maxlength="140" placeholder="Optional on-screen line"></label>
          <div class="st-row">${button("hooks","Suggest 5 hooks")}<small class="st-ai"></small></div>
          <div id="st-hooks"></div>
          <h3>Timed effects</h3>
          <label class="st-row"><input type="checkbox" id="st-autoPunch">Auto punch-in on audio peaks</label>
          <p class="st-note">Times follow the finished sequence. Moving cuts leaves effects at the same times.</p>
          <div class="st-row st-fx">
            <select id="st-type" aria-label="Choose effect">${options(fxNames)}</select>
            <label>From (s)<input id="st-a" value="0" inputmode="decimal"></label>
            <label>To (s)<input id="st-b" value="1" inputmode="decimal"></label>
          </div>
          <div class="st-row">${button("at","At playhead")}${button("effect","+ Add effect")}${button("cancelFx","Cancel","","hidden")}</div>
          <div id="st-effects"></div>
        </section>
      </section>
      <footer class="st-row">
        <div class="st-row" id="st-saved"></div><span class="st-fill"></span>
        <label>Draft name<input id="st-name" maxlength="60" placeholder="my-clip" autocomplete="off"></label>
        ${button("preview","▶ Fast preview")}<button class="btn primary" data-op="save">Save to Clip to Edit</button>
      </footer>
    </fieldset>
    <div class="st-row st-status"><span id="st-status" role="status"></span><span class="st-fill"></span>
      ${button("cancel","Cancel job","","hidden")}</div>`;
  }

  const op = name => $("[data-op='" + name + "']", dlg());
  function status(text, error = false) {
    el("status").textContent = text;
    el("status").classList.toggle("st-error", error);
  }
  const failure = error => status(error.message || String(error), true);

  class Editor {
    constructor(project) {
      this.project = project;
      this.track = 1;
      this.corrections = {1:{}, 2:{}};
      this.timings = {1:{}, 2:{}};
      this.versions = {};
      this.effects = [];
      this.hooks = [];
      this.tab = "words";
    }
    get video() { return el("player"); }
    get changes() { return this.corrections[this.track]; }
    get wordTimes() { return this.timings[this.track]; }
    get words() {
      return this.info.words.map(([group,a,b,text],i) =>
        [group,...(this.wordTimes[i] || [a,b]),this.changes[i] ?? text]);
    }
    spec() {
      const design = Object.fromEntries(["frame","cc","subtitles","captionStyle","caption","name"].map(k => [k,el(k).value.trim()]));
      return {...design, cuts:this.line.cuts, source:this.info.source, provider:this.info.provider,
        track:this.track, corrections:this.changes, wordTimes:this.wordTimes, transcriptId:this.info.transcriptId,
        autoPunch:el("autoPunch").checked, effects:this.effects};
    }

    async run(action, data, message) {
      if (this.busy) return;
      this.busy = true;
      el("work").disabled = true;
      dlg().setAttribute("aria-busy","true");
      status(message);
      try {
        const reply = await post({do:"studio", key:this.project.video, notes:action, text:JSON.stringify(data)});
        if (action === "open" || action === "snap") return JSON.parse(reply);
        this.job = reply;
        op("cancel").hidden = false;
        for (;;) {
          await new Promise(r => setTimeout(r, 450));
          const out = await post({do:"studio-result", key:this.project.video, text:this.job});
          if (out) return JSON.parse(out);
        }
      } finally {
        this.busy = false;
        this.job = "";
        el("work").disabled = !this.info;
        dlg().removeAttribute("aria-busy");
        op("cancel").hidden = true;
        status("");
      }
    }

    async load(start, draft) {
      const info = await this.run("open", draft ? {draft} : {}, "Reading recording and cached transcript…");
      this.line = new Timeline(info.duration, start);
      if (info.edit) {
        const edit = info.edit;
        this.line.set(edit.cuts, 0);
        this.line.history = [];
        this.track = edit.track;
        this.corrections[this.track] = edit.corrections || {};
        this.timings[this.track] = edit.wordTimes || {};
        this.effects = edit.effects || [];
        for (const k of ["frame","cc","subtitles","captionStyle","caption"]) {
          if (edit[k] != null) el(k).value = edit[k];
        }
        el("autoPunch").checked = !!edit.autoPunch;
        this.drawEffects();
      }
      this.info = info;
      el("work").disabled = false;
      el("info").textContent = stamp(this.line.duration);
      if (info.edit) {
        const base = info.edit.name.replace(/-v[0-9]+$/, "").slice(0, 54);
        const used = new Set((S.data.memes || []).map(m => m.id));
        let n = 2;
        while (used.has(`studio-${this.project.slug}-${base}-v${n}`)) n++;
        el("name").value = base + "-v" + n;
      } else el("name").value = "cut-" + Math.round(this.line.current.start * 1000);
      this.video.ontimeupdate = () => this.timeupdate();
      this.video.onloadedmetadata = () => {
        this.video.currentTime = this.targetTime;
        this.timeupdate();
      };
      this.video.onerror = () => {
        if (dlg().open && this.loaded) status(this.previewing ? "Couldn’t play this preview." :
          "WebKit can’t play this recording directly. Set a range and use Fast preview.", true);
      };
      this.refreshSpeech();
      this.showTab(info.edit ? "style" : this.info.words.length ? "words" : "picks");
      this.drawSequence();
      this.showVideo(false, this.line.current.start);
      if (info.edit) status(info.changed ?
        "Opened the original Studio cut. Later draft edits are only in the existing file. Save to make a new version." :
        "Opened the saved Studio cut. Save to make a new version.", info.changed);
      else status("I and O mark the recording. Fast preview renders all cuts together.");
    }

    showVideo(preview, time) {
      if (preview && !this.preview) return;
      const video = this.video;
      this.stopAt = 0;
      video.pause();
      this.targetTime = time;
      const path = preview ? this.preview : this.project.video;
      if (this.loaded !== path) {
        this.loaded = path;
        video.src = file(path);
      } else if (video.readyState) video.currentTime = time;
      this.previewing = preview;
      op("source").setAttribute("aria-pressed", !preview);
      op("result").setAttribute("aria-pressed", preview);
      el("rail").hidden = preview;
      this.timeupdate();
    }
    timeupdate() {
      const t = this.video.currentTime;
      const duration = this.previewing ? this.line.total : this.line.duration;
      el("clock").textContent = stamp(t) + " / " + stamp(duration);
      el("cursor").style.left = (100 * t / duration) + "%";
      if (this.stopAt && t >= this.stopAt) {
        this.video.pause();
        this.stopAt = 0;
      }
    }
    invalidate() {
      this.preview = null;
      op("result").disabled = true;
      if (this.previewing) this.showVideo(false, this.line.current.start);
      el("saved").replaceChildren();
      status("");
    }
    changeCuts() {
      this.invalidate();
      this.hooks = [];
      el("hooks").replaceChildren();
      this.drawSequence();
      this.showVideo(false, this.line.current.start);
      this.drawEffects();
    }
    apply() {
      const cut = {start:parseTime(el("in").value), end:parseTime(el("out").value)};
      if (cut.start !== this.line.current.start || cut.end !== this.line.current.end) {
        this.line.replace(cut);
        this.changeCuts();
      }
    }
    drawSequence() {
      const t = this.line;
      el("in").value = stamp(t.current.start);
      el("out").value = stamp(t.current.end);
      el("total").textContent = stamp(t.total);
      el("cuts").innerHTML = t.cuts.map((c,i) =>
        `<button data-op="cut" data-value="${i}" aria-pressed="${i === t.active}">
          <b>${i+1}</b><span>${stamp(c.start)} → ${stamp(c.end)}</span><em>${ms(c.end-c.start)}s</em></button>`).join("");
      $('[aria-pressed="true"]',el("cuts")).scrollIntoView({block:"nearest",inline:"nearest"});
      el("marks").innerHTML = t.cuts.map((c,i) =>
        `<i class="${i === t.active ? "st-active" : ""}" style="left:${100*c.start/t.duration}%;width:${100*(c.end-c.start)/t.duration}%"></i>`).join("");
      op("back").disabled = !t.active;
      op("forward").disabled = t.active === t.cuts.length - 1;
      op("remove").disabled = t.cuts.length === 1;
      op("undo").disabled = !t.history.length;
      op("result").disabled = !this.preview;
      this.subtitleNote();
    }
    showTab(tab) {
      this.tab = tab;
      for (const b of dlg().querySelectorAll('[data-op="tab"]')) {
        const active = b.dataset.value === tab;
        b.setAttribute("aria-pressed", active);
        el(b.dataset.value).hidden = !active;
      }
    }

    refreshSpeech() {
      const {tracks, ready, words, provider} = this.info;
      this.versions[this.track] = this.info.transcriptId;
      this.selection = null;
      this.ranked = null;
      this.hooks = [];
      el("hooks").replaceChildren();
      el("selection").hidden = true;
      op("snap").disabled = !words.length;
      el("autoPunch").disabled = !tracks;
      el("audio").innerHTML = tracks ? `<select id="st-track" aria-label="Transcription audio track">
          <option value="1">Track 1 · game / mix</option>
          ${tracks > 1 ? '<option value="2">Track 2 · microphone</option>' : ""}</select>
        <span class="st-fill"></span>${button("transcribe", ready ? "Transcribe again" : "Transcribe locally")}` :
        '<span class="st-note">This recording has no audio.</span>';
      if (tracks) el("track").value = this.track;
      el("search").hidden = el("word-tip").hidden = !words.length;
      this.drawLines();
      this.drawPicks();
      this.subtitleNote();
      for (const node of dlg().querySelectorAll(".st-ai")) {
        node.textContent = "Sends transcript and scan text to " + provider + ".";
      }
    }
    subtitleNote() {
      const speech = this.words.some(w => w[3] && this.line.cuts.some(c => c.start < w[2] && w[1] < c.end));
      el("sub-note").textContent = el("subtitles").value === "off" ? "Subtitles off. Speech is still exported as SRT." :
        speech ? "Uses the corrected words from Transcript." : "No words in these cuts. Choose another range or transcribe the recording.";
    }
    drawLines() {
      const lines = el("lines"), words = this.words;
      if (!words.length) {
        lines.innerHTML = `<p class="st-note">${this.info.ready ? "No words found on this track." :
          this.info.tracks ? "Transcribe on this Mac to select dialogue, correct words and add subtitles. The first run may download the speech model." :
          "Use Clip picks or set a range in the recording."}</p>`;
        return;
      }
      const rows = [];
      for (let i = 0; i < words.length; ) {
        const start = i, w = words[i];
        let body = "";
        do {
          body += `<button data-op="word" data-value="${i}" class="st-word ${i in this.changes || i in this.wordTimes ? "st-changed" : ""}">${esc(words[i][3] || "∅")}</button> `;
          i++;
        } while (i < words.length && words[i][0] === w[0] && i - start < 24);
        rows.push(`<div class="st-line"><button class="st-time" data-op="line" data-value="${start}" data-end="${i-1}">${stamp(w[1]).slice(0,-2)}</button><div>${body}</div></div>`);
      }
      lines.innerHTML = rows.join("");
      this.nodes = [...lines.querySelectorAll(".st-word")];
      this.search(0, false);
    }
    search(step = 0, select = true) {
      const value = el("find").value;
      const hits = searchWords(this.words, value);
      this.hit = step && hits.length ? ((this.hit ?? 0) + step + hits.length) % hits.length : 0;
      el("hits").textContent = value ? (hits.length ? `${this.hit+1}/${hits.length}` : "No match") : "";
      for (const btn of el("search").querySelectorAll("button")) btn.disabled = !hits.length;
      if (select && hits.length) this.selectWords(...hits[this.hit], true);
    }
    selectWords(first, last, scroll = false) {
      const words = this.words;
      this.anchor = first;
      this.last = last;
      const a = Math.min(first,last), b = Math.max(first,last);
      this.selection = wordRange(words, a, b, this.line.duration);
      this.nodes.forEach((n,i) => n.classList.toggle("st-selected", a <= i && i <= b));
      el("selection").hidden = false;
      el("span").textContent = stamp(this.selection.start) + " → " + stamp(this.selection.end);
      el("fix").hidden = first !== last;
      el("word").value = words[last][3];
      el("word-in").value = stamp(words[last][1]);
      el("word-out").value = stamp(words[last][2]);
      op("restore").disabled = !(last in this.changes || last in this.wordTimes);
      if (scroll) this.nodes[a].scrollIntoView({block:"nearest"});
      this.showVideo(false, this.selection.start);
    }
    async correct(restore) {
      const before = {...this.changes};
      const previousTimes = {...this.wordTimes};
      const i = this.last, text = el("word").value.trim();
      const original = this.info.words[i];
      const a = restore ? 0 : parseTime(el("word-in").value);
      const b = restore ? 0 : parseTime(el("word-out").value);
      if (restore || (a === ms(original[1]) && b === ms(original[2]))) delete this.wordTimes[i];
      else this.wordTimes[i] = [a,b];
      if (restore || text === this.info.words[i][3]) delete this.changes[i];
      else this.changes[i] = text;
      try {
        this.info = await this.run("open", this.spec(), "Updating local clip picks…");
      } catch (err) {
        this.corrections[this.track] = before;
        this.timings[this.track] = previousTimes;
        throw err;
      }
      this.invalidate();
      this.refreshSpeech();
      this.selectWords(i,i);
      status("Correction applied to this edit. The original transcript stays unchanged.");
    }
    drawPicks() {
      const rows = this.ranked || this.info.picks;
      const {scenes,scanned,tracks,ready} = this.info;
      const scenesHTML = scanned ? `<details><summary>${scenes.length} possible scene changes</summary>
        <p class="st-note">Choose a time to seek the recording, then mark your in and out points.</p>
        <div class="st-times">${scenes.map(t => button("seek",stamp(t),t)).join("")}</div></details>` : "";
      el("picks").innerHTML = `<div class="st-row">
        ${button("scenes", scanned ? "Rescan scenes" : "Detect scenes")}
        ${tracks && !ready ? button("transcribe","Transcribe locally") : ""}
        ${this.ranked ? button("local","Local order") : button("rank","AI rank","",rows.length ? "" : "disabled")}</div>
        <small class="st-ai">Sends transcript and scan text to ${esc(this.info.provider)} on AI rank.</small>
        ${scenesHTML}<h3>${this.ranked ? "AI ratings" : "Local picks"} · ${rows.length}</h3>
        ${rows.length ? "" : '<p class="st-note">Detect scenes or transcribe the recording to find candidates.</p>'}
        ${rows.map((p,i) => `<article>
          <div class="st-row"><b class="st-score">${p.score}</b><strong>${esc(p.kind)}</strong>
            <span class="st-fill"></span><span class="st-time">${stamp(p.start)} → ${stamp(p.end)}</span></div>
          ${p.visual ? `<p>${esc(p.visual)}</p>` : ""}${p.speech ? `<p>“${esc(p.speech)}”</p>` : ""}
          ${p.why ? `<p class="st-note">${esc(p.why)}</p>` : ""}
          <div class="st-row">${button("watch","▶ Watch",i)}${button("pick","Use range",i)}${button("plus","+ Append",i)}</div>
        </article>`).join("")}`;
    }
    drawEffects() {
      el("effects").innerHTML = this.effects.map((f,i) =>
        `<div class="st-row"><strong>${fxNames[f.type]}</strong>
          <span class="st-time ${f.end > this.line.total ? "st-error" : ""}">${f.start}s → ${f.end}s</span>
          <span class="st-fill"></span>${button("editFx","Edit",i)}${button("drop","Remove",i)}</div>`).join("");
    }
    addEffect() {
      const type = el("type").value, start = parseTime(el("a").value), end = parseTime(el("b").value);
      const list = this.effects.filter((_,i) => i !== this.editing);
      if (ms(end-start) < .15 || end > this.line.total) throw Error("Place an effect of at least 0.15s inside the sequence.");
      if (list.length >= 12) throw Error("Use up to 12 timed effects.");
      if (type === "flash" && list.filter(f => f.type === "flash").length >= 2) throw Error("Use at most two flashes.");
      if (zoom(type) && (ms(end-start) > 8 || list.some(f => zoom(f.type) && f.start < end && f.end > start))) {
        throw Error("Keep each zoom at most 8 seconds and separate from other zooms.");
      }
      list.push({type, start, end});
      this.effects = list.sort((a,b) => a.start-b.start);
      this.editFx(null);
      this.invalidate();
      this.drawEffects();
    }
    editFx(index) {
      this.editing = index;
      const f = this.effects[index];
      if (f) {
        el("type").value = f.type;
        el("a").value = f.start;
        el("b").value = f.end;
      }
      op("effect").textContent = f ? "Update effect" : "+ Add effect";
      op("cancelFx").hidden = !f;
    }
    async play(cut) {
      this.showVideo(false, cut.start);
      this.stopAt = cut.end;
      await this.video.play();
    }

    async analyze(action, track = this.track) {
      if (action === "transcribe" && this.info.ready && (Object.keys(this.changes).length || Object.keys(this.wordTimes).length)) {
        throw Error("Restore corrected words first. Transcribing again could move their times.");
      }
      const info = await this.run(action, {track, source:this.info.source, corrections:this.corrections[track], wordTimes:this.timings[track],
        transcriptId:this.versions[track],
        refresh:action === "transcribe"}, action === "scenes" ? "Looking for camera changes…" :
        action === "open" ? "Reading audio track…" : "Transcribing locally. The first run may need the speech model…");
      this.info = info;
      this.track = track;
      this.invalidate();
      this.refreshSpeech();
      if (action === "transcribe") this.showTab("words");
      status(action === "scenes" ? `${info.scenes.length} possible scene changes found.` :
        info.ready ? `${info.words.length} words on track ${track}.` : "Transcribe this track to add subtitles.");
    }

    async output(action) {
      this.apply();
      if (this.editing != null) throw Error("Update or cancel the effect edit first.");
      if (this.effects.some(f => f.end > this.line.total)) throw Error("An effect ends after the sequence. Adjust it under Style & FX.");
      if (action === "save" && !/^[a-z0-9][a-z0-9-]{0,59}$/.test(el("name").value.trim())) {
        throw Error("Choose a draft name with lowercase letters, numbers and hyphens.");
      }
      const out = await this.run(action, this.spec(), action === "preview" ?
        "Rendering all cuts at preview resolution…" : "Saving an editable project draft…");
      if (action === "preview") {
        this.preview = out.video;
        op("result").disabled = false;
        this.showVideo(true, 0);
        status(`Preview ready · ${stamp(out.duration)} · ${out.effects.length} effects · 9:16`);
        await this.video.play().catch(() => {});
      } else {
        this.saved = out;
        await poll();
        el("saved").innerHTML = button("draft","Open saved draft") + (out.srt ? button("srt","Show SRT") : "");
        status(`Saved ${out.draft} in Clip to Edit · ${stamp(out.duration)}`);
      }
    }

    async click({dataset:d}, shift) {
      const value = d.value, i = Number(value), t = this.line;
      if (d.op === "cancel" && this.job) {
        await post({do:"cancel",text:this.job});
        return;
      }
      if (this.busy) return status("Wait for the current job or cancel it first.");
      if (d.op === "close") return dlg().close();
      if (!this.info) return;
      const selected = (this.ranked || this.info.picks)[i];
      const pick = selected && {start:selected.start,end:selected.end};
      switch (d.op) {
        case "tab": return this.showTab(value);
        case "source": return this.showVideo(false,t.current.start);
        case "result": return this.showVideo(true,0);
        case "seek": return this.showVideo(false,i);
        case "mark":
          if (this.previewing) throw Error("Switch to Recording to set source times.");
          el(value).value = stamp(this.video.currentTime);
          return status("Apply to update the cut, or set the other boundary.");
        case "apply": this.apply(); return status(`Sequence · ${stamp(t.total)}`);
        case "play": this.apply(); return this.play(t.current);
        case "watch": return this.play(pick);
        case "cut":
          this.apply();
          t.active = i;
          this.drawSequence();
          return this.showVideo(false,t.current.start);
        case "new":
          this.apply();
          t.append(new Timeline(t.duration, t.current.end).current);
          break;
        case "repeat": this.apply(); t.repeat(); break;
        case "back": case "forward": this.apply(); t.move(d.op === "back" ? -1 : 1); break;
        case "undo": t.undo(); break;
        case "remove": t.remove(); break;
        case "word": return this.selectWords(shift && this.anchor != null ? this.anchor : i,i);
        case "line": return this.selectWords(i,Number(d.end));
        case "hit": return this.search(i);
        case "audition": {
          const start = parseTime(el("word-in").value), end = parseTime(el("word-out").value);
          if (end < start || end > t.duration) throw Error("Choose a word range inside the recording.");
          return this.play({start:Math.max(0,start-.35),end:Math.min(t.duration,end+.45)});
        }
        case "correct": case "restore": return this.correct(d.op === "restore");
        case "pick": t.replace(pick); break;
        case "plus": this.apply(); t.append(pick); break;
        case "use": t.replace(this.selection); break;
        case "add": this.apply(); t.append(this.selection); break;
        case "snap": {
          this.apply();
          const out = await this.run("snap",{...this.spec(), snap:true},"Finding nearby words…");
          t.set(out.cuts);
          break;
        }
        case "scenes": case "transcribe": return this.analyze(d.op);
        case "rank":
          this.ranked = (await this.run("rank", this.spec(), `Rating picks with ${this.info.provider}…`)).picks;
          return this.drawPicks();
        case "local": this.ranked = null; return this.drawPicks();
        case "hooks":
          this.apply();
          this.hooks = (await this.run("hooks", this.spec(), `Writing hooks with ${this.info.provider}…`)).hooks;
          el("hooks").innerHTML = this.hooks.map((text,j) => button("hook",text,j)).join("");
          return;
        case "hook": el("caption").value = this.hooks[i]; return this.invalidate();
        case "at": {
          const a = this.previewing ? this.video.currentTime : t.outputTime(this.video.currentTime);
          el("a").value = ms(Math.min(a, t.total - .2));
          el("b").value = ms(Math.min(t.total,a+1));
          return;
        }
        case "effect": this.apply(); return this.addEffect();
        case "editFx": return this.editFx(i);
        case "cancelFx": return this.editFx(null);
        case "drop":
          this.effects.splice(i,1);
          this.editFx(null);
          this.invalidate();
          return this.drawEffects();
        case "preview": case "save": return this.output(d.op);
        case "srt": return post({do:"reveal",key:this.saved.srt});
        case "draft":
          dlg().close();
          selectProject(this.project.slug);
          return openOverlay("meme",this.saved.draft);
        default: return;
      }
      this.changeCuts();
    }
    keydown(e) {
      if (this.busy || !this.info || e.metaKey || e.ctrlKey || e.altKey) return;
      const key = e.key.toLowerCase();
      if (e.target.matches("input, select, video")) {
        if (key !== "enter") return;
        if (e.target === el("find")) this.search(e.shiftKey ? -1 : 1);
        if (e.target.closest("#st-fix")) op("correct").click();
        if ([el("in"),el("out")].includes(e.target)) op("apply").click();
        return;
      }
      if (key === "i" || key === "o") $('[data-op="mark"][data-value="' + (key === "i" ? "in" : "out") + '"]', dlg()).click();
    }
    bind() {
      const dialog = dlg();
      dialog.onclick = e => {
        e.stopPropagation();
        const b = e.target.closest("[data-op]");
        if (b) this.click(b, e.shiftKey).catch(failure);
      };
      dialog.oncancel = e => {
        if (this.busy) {
          e.preventDefault();
          status("Wait for the current job or cancel it first.");
        }
      };
      dialog.onclose = () => {
        this.video.pause();
        this.resume = this.video.currentTime;
        this.loaded = null;
        releasePreviewMedia(dialog);
      };
      dialog.onkeydown = e => this.keydown(e);
      el("rail").onclick = e => {
        if (this.busy) return;
        const r = el("rail").getBoundingClientRect();
        this.showVideo(false, (e.clientX-r.left) / r.width * this.line.duration);
      };
      el("find").oninput = () => this.search();
      dialog.onchange = e => {
        if (e.target === el("track")) {
          this.analyze("open",Number(e.target.value)).catch(err => {
            el("track").value = this.track;
            failure(err);
          });
        }
      };
      dialog.oninput = e => {
        if (["st-frame","st-cc","st-subtitles","st-captionStyle","st-caption","st-autoPunch"].includes(e.target.id)) {
          this.invalidate();
          this.subtitleNote();
        }
        if (e.target === el("name")) el("saved").replaceChildren();
      };
    }
  }

  async function open(key, draft) {
    const project = S.data.projects.find(p => p.video === key);
    if (!project || project.missing) return toast("Select an available project recording.", true);
    const start = S.open?.type === "footage" && S.open.key === key ? $("#player")?.currentTime || 0 : 0;
    pausePreviews();
    if (!draft && current?.project.video === key && current.info) {
      dlg().showModal();
      current.showVideo(current.previewing, current.resume || 0);
      return;
    }
    current = new Editor(project);
    dlg().innerHTML = shell(project);
    current.bind();
    dlg().showModal();
    try {
      await current.load(start, draft);
    } catch (err) {
      failure(err);
    }
  }
  return {open};
})();
