"""Сведение звука всего ролика: голос, несколько треков со сменой между главами."""
from __future__ import annotations

import subprocess
from pathlib import Path

from tools.probe import loudness

LIMITER = "alimiter=limit=0.84:level=0"  # пики не выше -1.5 дБ, общий уровень не трогает
SAMPLE_RATE = 48000


def music_plan(tl: dict, total_sec: float, crossfade: float) -> list[dict]:
    """Где играет каждый трек: от своей главы до следующего трека плюс время смены."""
    starts = {ch["id"]: ch["start"] for ch in tl.get("chapters") or []}
    music = sorted(tl.get("music") or [], key=lambda m: m["from_chapter"])
    plan = []
    for i, track in enumerate(music):
        start = starts[track["from_chapter"]]
        last = i == len(music) - 1
        end = total_sec if last else min(starts[music[i + 1]["from_chapter"]] + crossfade, total_sec)
        plan.append({"file": track["file"], "start": start, "end": end})
    return plan


def _track_filter(i: int, part: dict, gain_db: float, fade_in: float, fade_out: float) -> str:
    sec = part["end"] - part["start"]
    chain = [f"aresample={SAMPLE_RATE}", "aformat=channel_layouts=stereo", f"volume={gain_db:.2f}dB",
             f"atrim=duration={sec:.3f}", "asetpts=PTS-STARTPTS"]
    if fade_in:
        chain.append(f"afade=t=in:d={min(fade_in, sec):.3f}")
    chain.append(f"afade=t=out:st={max(0.0, sec - fade_out):.3f}:d={min(fade_out, sec):.3f}")
    chain.append(f"adelay={round(part['start'] * 1000)}:all=1")
    return f"[{i}:a]" + ",".join(chain) + f"[m{i}]"


def mix_audio(voice_wav: Path, tl: dict, total_sec: float, config: dict, out: Path) -> Path:
    r = config["render"]
    target = float(r["target_lufs"])
    crossfade = float(r["music_crossfade_sec"])
    voice = loudness([Path(voice_wav)])
    voice_db = target - voice if voice is not None else 0.0
    plan = music_plan(tl, total_sec, crossfade)
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(voice_wav)]
    filters = [f"[0:a]volume={voice_db:.2f}dB[vn]"]
    for i, part in enumerate(plan, start=1):
        cmd += ["-stream_loop", "-1", "-i", str(part["file"])]
        sec = part["end"] - part["start"]
        level = loudness([Path(part["file"])], sec)
        gain = target - float(r["music_below_voice_db"]) - level if level is not None else 0.0
        last = i == len(plan)
        filters.append(_track_filter(i, part, gain, crossfade if i > 1 else 0.0,
                                     float(r["music_fade_out_sec"]) if last else crossfade))
    labels = "[vn]" + "".join(f"[m{i}]" for i in range(1, len(plan) + 1))
    filters.append(f"{labels}amix=inputs={len(plan) + 1}:duration=first:normalize=0,{LIMITER}[aout]")
    cmd += ["-filter_complex", ";".join(filters), "-map", "[aout]", "-c:a", "pcm_s16le", str(out)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"не удалось свести звук: {(proc.stderr or '')[-800:]}")
    return Path(out)
