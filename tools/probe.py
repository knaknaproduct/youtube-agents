"""ffprobe wrappers (argument lists only, no shell)."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path


SILENCE_LUFS = -60.0


def _ffprobe(path: Path) -> dict:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
        capture_output=True, text=True, encoding="utf-8",
    )
    if r.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {path}: {r.stderr.strip()}")
    return json.loads(r.stdout)


def _rate(s: str) -> float:
    num, _, den = (s or "0/1").partition("/")
    den_f = float(den) if den else 1.0
    return float(num) / den_f if den_f else 0.0


def probe_video(path: Path) -> dict:
    data = _ffprobe(Path(path))
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise RuntimeError(f"{path}: no video stream")
    duration = data.get("format", {}).get("duration") or video.get("duration") or 0
    return {
        "width": int(video["width"]),
        "height": int(video["height"]),
        "fps": _rate(video.get("avg_frame_rate") or video.get("r_frame_rate")),
        "duration": float(duration),
        "has_audio": any(s.get("codec_type") == "audio" for s in streams),
    }


def stream_seconds(path: Path) -> dict[str, float]:
    """Длительность дорожек файла: {"video": ..., "audio": ...}."""
    streams = _ffprobe(Path(path)).get("streams", [])
    return {s["codec_type"]: float(s["duration"]) for s in streams if s.get("duration")}


def clip_duration(path: Path) -> float:
    return probe_video(path)["duration"]


def media_duration(path: Path) -> float:
    """Длительность любого медиафайла, в том числе только аудио (озвучка)."""
    return float(_ffprobe(Path(path)).get("format", {}).get("duration") or 0)


def loudness(paths: list[Path], max_sec: float | None = None) -> float | None:
    """Средняя громкость файлов подряд в LUFS. None — там тишина, усиливать нечего."""
    n = len(paths)
    limit = ["-t", str(max_sec)] if max_sec else []
    inputs = [arg for p in paths for arg in (*limit, "-i", str(p))]
    chain = "".join(f"[{i}:a]" for i in range(n)) + f"concat=n={n}:v=0:a=1,ebur128=framelog=quiet"
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", *inputs, "-filter_complex", chain, "-f", "null", "-"],
                       capture_output=True, text=True)
    found = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr or "")
    if r.returncode != 0 or not found:
        raise RuntimeError(f"не удалось измерить громкость: {(r.stderr or '')[-300:]}")
    value = float(found[-1])
    return value if value > SILENCE_LUFS else None


def ffmpeg_has_subtitles() -> bool:
    """True, если ffmpeg собран с libass (есть фильтр `subtitles`). OSError — ffmpeg не найден."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True)
    return any(" subtitles " in line for line in (r.stdout or "").splitlines())
