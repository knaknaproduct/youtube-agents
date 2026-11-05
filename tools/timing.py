"""Pure functions for scene timings and SRT subtitles."""
import math
import re

from tools.numerals import with_digits

WORDS_PER_CUE = 4
WORDS_PER_SEC = 2.5
PUNCT_AFTER = re.compile(r"[^\w\s]*")
CUE_DOT = re.compile(r"\.+(?=[»\"')]*$)")
CLAUSE_END = (".", ",", ":", ";", "!", "?", "…")
# Предлог или союз в конце субтитра читается как обрыв: переносим его к следующему слову.
NO_CUE_END = {
    "а", "в", "во", "для", "до", "за", "и", "из", "к", "на", "но", "о", "об", "от", "по", "с", "со", "у",
    "a", "an", "and", "at", "for", "in", "of", "on", "or", "the", "to", "with",
}


def compute_timings(scenes: list[dict], pause_sec: float) -> list[dict]:
    """Return copies of scenes with start/end added; pause only between scenes."""
    out = []
    t = 0.0
    for i, scene in enumerate(scenes, start=1):
        sec = (scene.get("audio") or {}).get("sec")
        if sec is None:
            raise ValueError(f"scene {scene.get('id', i)}: no audio.sec")
        copy = dict(scene)
        copy["start"] = round(t, 3)
        copy["end"] = round(t + sec, 3)
        out.append(copy)
        t += sec + pause_sec
    return out


def format_srt_time(sec: float) -> str:
    total_ms = int(round(sec * 1000))
    h, rem = divmod(total_ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def with_punctuation(text: str, words: list[dict]) -> list[dict]:
    """Метки слов приходят без знаков препинания: возвращаем их из текста реплики."""
    out = []
    pos = 0
    for w in words:
        i = text.find(w["text"], pos)
        if i < 0:
            out.append(w)
            continue
        pos = PUNCT_AFTER.match(text, i + len(w["text"])).end()
        lead = "«" if i and text[i - 1] == "«" else ""
        out.append({**w, "text": lead + text[i:pos]})
    return out


def _clauses(words: list[dict]) -> list[list[dict]]:
    clauses = [[]]
    for w in words:
        clauses[-1].append(w)
        if w["text"].rstrip("»\"')").endswith(CLAUSE_END):
            clauses.append([])
    return [c for c in clauses if c]


def _split_clause(clause: list[dict]) -> list[list[dict]]:
    """Делим фразу на равные части, чтобы в конце не оставалось одинокое слово."""
    parts = math.ceil(len(clause) / WORDS_PER_CUE)
    size, extra = divmod(len(clause), parts)
    chunks = []
    i = 0
    for n in range(parts):
        end = i + size + (n < extra)
        chunks.append(clause[i:end])
        i = end
    for a, b in zip(chunks, chunks[1:]):
        if len(a) > 1 and a[-1]["text"].lower() in NO_CUE_END:
            b.insert(0, a.pop())
    return chunks


def cue_chunks(words: list[dict]) -> list[list[dict]]:
    return [chunk for clause in _clauses(words) for chunk in _split_clause(clause)]


def subtitle_cues(scene: dict) -> list[list[dict]]:
    """Субтитры сцены: строки из слов с метками времени от начала ролика."""
    start = scene["start"]
    words = (scene.get("audio") or {}).get("words")
    if not words:
        return [[{"text": scene["voiceover"].strip(), "start": start, "end": scene["end"]}]]
    shown = with_digits(with_punctuation(scene["voiceover"], words))
    cues = cue_chunks([{**w, "start": start + w["start"], "end": start + w["end"]} for w in shown])
    # Точки нужны только для разбивки на фразы, на экране их нет.
    return [[{**w, "text": CUE_DOT.sub("", w["text"])} for w in cue] for cue in cues]


def build_srt(scenes: list[dict]) -> str:
    cues = [(chunk[0]["start"], chunk[-1]["end"], " ".join(w["text"] for w in chunk))
            for scene in scenes for chunk in subtitle_cues(scene)]
    return "".join(
        f"{n}\n{format_srt_time(a)} --> {format_srt_time(b)}\n{text}\n\n"
        for n, (a, b, text) in enumerate(cues, start=1)
    )


def estimate_sec(text: str) -> float:
    return max(2.0, len(text.split()) / WORDS_PER_SEC)
