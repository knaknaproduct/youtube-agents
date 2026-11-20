"""Озвучка сцен: подменяемый провайдер TTS, тайминги и субтитры."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import yaml

from tools.common import (
    effective_config, iter_scenes, load_config, load_timeline, retry, save_timeline, write_status,
)
from tools.timing import build_srt, compute_timings


@dataclass
class TTSResult:
    sec: float
    words: list[dict]  # ключи: text, start, end (секунды от начала аудио сцены)


class TTSProvider(Protocol):
    def synthesize(self, text: str, voice: str, out_path: Path) -> TTSResult: ...


class EdgeTTSProvider:
    """edge-tts 7.x. Только асинхронный stream(): stream_sync теряет ошибку связи и ждёт вечно."""

    def __init__(self, timeout_sec: float = 120.0):
        self.timeout_sec = timeout_sec

    def synthesize(self, text: str, voice: str, out_path: Path) -> TTSResult:
        try:
            import edge_tts
        except ImportError as e:
            raise RuntimeError("Не установлен edge-tts: pip install edge-tts") from e
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        communicate = edge_tts.Communicate(text, voice, boundary="WordBoundary")
        words: list[dict] = []

        async def fetch(f) -> None:
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    f.write(chunk["data"])
                elif chunk["type"] == "WordBoundary":
                    start = chunk["offset"] / 1e7  # тики по 100 нс
                    end = (chunk["offset"] + chunk["duration"]) / 1e7
                    words.append({"text": chunk["text"], "start": start, "end": end})

        with open(out_path, "wb") as f:
            asyncio.run(asyncio.wait_for(fetch(f), self.timeout_sec))
        from tools.probe import media_duration
        return TTSResult(sec=edge_sec(words, media_duration(out_path)), words=words)


class VoiceSetupError(RuntimeError):
    """Голос настроен неверно (нет ключа, неизвестный голос или движок): повтор не поможет."""


class VoicesToolProvider:
    """Движки из папки «Голоса для ИИ» (piper, silero, elevenlabs …) через её tts.py.
    Метки слов: у elevenlabs настоящие, у остальных расчётные по длине слов."""

    def __init__(self, engine: str, tool_dir: Path, timeout_sec: float = 600.0):
        self.engine = engine
        self.tool_dir = Path(tool_dir)
        self.timeout_sec = timeout_sec

    def synthesize(self, text: str, voice: str, out_path: Path) -> TTSResult:
        python = self.tool_dir / ".venv/bin/python"
        script = self.tool_dir / "tts.py"
        if not python.exists() or not script.exists():
            raise VoiceSetupError(f"нет инструмента голосов: {script} (voices_tool в config.yaml)")
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        cmd = [str(python), str(script), self.engine, "--text", text, "--voice", voice,
               "--out", str(Path(out_path).resolve()), "--json"]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=self.timeout_sec)
        if r.returncode:
            msg = (r.stderr.strip().splitlines() or [f"код {r.returncode}"])[-1]
            raise (VoiceSetupError if r.returncode == 2 else RuntimeError)(msg)
        data = json.loads(r.stdout.strip().splitlines()[-1])
        return TTSResult(sec=float(data["sec"]), words=data["words"])


VOICES_TOOL_ENGINES = ("piper", "silero", "voicestudio", "elevenlabs", "google", "salute", "yandex")


class VoiceRouter:
    """Выбирает движок по голосу «движок:имя»; голос без префикса — edge-tts."""

    def __init__(self, config: dict, edge: TTSProvider | None = None):
        self.edge = edge or EdgeTTSProvider()
        self.tool_dir = Path(config.get("voices_tool") or "../Голоса для ИИ")

    def synthesize(self, text: str, voice: str, out_path: Path) -> TTSResult:
        engine, sep, name = voice.partition(":")
        if not sep or engine == "edge":
            return self.edge.synthesize(text, name if sep else voice, out_path)
        if engine not in VOICES_TOOL_ENGINES:
            raise VoiceSetupError(f"неизвестный движок голоса: {engine} (голос {voice})")
        return VoicesToolProvider(engine, self.tool_dir).synthesize(text, name, out_path)


TAIL_SEC = 0.3


def edge_sec(words: list[dict], probe_sec: float) -> float:
    """Длительность реплики: конец последнего слова + 0.3 с (чтобы не съесть последний слог),
    но не длиннее самого файла. Без меток слов — длительность файла."""
    if not words:
        return float(probe_sec)
    return min(float(probe_sec), float(words[-1]["end"]) + TAIL_SEC)


def pick_voice(config: dict, channel: str | None = None, tl: dict | None = None) -> str:
    """Голос, выбранный для ролика (timeline.json → voice), иначе голос канала из config.yaml,
    иначе общий русский."""
    if tl and tl.get("voice"):
        return tl["voice"]
    voices = config["voices"]
    return voices.get(channel) or voices["ru"]


def set_voice(run_dir: Path, voice: str) -> None:
    """Запоминает голос ролика в timeline.json: повторные запуски озвучивают тем же голосом."""
    tl = load_timeline(run_dir)
    if tl.get("voice") != voice:
        tl["voice"] = voice
        save_timeline(run_dir, tl)


STRESS = "\u0301"
PRONUNCIATION_FILE = Path("assets/pronunciation.yaml")
_VOWELS = "аеёиоуыэюяАЕЁИОУЫЭЮЯ"


def _accent(form: str) -> str:
    """«договОр» → «догово́р»: заглавная гласная становится ударением, как и знак U+0301."""
    return "".join(c.lower() + STRESS if c in _VOWELS and c.isupper() else c for c in form)


def load_pronunciation(path: Path = PRONUNCIATION_FILE) -> dict[str, str]:
    """Словарь ударений проекта: слово → форма с ударением. Нет файла — пустой словарь."""
    if not Path(path).exists():
        return {}
    data = yaml.safe_load(Path(path).read_text("utf-8")) or {}
    return {str(k).lower().replace(STRESS, ""): _accent(str(v)) for k, v in data.items()}


def apply_pronunciation(text: str, rules: dict[str, str]) -> str:
    """Подставляет ударения целыми словами без учёта регистра; заглавная первая буква сохраняется."""
    if not rules:
        return text
    pattern = re.compile(r"(?<![\w\u0301])(" + "|".join(map(re.escape, sorted(rules, key=len, reverse=True)))
                         + r")(?![\w\u0301])", re.IGNORECASE)

    def sub(m: re.Match) -> str:
        word, form = m.group(1), rules[m.group(1).lower()]
        return form[0].upper() + form[1:] if word[0].isupper() else form

    return pattern.sub(sub, text)


def _hash(text: str, voice: str) -> str:
    """Кэш озвучки: меняется текст или голос из config.yaml — сцена переозвучивается."""
    return hashlib.sha256(f"{voice}\n{text.strip()}".encode("utf-8")).hexdigest()


def synthesize_scenes(run_dir: Path, provider: TTSProvider, config: dict) -> None:
    run_dir = Path(run_dir)
    try:
        tl = load_timeline(run_dir)
        config = effective_config(config, tl)
        voice = pick_voice(config, tl.get("channel"), tl)
        delay = config.get("retry_delay_sec", 1.0)
        rules = load_pronunciation()
        for scene in iter_scenes(tl):
            audio = scene.get("audio") or {}
            rel = f"assets/voice/scene_{scene['id']}.mp3"
            # Движку уходит текст с ударениями из словаря; хэш от него, чтобы правка словаря
            # переозвучила только сцены с этими словами.
            text = apply_pronunciation(scene["voiceover"].strip(), rules)
            digest = _hash(text, voice)
            path = run_dir / rel
            if audio.get("text_hash") != digest or not path.exists() or audio.get("sec") is None:
                res = retry(lambda: provider.synthesize(text, voice, path),
                            attempts=3, delay_sec=delay, no_retry=(VoiceSetupError,))
                words = [{**w, "text": w["text"].replace(STRESS, "")} for w in res.words]  # субтитры без знаков
                scene["audio"] = {"path": rel, "sec": res.sec, "words": words, "text_hash": digest}
                save_timeline(run_dir, tl)  # сбой сети не отменяет уже готовые сцены
        timed = compute_timings(tl, config["pause_sec"], config["render"]["card_sec"], config["render"]["fps"])
        save_timeline(run_dir, timed)
        (run_dir / "subtitles.srt").write_text(build_srt(timed), "utf-8")
    except Exception as e:
        write_status(run_dir, "tts", "failed", str(e))
        raise
    write_status(run_dir, "tts", "done")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--voice", help="голос ролика «движок:имя», запоминается в timeline.json")
    args = ap.parse_args()
    if args.voice:
        set_voice(Path(args.run), args.voice)
    config = load_config()
    synthesize_scenes(Path(args.run), VoiceRouter(config), config)


if __name__ == "__main__":
    main()
