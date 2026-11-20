"""Сборка ролика: каждая глава отдельным файлом, затем склейка без перекодирования видео."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from tools.audio_mix import mix_audio
from tools.channels import load_style
from tools.common import effective_config, effective_style, iter_scenes, load_config, load_timeline, write_status
from tools.licenses import parse_licenses
from tools.probe import ffmpeg_has_subtitles
from tools.timing import frame_sec, scene_segments
from tools.validate import validate as validate_stage

DEFAULT_LICENSES = Path("assets/music/LICENSES.md")
STILL_TYPES = ("archive", "drawing")  # неподвижные картинки с наездом камеры
SAMPLE_RATE = 48000
TV_FRAME = "format=pix_fmts=yuv420p:color_ranges=tv"  # главы склеиваются копированием, диапазон у всех один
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


def _esc_filter_value(s: str) -> str:
    """Экранирование значения для опции фильтра в одинарных кавычках."""
    s = s.replace("\\", "/")
    for ch in (":", "'", ",", "[", "]", ";"):
        s = s.replace(ch, "\\" + ch)
    return s


def concat_file_line(path: Path) -> str:
    """Строка списка для склейки: апостроф в пути закрывает кавычки ffmpeg."""
    escaped = str(path).replace("'", "'\\''")
    return f"file '{escaped}'"


def card_path(chapter: dict) -> str:
    return f"assets/graphics/card_{chapter['id']}.mp4"


def chapter_file(run_dir: Path, chapter: dict) -> Path:
    return Path(run_dir) / "chapters" / f"{int(chapter['id']):02d}.mp4"


def _zoom_filter(i: int, sec: float, zoom: float, fps: int) -> str:
    """Чётные сцены наезжают, нечётные отъезжают: ролик не дёргается в одну сторону.
    perspective считает дробные координаты: zoompan округляет их, и кадр дрожит."""
    frames = max(1, round(sec * fps))
    move = f"{zoom / 2}*(in/{frames})" if i % 2 == 0 else f"{zoom / 2}*(1-in/{frames})"
    return (f"perspective=x0='W*{move}':y0='H*{move}':x1='W*(1-{move})':y1='H*{move}':"
            f"x2='W*{move}':y2='H*(1-{move})':x3='W*(1-{move})':y3='H*(1-{move})':"
            "interpolation=cubic:eval=frame")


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


def _chapter_segments(chapter: dict, config: dict) -> list[float]:
    r = config["render"]
    fps = int(r["fps"])
    return [frame_sec(float(r["card_sec"]), fps)] + scene_segments(chapter, float(config["pause_sec"]), fps)


def build_chapter_cmd(chapter: dict, run_dir: Path, config: dict, ass_path: Path, out: Path) -> list[str]:
    r = config["render"]
    w, h, fps = int(r["width"]), int(r["height"]), int(r["fps"])
    fade = float(r["transition_sec"])
    segs = _chapter_segments(chapter, config)
    # Переход заканчивается к началу реплики, поэтому кадр появляется на fade секунд раньше.
    lens = [seg + (fade if i else 0.0) for i, seg in enumerate(segs)]
    visuals = [{"type": "card", "path": card_path(chapter)}] + [sc["visual"] for sc in chapter["scenes"]]
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    filters = []
    for i, (visual, sec) in enumerate(zip(visuals, lens)):
        path = str(_resolve(run_dir, visual["path"]))
        if visual["type"] in STILL_TYPES:
            cmd += ["-loop", "1", "-framerate", str(fps), "-t", _num(sec), "-i", path]
            filters.append(
                f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,format=yuv444p,"
                f"{_zoom_filter(i, sec, float(r['motion_zoom']), fps)},"
                f"trim=duration={_num(sec)},setpts=PTS-STARTPTS,{TV_FRAME},setsar=1[v{i}]")
        else:
            cmd += ["-t", _num(sec), "-i", path]
            filters.append(
                f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps={fps},setsar=1,"
                f"tpad=stop_mode=clone:stop_duration={_num(sec)},trim=duration={_num(sec)},"
                f"setpts=PTS-STARTPTS,{TV_FRAME}[v{i}]")
    filters += _transition_filters(segs, r["transition"], fade)
    filters.append(f"[vcat]subtitles=filename='{_esc_filter_value(str(ass_path))}'[vout]")
    return cmd + ["-filter_complex", ";".join(filters), "-map", "[vout]", "-an",
                  "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                  "-r", str(fps), "-t", _num(sum(segs)), str(out)]


def build_voice_cmd(chapter: dict, run_dir: Path, config: dict, out: Path) -> list[str]:
    """Голос главы: тишина на заставке, затем реплики, каждая растянута до длины своей сцены."""
    segs = _chapter_segments(chapter, config)
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
           "-f", "lavfi", "-t", _num(segs[0]), "-i", f"anullsrc=r={SAMPLE_RATE}:cl=stereo"]
    filters = []
    for i, (sc, seg) in enumerate(zip(chapter["scenes"], segs[1:]), start=1):
        cmd += ["-i", str(_resolve(run_dir, sc["audio"]["path"]))]
        filters.append(f"[{i}:a]aresample={SAMPLE_RATE},aformat=channel_layouts=stereo,"
                       f"apad=whole_dur={_num(seg)},atrim=duration={_num(seg)},asetpts=PTS-STARTPTS[a{i}]")
    n = len(segs)
    filters.append("[0:a]" + "".join(f"[a{i}]" for i in range(1, n)) + f"concat=n={n}:v=0:a=1[voice]")
    return cmd + ["-filter_complex", ";".join(filters), "-map", "[voice]", "-c:a", "pcm_s16le", str(out)]


def ass_escape(text: str) -> str:
    """Текст для поля Text в ASS: { } и \\ не должны стать тегами, перевод строки -> \\N."""
    text = text.replace("\\", "\\⁠")  # word joiner: «\\N» в тексте не станет переносом
    text = text.replace("{", "\\{").replace("}", "\\}")
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\N")


def _ass_time(t: float) -> str:
    cs = int(round(float(t) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _ass_style(name: str, font: str, size: int, bold: bool, align: int, side: int, margin_v: int,
               outline: int = 3, primary: str = "FFFFFF") -> str:
    c = f"&H00{primary[4:6]}{primary[2:4]}{primary[0:2]}"
    return (f"Style: {name},{font},{size},{c},{c},&H00000000,&H00000000,"
            f"{-1 if bold else 0},0,0,0,100,100,0,0,1,{outline},0,{align},{side},{side},{margin_v},1")


def _ass_color(rgb: str) -> str:
    return f"&H{rgb[4:6]}{rgb[2:4]}{rgb[0:2]}&"


def accent_last_word(title: str, color: str) -> str:
    head, _, last = title.strip().rpartition(" ")
    return f"{ass_escape(head)} {{\\c{color}}}{ass_escape(last)}".strip()


OWN_TEXT_VISUALS = ("number", "chart", "line")


def scene_caption(sc: dict) -> str:
    """Надпись поверх кадра. Карточка, график, кадр line-story и рисунок с плашкой или репликой
    показывают свой текст, и вторая надпись налезла бы на него."""
    visual = sc.get("visual") or {}
    spec = visual.get("spec") or {}
    items = [*(spec.get("items") or []), *(i for p in spec.get("panels") or [] for i in p.get("items") or [])]
    if visual.get("type") in OWN_TEXT_VISUALS or any(i.get("kind") in ("board", "bubble") for i in items):
        return ""
    return str(sc.get("on_screen") or "").strip()


def build_chapter_ass(chapter: dict, config: dict, style: dict) -> str:
    """Ключевые слова главы: время отсчитывается от начала файла главы."""
    r = config["render"]
    w, h = int(r["width"]), int(r["height"])
    margin = int(r["on_screen_margin_px"])
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}",
        "WrapStyle: 0", "ScaledBorderAndShadow: yes", "YCbCr Matrix: None", "",
        "[V4+ Styles]", ASS_STYLE_FORMAT,
        _ass_style("OnScreen", style["font"], int(r["on_screen_size_px"]), False, 1, margin, margin,
                   int(r["on_screen_outline_px"])),
        "", "[Events]", ASS_EVENT_FORMAT,
    ]
    for sc in chapter["scenes"]:
        text = scene_caption(sc)
        if text:
            start = sc["start"] - chapter["start"]
            end = min(start + float(r["on_screen_sec"]), sc["end"] - chapter["start"])
            lines.append(f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},OnScreen,,0,0,0,,{ass_escape(text)}")
    return "\n".join(lines) + "\n"


def chapter_fingerprint(chapter: dict, run_dir: Path, config: dict, style: dict) -> str:
    """Отпечаток всего, от чего зависит файл главы."""
    def size(rel: str) -> int:
        path = _resolve(run_dir, rel)
        return path.stat().st_size if path.exists() else -1

    def frame(sc: dict) -> dict:
        """Перерисованный кадр может совпасть по размеру: рисунки сравниваем по содержимому."""
        path = _resolve(run_dir, sc["visual"]["path"])
        if sc["visual"]["type"] not in ("drawing", "line") or not path.exists():
            return {}
        return {"frame": hashlib.sha256(path.read_bytes()).hexdigest()}

    data = {
        "render": config["render"], "pause": config["pause_sec"], "style": style,
        "chapter": chapter["id"], "card": size(card_path(chapter)),
        "scenes": [{
            "id": sc["id"], "on_screen": scene_caption(sc),
            "visual": sc["visual"], "visual_size": size(sc["visual"]["path"]),
            "voice": sc["audio"].get("text_hash"), "sec": sc["audio"]["sec"],
            "voice_size": size(sc["audio"]["path"]), **frame(sc),
        } for sc in chapter["scenes"]],
    }
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def _ffmpeg(cmd: list[str]) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg завершился с кодом {proc.returncode}: {(proc.stderr or '')[-1500:]}")


def render_chapter(chapter: dict, run_dir: Path, config: dict, style: dict) -> Path:
    """Собирает главу, если её входные данные изменились. Готовым файл считается только
    после записи отпечатка: прерванная сборка не оставит неполный файл под готовым именем."""
    run_dir = Path(run_dir)
    out = chapter_file(run_dir, chapter)
    voice, stamp = out.with_suffix(".wav"), out.with_suffix(".hash")
    fingerprint = chapter_fingerprint(chapter, run_dir, config, style)
    if stamp.exists() and stamp.read_text("utf-8") == fingerprint and out.exists() and voice.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="youtube_chapter_"))
    part_video, part_voice = out.with_suffix(".part.mp4"), out.with_suffix(".part.wav")
    try:
        ass = tmp / "chapter.ass"
        ass.write_text(build_chapter_ass(chapter, config, style), "utf-8")
        _ffmpeg(build_chapter_cmd(chapter, run_dir, config, ass, part_video))
        _ffmpeg(build_voice_cmd(chapter, run_dir, config, part_voice))
        stamp.unlink(missing_ok=True)
        os.replace(part_video, out)
        os.replace(part_voice, voice)
        stamp.write_text(fingerprint, "utf-8")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        part_video.unlink(missing_ok=True)
        part_voice.unlink(missing_ok=True)
    return out


def _fail(run_dir: Path, msg: str) -> RuntimeError:
    write_status(run_dir, "render", "failed", msg)
    return RuntimeError(msg)


def _problems(tl: dict, run_dir: Path, config: dict, licenses_path: Path) -> list[str]:
    source_file = run_dir / "sources.md"
    sources = source_file.read_text("utf-8") if source_file.exists() else ""
    problems = validate_stage(tl, "visuals", config=config, sources=sources)
    if tl.get("music"):
        records = parse_licenses(licenses_path) if licenses_path.exists() else {}
        problems += validate_stage(tl, "render", licenses=records, config=config)
    if not tl.get("chapters"):
        problems.append("нет глав")
    for ch in tl.get("chapters") or []:
        if not _resolve(run_dir, card_path(ch)).exists():
            problems.append(f"глава {ch.get('id')}: нет заставки (запустите tools.graphics)")
        if ch.get("start") is None:
            problems.append(f"глава {ch.get('id')}: нет времени (запустите tts)")
    for sc in iter_scenes(tl):
        sid = sc.get("id")
        audio = sc.get("audio") or {}
        if audio.get("sec") is None or sc.get("start") is None:
            problems.append(f"scene {sid}: нет audio.sec/start (запустите tts)")
        elif not audio.get("path") or not _resolve(run_dir, audio["path"]).exists():
            problems.append(f"scene {sid}: нет файла озвучки")
        path = (sc.get("visual") or {}).get("path")
        if not path or not _resolve(run_dir, path).exists():
            problems.append(f"scene {sid}: нет файла кадра")
    if not (run_dir / "subtitles.srt").exists():
        problems.append("нет subtitles.srt (запустите tts)")
    return problems


def _list_file(paths: list[Path], out: Path) -> Path:
    out.write_text("\n".join(concat_file_line(p.resolve()) for p in paths) + "\n", "utf-8")
    return out


def _join(chapters: list[Path], tl: dict, run_dir: Path, config: dict) -> Path:
    """Склейка глав: видео копируется как есть, звук сводится одним проходом."""
    work = run_dir / "chapters"
    videos = _list_file(chapters, work / "video.txt")
    voices = _list_file([p.with_suffix(".wav") for p in chapters], work / "voice.txt")
    voice = work / "voice.wav"
    head = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0"]
    _ffmpeg([*head, "-i", str(voices), "-c", "copy", str(voice)])
    mix = mix_audio(voice, tl, tl["chapters"][-1]["end"], config, work / "mix.wav")
    out, part = run_dir / "final.mp4", run_dir / "final.part.mp4"
    _ffmpeg([*head, "-i", str(videos), "-i", str(mix), "-map", "0:v", "-map", "1:a",
             "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest",
             "-movflags", "+faststart", str(part)])
    os.replace(part, out)
    return out


def render(run_dir: Path, config: dict, licenses_path: Path = DEFAULT_LICENSES) -> Path:
    run_dir = Path(run_dir)
    tl = load_timeline(run_dir)
    config = effective_config(config, tl)
    try:
        problems = _problems(tl, run_dir, config, Path(licenses_path))
    except ValueError as e:
        raise _fail(run_dir, f"LICENSES.md: {e}")
    if problems:
        raise _fail(run_dir, "; ".join(problems))
    try:
        if not ffmpeg_has_subtitles():
            raise _fail(run_dir, NO_LIBASS)
    except OSError as e:
        raise _fail(run_dir, f"ffmpeg не найден: {e}")
    style = effective_style(load_style(tl["channel"]), config)
    try:
        chapters = [render_chapter(ch, run_dir, config, style) for ch in tl["chapters"]]
        out = _join(chapters, tl, run_dir, config)
    except (OSError, RuntimeError) as e:
        raise _fail(run_dir, str(e))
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
