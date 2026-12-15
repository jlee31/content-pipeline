"use strict";

const comparisonSources = ["Storydesk", "OpusClip"];

function comparisonTotals(rounds, source) {
  let postable = 0, seconds = 0, misses = 0;
  for (const round of rounds) {
    const found = new Set();
    for (const clip of round.clips.filter(c => c.source === source)) {
      if (clip.vote.postable) postable++;
      seconds += clip.vote.seconds;
      for (const index of clip.vote.matches) found.add(index);
    }
    misses += round.moments.length - found.size;
  }
  return {perRecording: rounds.length ? postable / rounds.length : null,
    minutes: postable ? seconds / (60 * postable) : null, misses};
}

function shuffleComparison(clips) {
  for (let i = clips.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [clips[i], clips[j]] = [clips[j], clips[i]];
  }
  return clips;
}

function initComparison() {
  const dialog = document.querySelector("#blind-dialog");
  const body = dialog.querySelector("#blind-body");
  const error = dialog.querySelector("#blind-error");
  let db, round, mediaURL, timer, generation = 0;
  const input = id => body.querySelector("#" + id);
  const complete = r => r.clips.every(c => c.vote);
  const fmt = n => n == null ? "—" : Number(n.toFixed(2)).toString();

  function resetView() {
    generation++;
    clearInterval(timer);
    releasePreviewMedia(body);
    if (mediaURL) URL.revokeObjectURL(mediaURL);
    mediaURL = null;
    error.textContent = "";
    body.replaceChildren();
  }

  function database() {
    return new Promise((resolve, reject) => {
      const req = indexedDB.open("storydesk-blind-review", 1);
      req.onupgradeneeded = () => {
        req.result.createObjectStore("rounds", {keyPath: "recording"});
        req.result.createObjectStore("media");
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  }

  function read(store, key) {
    return new Promise((resolve, reject) => {
      const table = db.transaction(store).objectStore(store);
      const req = key == null ? table.getAll() : table.get(key);
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  }

  // Media and its shuffled manifest are created/deleted in the same transaction.
  function write(change) {
    return new Promise((resolve, reject) => {
      const tx = db.transaction(["rounds", "media"], "readwrite");
      tx.oncomplete = resolve;
      tx.onabort = () => reject(tx.error || new Error("The comparison changed. Reopen it to continue."));
      try { change(tx.objectStore("rounds"), tx.objectStore("media"), tx); }
      catch (err) { tx.abort(); reject(err); }
    });
  }

  function table(rounds) {
    const rows = comparisonSources.map(name => {
      const r = comparisonTotals(rounds, name);
      return `<tr><th scope="row">${name}</th><td>${fmt(r.perRecording)}</td><td>${fmt(r.minutes)}</td><td>${r.misses}</td></tr>`;
    }).join("");
    return `<div class="blind-table"><table><thead><tr><th>Tool</th><th>Postable clips / recording</th><th>Edit min / postable clip</th><th>Marked moments missed</th></tr></thead><tbody>${rows}</tbody></table></div>`;
  }

  async function home() {
    resetView();
    const view = generation;
    const rounds = await read("rounds");
    if (view !== generation) return;
    const finished = rounds.filter(complete);
    round = null;
    body.innerHTML = `<h3>Compare clips from the same recording</h3>
      <p>Mark the moments worth finding, then judge up to three picks from each tool in shuffled order. Sources appear after the last vote.</p>
      <button class="btn primary" data-new-round>New comparison</button>
      ${finished.length ? `<h3>Across ${finished.length} completed recording${finished.length === 1 ? "" : "s"}</h3>${table(finished)}` : ""}
      ${rounds.map((r,i) => `<div class="blind-row"><span>${esc(r.recording.split("/").pop())}</span><button class="btn" data-round="${i}">${complete(r) ? "Results" : `Resume · ${r.clips.filter(c => c.vote).length}/${r.clips.length}`}</button></div>`).join("")}`;
    body.querySelector("[data-new-round]").onclick = () => setup(rounds);
    for (const b of body.querySelectorAll("[data-round]")) b.onclick = () => {
      round = rounds[Number(b.dataset.round)];
      guarded(showRound);
    };
  }

  function setup(rounds) {
    resetView();
    const recordings = S.data.footage.filter(f => !rounds.some(r => r.recording === f.file));
    body.innerHTML = `<button class="btn" data-back>Back</button><h3>Set up a recording</h3>`;
    body.querySelector("[data-back]").onclick = () => guarded(home);
    if (!recordings.length) {
      body.insertAdjacentHTML("beforeend", "<p>No unused recordings. Add a recording in Footage, or open an existing comparison.</p>");
      return;
    }
    body.insertAdjacentHTML("beforeend", `<form id="blind-form">
      <label>Recording<select id="blind-recording">${recordings.map((f,i) => `<option value="${i}">${esc(f.file)}</option>`).join("")}</select></label>
      <label>Moments worth finding <small>One timestamp and description per line. Edit any imported hand flags before starting.</small>
        <textarea id="blind-moments" required rows="3" placeholder="02:14 · motorcycle lands on the roof"></textarea></label>
      <fieldset><legend>Storydesk picks</legend><div id="blind-renders"></div>
        <label>Or add exported clips<input id="blind-local" type="file" accept="video/mp4,video/quicktime,.mp4,.mov" multiple></label></fieldset>
      <fieldset><legend>OpusClip picks</legend><label>Add exports from the same recording<input id="blind-opus" type="file" accept="video/mp4,video/quicktime,.mp4,.mov" multiple></label></fieldset>
      <p>Select up to three per tool. Leave a side empty if it found nothing. Use watermark-free exports for a blind review.</p>
      <button class="btn primary" type="submit">Shuffle and start</button></form>`);
    let renders;
    const selected = () => recordings[Number(input("blind-recording").value)];
    function setRecording() {
      const f = selected();
      renders = (S.data.memes || []).filter(m => m.clip === f.file && m.video);
      input("blind-renders").innerHTML = renders.map((m,i) => `<label class="blind-check"><input type="checkbox" value="${i}">${esc(m.id)}</label>`).join("") || "<small>No rendered picks for this recording.</small>";
      input("blind-moments").value = (f.flags || []).map(flag => `${flag.t}s${flag.note ? " · " + flag.note : ""}`).join("\n");
      input("blind-local").value = input("blind-opus").value = "";
    }
    input("blind-recording").onchange = setRecording;
    setRecording();
    input("blind-form").onsubmit = event => {
      event.preventDefault();
      guarded(async () => {
        const moments = [...new Set(input("blind-moments").value.split("\n").map(s => s.trim()).filter(Boolean))];
        if (!moments.length) throw new Error("Mark at least one moment before starting.");
        const picks = [...input("blind-renders").querySelectorAll(":checked")].map(box => {
          const m = renders[Number(box.value)];
          return {source: "Storydesk", name: m.id, path: m.video};
        });
        for (const [id, source] of [["blind-local","Storydesk"], ["blind-opus","OpusClip"]]) {
          for (const blob of input(id).files) {
            if (!blob.size || !/\.(mp4|mov)$/i.test(blob.name)) throw new Error("Choose a nonempty MP4 or MOV export.");
            picks.push({source, name: blob.name, blob});
          }
        }
        if (!picks.length) throw new Error("Choose at least one clip to start a blind review.");
        if (comparisonSources.some(s => picks.filter(c => c.source === s).length > 3)) throw new Error("Choose up to three clips per tool.");
        const recording = selected().file;
        for (const p of picks) p.id = crypto.randomUUID();
        const clips = shuffleComparison(picks.map(p => ({id: p.id, name:p.name, source:p.source, vote:null})));
        const next = {recording, moments, clips};
        const selectedNames = new Set();
        for (const p of picks) {
          const key = `${p.source}\n${p.name}`;
          if (selectedNames.has(key)) throw new Error("A clip was selected twice for the same tool.");
          selectedNames.add(key);
        }
        const view = generation;
        const form = input("blind-form");
        for (const field of form.elements) field.disabled = true;
        try {
          const media = [];
          for (const p of picks) {
            let blob = p.blob;
            if (!blob) {
              const response = await fetch(file(p.path));
              if (!response.ok) throw new Error("A selected Storydesk render is unavailable.");
              blob = await response.blob();
            }
            media.push([p.id, blob.slice(0, blob.size, blob.type || "video/mp4")]);
          }
          if (view !== generation) return;
          await write((rounds, blobs) => {
            rounds.add(next);
            for (const [id, blob] of media) blobs.add(blob, id);
          });
          if (view !== generation) return;
          round = next;
          await showRound();
        } finally { for (const field of form.elements) field.disabled = false; }
      });
    };
  }

  async function showRound() {
    resetView();
    const index = round.clips.findIndex(c => !c.vote);
    if (index < 0) {
      results();
      addDelete();
      return;
    }
    const clip = round.clips[index];
    const view = generation;
    const blob = await read("media", clip.id);
    if (view !== generation) return;
    if (!blob) throw new Error("The saved clip could not be loaded.");
    mediaURL = URL.createObjectURL(blob);
    body.innerHTML = `<button class="btn" data-back>All comparisons</button><h3>Clip ${index+1} of ${round.clips.length}</h3>
      <div class="blind-review"><div><video controls playsinline preload="auto"></video>
      <button class="btn" data-audition>Play first 2 seconds</button></div>
      <form id="blind-vote"><fieldset><legend>Which marked moments appear?</legend>
      ${round.moments.map((m,i) => `<label class="blind-check"><input type="checkbox" name="match" value="${i}">${esc(m)}</label>`).join("")}</fieldset>
      <label>Edit time in seconds <small>Include time spent on edits you discard.</small>
        <input type="number" id="blind-seconds" min="0" step="1" required value="0"></label>
      <button type="button" class="btn" id="blind-timer">Start edit timer</button>
      <label>Review note <select id="blind-reason"><option value="">No note</option>${["Nothing happened","Started too early","Caption spoiled it","Already seen this moment","Other"].map(s => `<option>${s}</option>`).join("")}</select></label>
      <fieldset><legend>Would you post this cut?</legend>
      <button class="btn primary" type="submit" value="yes">Postable</button>
      <button class="btn" type="submit" value="no">Pass</button></fieldset></form></div>`;
    body.querySelector("[data-back]").onclick = () => guarded(home);
    const video = body.querySelector("video");
    video.src = mediaURL;
    video.onerror = () => { error.textContent = "This clip could not play. Re-export it as H.264 MP4 and restart this comparison."; };
    let audition = false;
    body.querySelector("[data-audition]").onclick = () => guarded(async () => {
      video.currentTime = 0; audition = true; await video.play();
    });
    video.ontimeupdate = () => { if (audition && video.currentTime >= 2) video.pause(); };
    video.onpause = () => { audition = false; };
    let started = null, base = 0;
    const seconds = input("blind-seconds");
    const updateTime = () => { seconds.value = base + Math.round((Date.now() - started) / 1000); };
    input("blind-timer").onclick = () => {
      if (started === null) {
        if (!seconds.reportValidity()) return;
        base = Number(seconds.value); started = Date.now(); seconds.readOnly = true;
        timer = setInterval(updateTime, 250);
        input("blind-timer").textContent = "Stop timer";
      } else {
        updateTime(); clearInterval(timer); started = null; seconds.readOnly = false;
        input("blind-timer").textContent = "Resume timer";
      }
    };
    addDelete();
    input("blind-vote").onsubmit = event => {
      event.preventDefault();
      guarded(async () => {
        if (started !== null) updateTime();
        const vote = {postable:event.submitter?.value === "yes", seconds:Number(seconds.value),
          reason:input("blind-reason").value, matches:[...body.querySelectorAll("[name=match]:checked")].map(b => Number(b.value))};
        const current = round;
        const next = structuredClone(current);
        next.clips[index].vote = vote;
        await write((rounds, blobs, tx) => {
          const req = rounds.get(current.recording);
          req.onsuccess = () => {
            if (req.result?.clips.find(c => !c.vote)?.id !== clip.id) return tx.abort();
            rounds.put(next);
            // The reveal uses labels and votes. Release this reviewed copy as soon as its vote is durable.
            blobs.delete(clip.id);
          };
        });
        if (view !== generation) return;
        round = next;
        await showRound();
      });
    };
  }

  function results() {
    const reveal = round.clips.map((c,i) => `<li><b>Clip ${i+1} · ${c.source}</b> · ${esc(c.name)}<br>
      ${c.vote.postable ? "Postable" : "Pass"} · ${c.vote.seconds}s editing${c.vote.reason ? " · " + esc(c.vote.reason) : ""}</li>`).join("");
    const missed = comparisonSources.map(source => {
      const hits = new Set(round.clips.filter(c => c.source === source).flatMap(c => c.vote.matches));
      const labels = round.moments.filter((m,i) => !hits.has(i));
      return `<p><b>${source}</b> · ${labels.length ? labels.map(esc).join(" / ") : "Found every marked moment"}</p>`;
    }).join("");
    body.innerHTML = `<button class="btn" data-back>All comparisons</button><h3>${esc(round.recording.split("/").pop())}</h3>
      ${table([round])}<h3>Missed moments</h3>${missed}<h3>Source reveal</h3><ol>${reveal}</ol>`;
    body.querySelector("[data-back]").onclick = () => guarded(home);
  }

  function addDelete() {
    const current = round;
    const button = document.createElement("button");
    button.className = "btn"; button.textContent = "Delete comparison";
    body.append(button);
    button.onclick = () => {
      button.textContent = "Confirm delete comparison";
      button.onclick = () => guarded(async () => {
        await write((rounds, blobs, tx) => {
          const req = rounds.get(current.recording);
          req.onsuccess = () => {
            if (JSON.stringify(req.result) !== JSON.stringify(current)) return tx.abort();
            rounds.delete(current.recording);
            for (const c of current.clips) blobs.delete(c.id);
          };
        });
        await home();
      });
    };
  }

  async function guarded(action) {
    error.textContent = "";
    try {
      await action();
    } catch (err) {
      error.textContent = err.name === "QuotaExceededError" ? "Local storage is full. Delete an old comparison and retry." : err.message;
    }
  }
  document.addEventListener("click", event => {
    if (!event.target.closest("[data-blind-open]")) return;
    pausePreviews();
    dialog.showModal();
    guarded(async () => { db ||= await database(); await home(); });
  });
  function closeComparison() {
    resetView();
    round = null;
    dialog.close();
  }
  document.querySelector("#blind-close").onclick = closeComparison;
  dialog.oncancel = event => {
    event.preventDefault();
    closeComparison();
  };
}

if (typeof document !== "undefined") initComparison();
if (typeof module !== "undefined") module.exports = {comparisonTotals, shuffleComparison};
