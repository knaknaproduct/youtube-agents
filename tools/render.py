"""Рендер финального ролика одной командой ffmpeg."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from tools.common import load_config, load_timeline, write_status
from tools.licenses import check_music, parse_licenses
from tools.probe import ffmpeg_has_subtitles, loudness
from tools.timing import subtitle_cues
from tools.validate import validate as validate_stage

DEFAULT_LICENSES = Path("assets/music/LICENSES.md")
MOTION_SCALE = 2  # zoompan считает целыми пикселями: запас размера убирает дрожание
LIMITER = "alimiter=limit=0.84:level=0"  # пики не выше -1.5 дБ, общий уровень не трогает
NO_LIBASS = ("ваш ffmpeg собран без субтитров (нет фильтра subtitles, нужна libass). "
             "Поставьте полную версию: brew install ffmpeg-full и добавьте её в PATH "
             "(см. README, раздел «Установка»), затем откройте новое окно терминала.")
ASS_STYLE_FORMAT = ("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
                    "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
                    "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding")
ASS_EVENT_FORMAT = "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"


def _num(x: float) -> str:
    return f"{x:.3f}".rstrip("0").rstrip(".") or "0"


def _resolve(run_dir: Path, p: str) -> Path:
    path = Path(p)
    return path if path.is_absolute() else Path(run_dir) / path


def _segments(tl: dict, pause: float) -> list[float]:
    scenes = tl["scenes"]
    last = len(scenes) - 1
    return [float(sc["audio"]["sec"]) + (pause if i < last else 0.0) for i, sc in enumerate(scenes)]


def _esc_filter_value(s: str) -> str:
    """Экранирование значения для опции фильтра в одинарных кавычках."""
    s = s.replace("\\", "/")
    for ch in (":", "'", ",", "[", "]", ";"):
        s = s.replace(ch, "\\" + ch)
    return s


def audio_gains(tl: dict, run_dir: Path, config: dict) -> tuple[float, float]:
    """Усиление голоса и музыки в дБ: голос к target_lufs, музыка на заданное число дБ тише."""
    r = config["render"]
    target = float(r["target_lufs"])
    voice = loudness([_resolve(run_dir, sc["audio"]["path"]) for sc in tl["scenes"]])
    voice_db = target - voice if voice is not None else 0.0
    music_file = (tl.get("music") or {}).get("file")
    music = loudness([Path(music_file)], _total_sec(tl, config)) if music_file else None
    music_db = target - float(r["music_below_voice_db"]) - music if music is not None else 0.0
    return voice_db, music_db


def _total_sec(tl: dict, config: dict) -> float:
    return sum(_segments(tl, float(config.get("pause_sec", 0.0))))


def _zoom_filter(i: int, sec: float, zoom: float, w: int, h: int, fps: int) -> str:
    """Чётные сцены наезжают, нечётные отъезжают: ролик не дёргается в одну сторону."""
    frames = max(1, round(sec * fps))
    z = f"1+{zoom}*on/{frames}" if i % 2 == 0 else f"1+{zoom}-{zoom}*on/{frames}"
    return (f"zoompan=z='{z}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s={w}x{h}:fps={fps}")


def _transition_filters(segs: list[float], kind: str, fade: float) -> list[str]:
    n = len(segs)
    if n == 1:
        return ["[v0]null[vcat]"]
    out = []
    prev = "v0"
    start = 0.0
    for i, seg in enumerate(segs[:-1], start=1):
        start += seg
        label = "vcat" if i == n - 1 else f"x{i}"
        out.append(f"[{prev}][v{i}]xfade=transition={kind}:duration={_num(fade)}:"
                   f"offset={_num(start - fade)}[{label}]")
        prev = label
    return out


def build_ffmpeg_cmd(tl: dict, run_dir: Path, config: dict, srt_path: Path, out: Path,
                     voice_db: float = 0.0, music_db: float = 0.0) -> list[str]:
    r = config["render"]
    w, h, fps = int(r["width"]), int(r["height"]), int(r["fps"])
    pause = float(config.get("pause_sec", 0.0))
    scenes = tl["scenes"]
    segs = _segments(tl, pause)
    total = sum(segs)
    n = len(scenes)
    fade = float(r.get("transition_sec", 0.0))
    # Переход заканчивается к началу реплики, поэтому клип появляется на fade секунд раньше.
    lens = [seg + (fade if i else 0.0) for i, seg in enumerate(segs)]

    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    for sc, clip_sec in zip(scenes, lens):
        cmd += ["-t", _num(clip_sec), "-i", str(_resolve(run_dir, sc["clip"]["path"]))]
    for sc in scenes:
        cmd += ["-i", str(_resolve(run_dir, sc["audio"]["path"]))]
    music = tl.get("music") or {}
    has_music = bool(music.get("file"))
    if has_music:
        mpath = Path(music["file"])
        cmd += ["-stream_loop", "-1", "-i", str(mpath)]
        music_fade = float(r["music_fade_out_sec"])

    f = []
    for i, seg in enumerate(segs):
        f.append(
            f"[{i}:v]scale={MOTION_SCALE * w}:{MOTION_SCALE * h}:force_original_aspect_ratio=increase,"
            f"crop={MOTION_SCALE * w}:{MOTION_SCALE * h},"
            f"fps={fps},setsar=1,tpad=stop_mode=clone:stop_duration={_num(lens[i])},"
            f"trim=duration={_num(lens[i])},setpts=PTS-STARTPTS,"
            f"{_zoom_filter(i, lens[i], float(r.get('motion_zoom', 0.0)), w, h, fps)},setsar=1[v{i}]"
        )
        f.append(f"[{n + i}:a]aresample=44100,apad=whole_dur={_num(seg)},"
                 f"atrim=duration={_num(seg)},asetpts=PTS-STARTPTS[a{i}]")
    f += _transition_filters(segs, r.get("transition", "fade"), fade)
    f.append("".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[voice]")
    f.append(f"[vcat]subtitles=filename='{_esc_filter_value(str(srt_path))}'[vout]")
    f.append(f"[voice]volume={voice_db:.2f}dB[vn]")
    if has_music:
        f.append(f"[{2 * n}:a]volume={music_db:.2f}dB,atrim=duration={_num(total)},asetpts=PTS-STARTPTS,"
                 f"afade=t=out:st={_num(max(0.0, total - music_fade))}:d={_num(music_fade)}[mus]")
        f.append(f"[vn][mus]amix=inputs=2:duration=first:normalize=0,{LIMITER}[aout]")
    else:
        f.append(f"[vn]{LIMITER}[aout]")
    cmd += ["-filter_complex", ";".join(f), "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(fps),
            "-c:a", "aac", "-b:a", "192k", "-t", _num(total),
            "-movflags", "+faststart", str(out)]
    return cmd


def ass_escape(text: str) -> str:
    """Текст для поля Text в ASS: { } и \\ не должны стать тегами, перевод строки -> \\N."""
    text = text.replace("\\", "\\\u2060")  # word joiner: «\\N» в тексте не станет переносом
    text = text.replace("{", "\\{").replace("}", "\\}")
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\N")


def _ass_time(t: float) -> str:
    cs = int(round(float(t) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _ass_style(name: str, font: str, size: int, bold: bool, align: int, side: int, margin_v: int,
               outline: int = 3) -> str:
    return (f"Style: {name},{font},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,"
            f"{-1 if bold else 0},0,0,0,100,100,0,0,1,{outline},0,{align},{side},{side},{margin_v},1")


def _ass_color(rgb: str) -> str:
    return f"&H{rgb[4:6]}{rgb[2:4]}{rgb[0:2]}&"


def accent_last_word(title: str, color: str) -> str:
    head, _, last = title.strip().rpartition(" ")
    return f"{ass_escape(head)} {{\\c{color}}}{ass_escape(last)}".strip()


def _word_events(scene: dict, color: str) -> list[str]:
    """Строка субтитров держится на экране, а цвет переходит к произносимому слову."""
    highlight = bool((scene.get("audio") or {}).get("words"))
    events = []
    for chunk in subtitle_cues(scene):
        for i, word in enumerate(chunk):
            end = chunk[i + 1]["start"] if i + 1 < len(chunk) else word["end"]
            text = " ".join(
                f"{{\\c{color}}}{ass_escape(w['text'])}{{\\r}}" if highlight and j == i else ass_escape(w["text"])
                for j, w in enumerate(chunk))
            events.append(f"Dialogue: 0,{_ass_time(word['start'])},{_ass_time(end)},Default,,0,0,0,,{text}")
    return events


def build_ass(tl: dict, config: dict) -> str:
    """ASS с PlayRes = размер кадра (значения стилей в реальных пикселях):
    стиль Default — субтитры внизу, OnScreen — scenes[].on_screen вверху кадра."""
    r = config["render"]
    w, h = int(r["width"]), int(r["height"])
    safe = int(r.get("safe_zone_px", 150))
    side = max(80, safe // 2)
    font = r.get("subtitle_font", "Arial")
    outline = int(r.get("subtitle_outline_px", 3))
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}",
        "WrapStyle: 0", "ScaledBorderAndShadow: yes", "YCbCr Matrix: None", "",
        "[V4+ Styles]", ASS_STYLE_FORMAT,
        _ass_style("Default", font, int(r.get("subtitle_size_px", 60)), False, 2, side,
                   int(r.get("subtitle_margin_bottom_px", 400)), outline),
        _ass_style("OnScreen", font, int(r.get("on_screen_size_px", 72)), True, 8, side,
                   safe + int(r.get("on_screen_margin_top_px", 250)), outline),
        _ass_style("Hook", font, int(r.get("hook_size_px", 130)), True, 8, side,
                   safe + int(r.get("on_screen_margin_top_px", 250)), int(r.get("hook_outline_px", 7))),
        "", "[Events]", ASS_EVENT_FORMAT,
    ]
    color = _ass_color(r.get("subtitle_highlight", "FFD400"))
    for i, sc in enumerate(tl.get("scenes") or []):
        lines += _word_events(sc, color)
        text = str(sc.get("on_screen") or "").strip()
        if text:
            style, shown = ("Hook", accent_last_word(text, color)) if i == 0 else ("OnScreen", ass_escape(text))
            lines.append(f"Dialogue: 1,{_ass_time(sc['start'])},{_ass_time(sc['end'])},"
                         f"{style},,0,0,0,,{shown}")
    return "\n".join(lines) + "\n"


def _fail(run_dir: Path, msg: str) -> RuntimeError:
    write_status(run_dir, "render", "failed", msg)
    return RuntimeError(msg)


def render(run_dir: Path, config: dict, licenses_path: Path = DEFAULT_LICENSES) -> Path:
    run_dir = Path(run_dir)
    tl = load_timeline(run_dir)
    if (tl.get("music") or {}).get("file"):
        try:
            records = parse_licenses(Path(licenses_path)) if Path(licenses_path).exists() else {}
        except ValueError as e:
            raise _fail(run_dir, f"LICENSES.md: {e}")
        errs = check_music(tl, records)
        if errs:
            raise _fail(run_dir, "; ".join(errs))
    problems = []
    for sc in tl.get("scenes") or []:
        sid = sc.get("id")
        a = sc.get("audio") or {}
        if a.get("sec") is None or sc.get("start") is None or sc.get("end") is None:
            problems.append(f"scene {sid}: нет audio.sec/start/end (запустите tts)")
        elif not a.get("path") or not _resolve(run_dir, a["path"]).exists():
            problems.append(f"scene {sid}: нет файла озвучки")
        clip = (sc.get("clip") or {}).get("path")
        if not clip or not _resolve(run_dir, clip).exists():
            problems.append(f"scene {sid}: нет файла клипа")
    if not tl.get("scenes"):
        problems.append("нет сцен")
    # Лицензия клипа обязательна: та же проверка, что validate --stage visuals.
    problems += [e for e in validate_stage(tl, "visuals", config=config) if "clip." in e]
    if not (run_dir / "subtitles.srt").exists():
        problems.append("нет subtitles.srt (запустите tts)")
    if problems:
        raise _fail(run_dir, "; ".join(problems))

    try:
        if not ffmpeg_has_subtitles():
            raise _fail(run_dir, NO_LIBASS)
    except OSError as e:
        raise _fail(run_dir, f"ffmpeg не найден: {e}")

    out = run_dir / "final.mp4"
    tmp = Path(tempfile.mkdtemp(prefix="smm_render_"))
    try:
        ass = tmp / "subs.ass"
        ass.write_text(build_ass(tl, config), "utf-8")
        cmd = build_ffmpeg_cmd(tl, run_dir, config, ass, out, *audio_gains(tl, run_dir, config))
        proc = subprocess.run(cmd, capture_output=True, text=True)
    except (OSError, RuntimeError) as e:
        raise _fail(run_dir, f"ffmpeg: {e}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if proc.returncode != 0:
        tail = (proc.stderr or "")[-1500:]
        raise _fail(run_dir, f"ffmpeg завершился с кодом {proc.returncode}: {tail}")
    write_status(run_dir, "render", "done", str(out))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    args = ap.parse_args(argv)
    try:
        print(render(Path(args.run), load_config()))
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
