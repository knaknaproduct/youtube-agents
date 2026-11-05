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


def scene(sid: str = "1-1", text: str = "Привет", vtype: str = "stock", **visual) -> dict:
    return {"id": sid, "voiceover": text, "on_screen": "", "visual": {"type": vtype, "query": "space", **visual}}


def stock_visual(n: int = 1) -> dict:
    return {"path": f"assets/clips/{n}.mp4", "source": "Pixabay", "url": f"https://example.com/{n}",
            "license": "Pixabay Content License", "attribution": "", "width": 1920, "height": 1080}


def timeline(chapters: int = 3, scenes_per_chapter: int = 1, target_sec: int = 120, **extra) -> dict:
    """Timeline с главами; сцены со стоковыми кадрами и разными ссылками."""
    out, n = [], 0
    for c in range(1, chapters + 1):
        scenes = []
        for i in range(1, scenes_per_chapter + 1):
            n += 1
            scenes.append(scene(f"{c}-{i}", " ".join(["слово"] * 20), **stock_visual(n)))
        out.append({"id": c, "title": f"Глава {c}", "scenes": scenes})
    return {"channel": "science", "target_sec": target_sec, "music": [], "chapters": out, **extra}


def small_config(config: dict) -> dict:
    """Маленький кадр и короткая заставка: сборка в тестах занимает секунды."""
    return {**config, "retry_delay_sec": 0,
            "render": {**config["render"], "width": 320, "height": 180, "card_sec": 1, "on_screen_size_px": 20}}


def prepare_run(run, config: dict, chapters: int = 3) -> Path:
    """Папка запуска с клипами, заставками, голосом и субтитрами. Возвращает путь к LICENSES.md."""
    from tools.tts import synthesize_scenes
    run = Path(run)
    (run / "assets" / "clips").mkdir(parents=True)
    (run / "assets" / "graphics").mkdir(parents=True)
    tl = timeline(chapters=chapters)
    for n, ch in enumerate(tl["chapters"], 1):
        make_clip(run / f"assets/graphics/card_{ch['id']}.mp4", config["render"]["card_sec"], 320, 180)
        sc = ch["scenes"][0]
        sc["voiceover"] = "Реплика про космос"
        sc["on_screen"] = f"Факт {n}"
        make_clip(run / sc["visual"]["path"], 4, 320, 180)
    (run / "timeline.json").write_text(_json.dumps(tl, ensure_ascii=False, indent=2), "utf-8")
    synthesize_scenes(run, FakeProvider(real_audio=True), config)
    licenses = run / "LICENSES.md"
    licenses.write_text(
        "| file | source | url | license | attribution_required | downloaded | screenshot |\n"
        "|---|---|---|---|---|---|---|\n"
        "| track.mp3 | test | https://example.com | test | no | 2026-11-05 | none.png |\n", "utf-8")
    return licenses
