"""Local, word-timed dialogue search for project recordings."""
import csv
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from storypipe import projects

MODEL = "base.en"


def recognize(video, track):
    from faster_whisper import WhisperModel
    import soundfile as sf

    with tempfile.TemporaryDirectory() as folder:
        wav = Path(folder) / "speech.wav"
        result = subprocess.run([
            "ffmpeg", "-v", "error", "-nostdin", "-i", str(video), "-map", f"0:a:{track - 1}",
            "-ac", "1", "-ar", "16000", str(wav),
        ], stderr=subprocess.PIPE, text=True)
        if result.returncode:
            raise SystemExit(f"Cannot extract audio track {track}: {result.stderr.strip()}")
        model = WhisperModel(MODEL, device="cpu", compute_type="int8")
        samples, _ = sf.read(wav, dtype="float32")
        # Sampling on low-confidence gameplay audio changed both words and timestamps
        # across reruns, invalidating the word indices used by saved Studio edits.
        segments, _ = model.transcribe(samples, language="en", temperature=0.0, word_timestamps=True,
                                       condition_on_previous_text=False)
        for segment in segments:
            for word in segment.words or []:
                yield segment.id, word.start, word.end, word.word.strip()


def cache_info(project, track):
    video = project.video
    stat = video.stat()
    key = ["v1", str(stat.st_size), str(stat.st_mtime_ns), video.name]
    cache = project.folder / "scan" / f"speech-{MODEL}-{track}.tsv"
    return cache, key


def word_key(words):
    return hashlib.sha256(json.dumps(words, ensure_ascii=False).encode()).hexdigest()


def _version(cache, key):
    if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("Invalid saved transcript ID.")
    return cache.with_name(f"{cache.stem}-{key}.tsv")


def cached(project, track, version=None):
    """None means unanalyzed. A silent recording has a valid, empty transcript."""
    cache, key = cache_info(project, track)
    if version is not None:
        cache = _version(cache, version)
    if cache.is_symlink():
        raise ValueError("Choose a project-local transcript.")
    if cache.exists():
        with cache.open(newline="") as f:
            rows = csv.reader(f, delimiter="\t")
            if next(rows, None) == key:
                return [(int(i), float(a), float(b), text) for i, a, b, text in rows]
    return None


def words(project, track=1, force=False):
    previous = cached(project, track)
    if not force and previous is not None:
        return previous
    cache, key = cache_info(project, track)
    data = list(recognize(project.video, track))
    cache.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache.parent) as folder:
        tmp = Path(folder) / cache.name
        with tmp.open("w", newline="") as f:
            writer = csv.writer(f, delimiter="\t")
            writer.writerow(key)
            writer.writerows(data)
        # Keep corrected drafts tied to the rows they used. The cache swaps by
        # rename, so a local hard link keeps the preceding version immutable.
        if previous and previous != data:
            saved = _version(cache, word_key(previous))
            if not saved.exists():
                os.link(cache, saved)
        tmp.replace(cache)
    return data


def tokens(text):
    return re.findall(r"\w+", text.casefold().replace("’", "").replace("'", ""))


def matches(data, query):
    wanted = tokens(query)
    if not wanted:
        raise SystemExit("Enter words to search for.")
    stream = [(token, i) for i, row in enumerate(data) for token in tokens(row[3])]
    size = len(wanted)
    for offset, (token, first) in enumerate(stream):
        if token != wanted[0]:
            continue
        window = stream[offset:offset + size]
        if [part for part, _ in window] != wanted:
            continue
        last = window[-1][1]
        if any(data[i][1] - data[i - 1][2] > 2 for i in range(first + 1, last + 1)):
            continue
        left, right = first, last
        while left > max(0, first - 5) and data[left][1] - data[left - 1][2] <= 2:
            left -= 1
        while right < min(len(data) - 1, last + 5) and data[right + 1][1] - data[right][2] <= 2:
            right += 1
        context = data[left:right + 1]
        yield data[first][1], data[last][2], " ".join(row[3] for row in context)


def stamp(seconds):
    minutes, ms = divmod(round(seconds * 1000), 60000)
    return f"{minutes:02}:{ms // 1000:02}.{ms % 1000:03}"


def run(cfg, source, track, query, force):
    from itertools import groupby

    project = projects.of_video(cfg, source)
    if not project or not project.video.is_file():
        raise SystemExit("Choose an existing project recording.")
    data = words(project, track, force)
    if query is None:
        for _, group in groupby(data, key=lambda row: row[0]):
            rows = list(group)
            print(stamp(rows[0][1]), stamp(rows[-1][2]), " ".join(row[3] for row in rows))
        if not data:
            print("No speech detected.")
    else:
        hits = list(matches(data, query))
        for start, end, context in hits:
            print(stamp(start), stamp(end), context)
        if not hits:
            print("No matching speech.")
