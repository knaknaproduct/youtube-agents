"""Shared test helpers. Import: `from tests.helpers import make_clip, make_tone, needs_ffmpeg`."""
from __future__ import annotations
import shutil
import subprocess
from pathlib import Path

import pytest

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def _run(args: list[str]) -> None:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], check=True)


def make_clip(path, sec: float, w: int = 1080, h: int = 1920, audio: bool = False, color: str | None = None) -> Path:
    path = Path(path)
    src = f"color=c={color}:size={w}x{h}:rate=30:duration={sec}" if color else f"testsrc=size={w}x{h}:rate=30:duration={sec}"
    args = ["-f", "lavfi", "-i", src]
    if audio:
        args += ["-f", "lavfi", "-i", f"anullsrc=r=44100:cl=stereo:d={sec}", "-c:a", "aac"]
    args += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "30", "-t", str(sec), str(path)]
    _run(args)
    return path


def make_tone(path, sec: float) -> Path:
    path = Path(path)
    _run(["-f", "lavfi", "-i", f"sine=frequency=440:duration={sec}", str(path)])
    return path


import json as _json

from tools.probe import clip_duration
from tools.tts import TTSResult


class FakeProvider:
    """Тестовый провайдер: 0.5 с на слово. real_audio=True пишет настоящий звук (для рендера)."""

    def __init__(self, real_audio: bool = False):
        self.calls = 0
        self.voices = []
        self.real_audio = real_audio

    def synthesize(self, text, voice, out_path):
        self.calls += 1
        self.voices.append(voice)
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        words = [
            {"text": w, "start": i * 0.5, "end": (i + 1) * 0.5}
            for i, w in enumerate(text.split())
        ]
        sec = len(words) * 0.5
        if self.real_audio:
            make_tone(out_path, sec)
        else:
            out_path.write_bytes(b"fake-mp3")
        return TTSResult(sec=sec, words=words)


_TEXTS = {
    "ru": ["Первая сцена про кофе", "Вторая сцена про зерна и вкус"],
    "en": ["First scene about coffee", "Second scene about beans and taste"],
}


def prepare_run(run, lang: str) -> Path:
    """Создаёт папку запуска с timeline (2 сцены), клипами и музыкой. Возвращает путь к LICENSES.md."""
    run = Path(run)
    (run / "assets" / "clips").mkdir(parents=True)
    scenes = []
    for i, text in enumerate(_TEXTS[lang], 1):
        rel = f"assets/clips/scene_{i}.mp4"
        make_clip(run / rel, 6)
        scenes.append({
            "id": i, "voiceover": text, "on_screen": f"Сцена {i}", "stock_query": "coffee",
            "clip": {"path": rel, "source": "test", "url": "https://example.com",
                     "license": "test", "attribution": ""},
        })
    music_dir = run / "music"
    music_dir.mkdir()
    track = make_tone(music_dir / "track.mp3", 30)
    licenses = music_dir / "LICENSES.md"
    licenses.write_text(
        "| file | source | url | license | attribution_required | downloaded | screenshot |\n"
        "|---|---|---|---|---|---|---|\n"
        "| track.mp3 | test | https://example.com | test | no | 2026-11-03 | none.png |\n",
        "utf-8")
    tl = {"lang": lang, "platform": "reels", "target_sec": 30, "scenes": scenes,
          "music": {"file": str(track)}}
    (run / "timeline.json").write_text(_json.dumps(tl, ensure_ascii=False, indent=2), "utf-8")
    return licenses


def durations_of(tl: dict, run) -> dict:
    """{clip.path: длительность}, ключи как в timeline (как их ищет validate)."""
    out = {}
    for sc in tl.get("scenes") or []:
        p = (sc.get("clip") or {}).get("path")
        if p:
            fp = Path(p) if Path(p).is_absolute() else Path(run) / p
            out[p] = clip_duration(fp)
    return out
