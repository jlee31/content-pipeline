// Dialogue lives in the draft alongside the other output-time cues.
function dialogueEditor() {
  return `<div class="block" id="dialogue">
    <div class="dialogue-heading"><span class="sec">AI dialogue</span>
      <button class="btn tiny" id="preview-dialogue" disabled>▶ Preview dialogue</button>
    </div>
    <div class="dialogue-row dialogue-controls">
      <select class="cc-select" id="line-speaker" aria-label="Dialogue voice">
        <option value="M">M · Michael</option><option value="F">F · Heart</option>
      </select>
      <label>At <input id="line-time" type="number" min="0" step="0.01" value="0" aria-label="Line time in seconds"> s</label>
      <button class="btn tiny" id="line-now">Use playhead</button>
    </div>
    <div class="dialogue-row">
      <input id="line-text" maxlength="120" placeholder="Type a line, then press Enter" aria-label="Spoken line">
      <button class="btn primary" id="add-line">Add line</button>
    </div>
    <div class="hint">Time locks when you start typing. Lines save when you leave this clip.</div>
    <div id="dialogue-lines"></div>
    <div id="dialogue-status" role="status"></div>
    <dialog id="dialogue-preview">
      <div class="dialogue-heading"><span class="sec">Dialogue preview</span><button class="btn tiny" id="close-dialogue">Close ✕</button></div>
      <video controls playsinline></video>
    </dialog>
  </div>`;
}

function dialogueLines(draft) {
  const lines = draft.split("\n");
  const separator = lines.findIndex((line) => /^---[ \t]*$/.test(line));
  if (separator < 0) return [];
  const cues = [];
  lines.slice(separator + 1).forEach((line, index) => {
    const match = line.match(/^\s*(-?[\d.:]+)\s*\|\s*([mf]):\s*(.*)$/i);
    if (match) cues.push({ index, time: clockSeconds(match[1]), speaker: match[2].toUpperCase(), text: match[3] });
  });
  return cues.sort((a, b) => a.time - b.time);
}

function renderDialogueLines() {
  const list = $("#dialogue-lines");
  if (!list) return;
  const lines = dialogueLines($("#meme-draft").value);
  list.innerHTML = lines.map(({ index, time, speaker, text }) => `
    <div class="dialogue-row" data-line="${index}">
      <input type="number" min="0" step="0.01" value="${time}" aria-label="Start in seconds">
      <select class="cc-select" aria-label="Speaker">
        <option${speaker === "M" ? " selected" : ""}>M</option><option${speaker === "F" ? " selected" : ""}>F</option>
      </select>
      <input type="text" value="${esc(text)}" maxlength="120" aria-label="Dialogue text">
      <button class="btn tiny" data-remove-line aria-label="Remove line">✕</button>
    </div>`).join("");
  $("#preview-dialogue").disabled = !lines.length || !!$("#preview-dialogue").dataset.busy;
}

function updateLineTime(seconds) {
  const field = $("#line-time");
  if (field && !field.dataset.locked && document.activeElement !== field) {
    field.value = Math.max(0, seconds).toFixed(2);
  }
}

function addDialogueLine() {
  const input = $("#line-text");
  const words = input.value.trim().replace(/\s+/g, " ");
  const time = $("#line-time").valueAsNumber;
  const timing = memeTiming();
  if (!words) return input.focus();
  if (!timing || !(time >= 0 && time < timing.duration)) return toast("Choose a time inside the clip", true);
  const voice = $("#line-speaker");
  insertMemeCue(voice.value, words, time);
  voice.value = voice.value === "M" ? "F" : "M";
  input.value = "";
  delete $("#line-time").dataset.locked;
  updateMemePlayhead();
  input.focus();
}

function editDialogueLine(row, remove) {
  const draft = $("#meme-draft");
  const lines = draft.value.split("\n");
  const index = lines.findIndex((line) => /^---[ \t]*$/.test(line)) + 1 + Number(row.dataset.line);
  if (remove) lines.splice(index, 1);
  else {
    const time = row.querySelector("input[type=number]").valueAsNumber;
    if (!(time >= 0)) return; // mid-edit (empty or "1."): keep the saved time until it is a number
    const words = row.querySelector("input[type=text]").value.replace(/\s+/g, " ");
    lines[index] = `${time} | ${row.querySelector("select").value}: ${words}`;
  }
  draft.value = lines.join("\n");
  renderMemeTimeline(!remove);
}

async function previewDialogue(button) {
  const draft = $("#meme-draft");
  const text = draft.value;
  const player = $("#meme-preview-player");
  const status = $("#dialogue-status");
  player.pause();
  button.dataset.busy = "1";
  button.disabled = true;
  status.textContent = "Generating voices and clip preview…";
  try {
    const response = await fetch("/api/act", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ do: "meme-dialogue-preview", key: player.dataset.clip, text }) });
    const reply = await response.json();
    if (!response.ok) throw new Error(reply.error || response.statusText);
    if (!button.isConnected) return;
    if (draft.value !== text) throw new Error("Draft changed. Preview again to hear the new version.");
    status.textContent = "";
    const dialog = $("#dialogue-preview");
    const video = dialog.querySelector("video");
    pausePreviews();
    video.src = file(reply.message, Date.now());
    dialog.onclose = () => releasePreviewMedia(dialog);
    dialog.showModal();
    video.play().catch(() => {}); // Native controls remain available if autoplay is blocked.
  } catch (err) {
    status.textContent = err.message;
  } finally {
    delete button.dataset.busy;
    if (button.isConnected) button.disabled = !$("#dialogue-lines").children.length;
  }
}

document.addEventListener("input", (e) => {
  if (["line-text", "line-time"].includes(e.target.id)) {
    if (e.target.id === "line-text") updateMemePlayhead();
    $("#line-time").dataset.locked = "1";
    if (e.target.id === "line-text" && !e.target.value) delete $("#line-time").dataset.locked;
  }
  const row = e.target.closest("[data-line]");
  if (row) editDialogueLine(row, false);
});

document.addEventListener("click", (e) => {
  if (e.target.id === "add-line") addDialogueLine();
  if (e.target.id === "line-now") {
    delete $("#line-time").dataset.locked;
    updateMemePlayhead();
    $("#line-time").dataset.locked = "1";
  }
  if (e.target.hasAttribute("data-remove-line")) editDialogueLine(e.target.closest("[data-line]"), true);
  if (e.target.id === "preview-dialogue") {
    if ($("#line-text").value.trim()) return toast("Press Enter to add the current line before previewing", true);
    previewDialogue(e.target);
  }
  if (e.target.id === "close-dialogue") $("#dialogue-preview").close();
});

document.addEventListener("keydown", (e) => {
  if (e.target.id === "line-text" && e.key === "Enter" && !e.isComposing) {
    e.preventDefault();
    addDialogueLine();
  }
});
