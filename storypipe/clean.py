"""Stage 2 (rule-based, pre-LLM): story.json -> script.json with TTS-friendly text."""
import re

from storypipe.config import read_json, write_json

EDIT_RE = re.compile(r"^\s*\**\s*(edit|update|eta|tl;?dr)\b", re.I)


def expand(text, abbreviations):
    def keep_case(m, short, spoken):
        # a short lowercase shorthand written in caps is usually something else: "an RN" is a nurse, not "right now"
        if short.islower() and len(short) <= 2 and m.group().isupper():
            return m.group()
        # "Tbh" at a sentence start -> "To be honest"
        sentence_start = re.search(r"(^|[.!?]\s+)$", m.string[:m.start()])
        return spoken[0].upper() + spoken[1:] if sentence_start else spoken

    for short, spoken in abbreviations.items():
        text = re.sub(rf"(?<![\w/]){re.escape(short)}(?![\w/])",
                      lambda m, k=short, s=spoken: keep_case(m, k, s), text, flags=re.I)
    return text


def human(text):
    """No em/en dashes anywhere viewers see (they read as AI-written): 'a <dash> b' -> 'a, b', '2<dash>5' -> '2-5'."""
    text = re.sub(r"(\d)\s*[\u2013\u2014]\s*(\d)", r"\1-\2", text)
    text = re.sub(r"\s*[\u2014\u2013]+\s*", ", ", text)
    text = re.sub(r"^,\s*|,\s*$", "", text, flags=re.M)
    return re.sub(r",\s*([,.!?:;])", r"\1", text)


def speakable(text, cfg):
    text = human(text)
    text = text.replace("’", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)             # markdown links
    text = re.sub(r"[*_~#>]+", "", text)                               # markdown emphasis
    text = re.sub(r"\((\d{1,2})\s*([MF])\)",                           # (23F) -> , a 23 year old woman,
                  lambda m: f", a {m[1]} year old {'man' if m[2].upper() == 'M' else 'woman'},", text, flags=re.I)
    text = re.sub(r"(\d)\s*-\s*(\d)", r"\1 to \2", text)               # 10-12 -> 10 to 12
    text = re.sub(r"(?<=[a-z])/(?=[a-z])", " or ", text, flags=re.I)  # home/rehab -> home or rehab
    text = expand(text, cfg["abbreviations"])
    text = re.sub(r"\s+,", ",", text)
    text = re.sub(r",\s*,", ",", text)
    return re.sub(r"[ \t]+", " ", text).strip()


def paragraphs(body, cfg):
    flair = {f.lower() for f in cfg["flair"]}
    out = []
    for p in re.split(r"\n\s*\n|\n", body):
        p = p.strip()
        if not p or p.lower() in flair or EDIT_RE.match(p):
            continue
        p = speakable(p, cfg)
        if p:  # a line that was only markdown (***, ___, #) would be an empty TTS chunk
            out.append(p)
    return out


def run(cfg, d):
    story = read_json(d / "story.json")
    paras = paragraphs(story["body"], cfg)
    # A written script supplies a hook, which is read while the card (original title) is on screen.
    opener = story.get("hook") or story["title"]
    script = {
        "title": speakable(opener, cfg),
        "paragraphs": paras,
        "word_count": sum(len(p.split()) for p in [opener, *paras]),
    }
    write_json(d / "script.json", script)
    print(f"script: {script['word_count']} words, {len(paras)} paragraphs")
