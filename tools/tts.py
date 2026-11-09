"""Озвучка сцен: подменяемый провайдер TTS, тайминги и субтитры."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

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


TAIL_SEC = 0.3


def edge_sec(words: list[dict], probe_sec: float) -> float:
    """Длительность реплики: конец последнего слова + 0.3 с (чтобы не съесть последний слог),
    но не длиннее самого файла. Без меток слов — длительность файла."""
    if not words:
        return float(probe_sec)
    return min(float(probe_sec), float(words[-1]["end"]) + TAIL_SEC)


def pick_voice(config: dict, channel: str | None = None) -> str:
    """Голос канала из config.yaml, если он задан, иначе общий русский."""
    voices = config["voices"]
    return voices.get(channel) or voices["ru"]


def _hash(text: str, voice: str) -> str:
    """Кэш озвучки: меняется текст или голос из config.yaml — сцена переозвучивается."""
    return hashlib.sha256(f"{voice}\n{text.strip()}".encode("utf-8")).hexdigest()


def synthesize_scenes(run_dir: Path, provider: TTSProvider, config: dict) -> None:
    run_dir = Path(run_dir)
    try:
        tl = load_timeline(run_dir)
        config = effective_config(config, tl)
        voice = pick_voice(config, tl.get("channel"))
        delay = config.get("retry_delay_sec", 1.0)
        for scene in iter_scenes(tl):
            audio = scene.get("audio") or {}
            rel = f"assets/voice/scene_{scene['id']}.mp3"
            digest = _hash(scene["voiceover"], voice)
            path = run_dir / rel
            if audio.get("text_hash") != digest or not path.exists() or audio.get("sec") is None:
                text = scene["voiceover"].strip()
                res = retry(lambda: provider.synthesize(text, voice, path),
                            attempts=3, delay_sec=delay)
                scene["audio"] = {"path": rel, "sec": res.sec, "words": res.words, "text_hash": digest}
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
    args = ap.parse_args()
    synthesize_scenes(Path(args.run), EdgeTTSProvider(), load_config())


if __name__ == "__main__":
    main()
