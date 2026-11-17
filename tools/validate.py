"""Stage validation for timeline.json / topics.json."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from tools.archive_search import _allowed, load_refs
from tools.cast import load_cast
from tools.common import effective_config, iter_scenes, load_config, load_timeline
from tools.drawing import check_spec, text_measure
from tools.line import check_line_spec
from tools.licenses import check_music, parse_licenses
from tools.probe import clip_duration, probe_video, stream_seconds
from tools.timing import estimate_sec

STAGES = ("script", "visuals", "tts", "render")
FILE_TYPES = ("stock", "archive")
GENERATED_TYPES = ("map", "chart", "timeline", "drawing", "number", "line")
SOURCED_TYPES = ("chart", "timeline", "number")
VISUAL_TYPES = FILE_TYPES + GENERATED_TYPES
LONG_VIDEO_SEC = 600
LONG_MIN_CHAPTERS, LONG_MAX_CHAPTERS = 6, 10
MIN_CHAPTERS = 3
MAX_AV_DIFF_SEC = 0.1


def allowed_visuals(config: dict) -> tuple[str, ...]:
    """Типы кадров в запуске с форматом."""
    if config.get("line"):
        return ("line", "number", "map", "chart", "timeline")
    if not config.get("graphics"):
        return ("drawing",)
    return ("drawing", "number", "map", "chart", "timeline") if config.get("painting") else ("drawing", "map", "chart", "timeline")


TOPIC_TEXT = ("title", "hook", "why", "demand", "gap", "risks")
TOPIC_SCORES = ("demand", "gap", "story", "visuals", "facts")
MIN_REJECTED = 10
MAX_VIDEO_TITLE = 70


def validate_topics(data: dict) -> list[str]:
    topics = data.get("topics") or []
    errs = []
    if len(topics) != 5:
        errs.append(f"topics: нужно ровно 5 тем, найдено {len(topics)}")
    for i, t in enumerate(topics):
        tid = t.get("id", i)
        for f in TOPIC_TEXT:
            if not str(t.get(f) or "").strip():
                errs.append(f"topic {tid}: пустое поле '{f}'")
        pack = t.get("packaging") if isinstance(t.get("packaging"), dict) else {}
        for f in ("video_title", "thumbnail"):
            if not str(pack.get(f) or "").strip():
                errs.append(f"topic {tid}: пустое поле 'packaging.{f}'")
        if len(str(pack.get("video_title") or "")) > MAX_VIDEO_TITLE:
            errs.append(f"topic {tid}: packaging.video_title длиннее {MAX_VIDEO_TITLE} символов")
        scores = t.get("scores") if isinstance(t.get("scores"), dict) else {}
        for f in TOPIC_SCORES:
            v = scores.get(f)
            if not (isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 5):
                errs.append(f"topic {tid}: scores.{f} должно быть целым от 1 до 5")
        if len([s for s in (t.get("sources") or []) if str(s).strip()]) < 2:
            errs.append(f"topic {tid}: нужно минимум 2 источника")
    rejected = [r for r in (data.get("rejected") or [])
                if isinstance(r, dict) and str(r.get("title") or "").strip() and str(r.get("reason") or "").strip()]
    if len(rejected) < MIN_REJECTED:
        errs.append(f"rejected: нужно минимум {MIN_REJECTED} отброшенных тем с title и reason, "
                    f"найдено {len(rejected)}")
    return errs


def duration_limits(tl: dict, config: dict) -> tuple[float, float]:
    target = float(tl.get("target_sec") or config["target_sec"])
    tol = float(config["duration_tolerance"])
    return round(target * (1 - tol), 3), round(target * (1 + tol), 3)


def _chapter_count(tl: dict, cfg: dict) -> list[str]:
    n = len(tl.get("chapters") or [])
    target = float(tl.get("target_sec") or cfg["target_sec"])
    lo, hi = (LONG_MIN_CHAPTERS, LONG_MAX_CHAPTERS) if target >= LONG_VIDEO_SEC else (MIN_CHAPTERS, None)
    if n < lo or (hi and n > hi):
        need = f"{lo}–{hi}" if hi else f"минимум {lo}"
        return [f"script: нужно {need} глав, найдено {n}"]
    return []


def _script(tl: dict, cfg: dict) -> list[str]:
    errs = _chapter_count(tl, cfg)
    max_sec = float(cfg["max_scene_sec"])
    chapters = tl.get("chapters") or []
    for n, ch in enumerate(chapters, 1):
        if not str(ch.get("title") or "").strip():
            errs.append(f"глава {ch.get('id', n)}: пустое название")
    seen = set()
    total = len(chapters) * float(cfg["render"]["card_sec"])
    for sc in iter_scenes(tl):
        sid = sc.get("id")
        if sid in seen:
            errs.append(f"scene {sid}: повторяющийся id")
        seen.add(sid)
        vo = (sc.get("voiceover") or "").strip()
        if not vo:
            errs.append(f"scene {sid}: пустой voiceover")
        else:
            est = estimate_sec(vo)
            total += est
            if est > max_sec:
                errs.append(f"scene {sid}: реплика около {est:.1f} с, больше {max_sec:.0f} с, разбейте на две сцены")
        vtype = (sc.get("visual") or {}).get("type")
        if vtype not in VISUAL_TYPES:
            errs.append(f"scene {sid}: неизвестный visual.type {vtype!r}")
        elif tl.get("format") and vtype not in allowed_visuals(cfg):
            errs.append(f"scene {sid}: кадр {vtype} не разрешён форматом {tl['format']}")
    lo, hi = duration_limits(tl, cfg)
    if not lo <= total <= hi:
        errs.append(f"script: оценка {total:.0f} с вне границ {lo:.0f}–{hi:.0f} с")
    return errs


def _repeats(tl: dict, field: str) -> list[str]:
    owners: dict[str, list] = {}
    for sc in iter_scenes(tl):
        value = (sc.get("visual") or {}).get(field)
        if value:
            owners.setdefault(value, []).append(sc.get("id"))
    return [f"сцены {', '.join(str(i) for i in ids)}: повтор кадра ({field}: {value})"
            for value, ids in owners.items() if len(ids) > 1]


def _painting_refs(sid, painting: dict, tl: dict, run_dir: Path, channels_root: Path) -> list[str]:
    """Герои и образцы рисованного кадра: есть в канале и в refs.json, лицензия годится."""
    errs: list[str] = []
    if not isinstance(painting, dict):
        return errs
    cast = load_cast(tl["channel"], channels_root)
    errs += [f"scene {sid}: неизвестный герой {cid}" for cid in painting.get("cast") or [] if cid not in cast]
    refs = load_refs(run_dir)
    for name in painting.get("refs") or []:
        if name not in refs:
            errs.append(f"scene {sid}: образца {name} нет в assets/refs/refs.json")
        elif not _allowed(str(refs[name].get("license") or "")):
            errs.append(f"scene {sid}: лицензия образца {name} ({refs[name].get('license')}) не годится")
    return errs


def _drawings(tl: dict, cfg: dict, run_dir: Path | None = None, channels_root: Path = Path("channels")) -> list[str]:
    """Брак рисованных кадров запуска с форматом."""
    errs: list[str] = []
    owners: dict[str, list] = {}
    measure = None
    for sc in iter_scenes(tl):
        v = sc.get("visual") or {}
        if v.get("type") == "line" and v.get("spec"):
            errs += [f"scene {sc.get('id')}: {e}" for e in check_line_spec(v["spec"], sc.get("voiceover") or "")]
            owners.setdefault(json.dumps(v["spec"], sort_keys=True), []).append(sc.get("id"))
            continue
        if v.get("type") != "drawing" or not v.get("spec"):
            continue
        measure = measure or text_measure(cfg["drawing_font_file"])
        errs += [f"scene {sc.get('id')}: {e}" for e in check_spec(v["spec"], measure)]
        if run_dir is not None and v["spec"].get("painting") is not None:
            errs += _painting_refs(sc.get("id"), v["spec"]["painting"], tl, run_dir, channels_root)
        owners.setdefault(json.dumps(v["spec"], sort_keys=True), []).append(sc.get("id"))
    return errs + [f"повтор кадра в сценах: {', '.join(map(str, ids))}" for ids in owners.values() if len(ids) > 1]


def _visuals(tl: dict, sources: str, cfg: dict, run_dir: Path | None = None,
             channels_root: Path = Path("channels")) -> list[str]:
    errs = _drawings(tl, cfg, run_dir, channels_root) if tl.get("format") else []
    for sc in iter_scenes(tl):
        sid = sc.get("id")
        v = sc.get("visual") or {}
        vtype = v.get("type")
        if vtype in FILE_TYPES:
            for f in ("path", "source", "url", "license", "width", "height"):
                if not str(v.get(f) or "").strip():
                    errs.append(f"scene {sid}: visual.{f} пустое")
            if v.get("width") and v.get("height") and v["width"] < v["height"]:
                errs.append(f"scene {sid}: нужен горизонтальный кадр, а не {v['width']}x{v['height']}")
        elif vtype in GENERATED_TYPES:
            if not v.get("spec"):
                errs.append(f"scene {sid}: нет visual.spec")
            source = str(v.get("data_source") or "").strip()
            if vtype in SOURCED_TYPES and (not source or source not in sources):
                errs.append(f"scene {sid}: visual.data_source должен быть ссылкой из sources.md")
        else:
            errs.append(f"scene {sid}: неизвестный visual.type {vtype!r}")
    return errs + _repeats(tl, "url") + _repeats(tl, "path")


def _tts(tl: dict, durations: dict, cfg: dict) -> list[str]:
    errs = []
    pause = cfg.get("pause_sec", 0.3)
    max_sec = float(cfg["max_scene_sec"])
    for sc in iter_scenes(tl):
        sid = sc.get("id")
        sec = (sc.get("audio") or {}).get("sec")
        if not isinstance(sec, (int, float)) or sec <= 0:
            errs.append(f"scene {sid}: audio.sec должен быть > 0")
            continue
        if sec > max_sec:
            errs.append(f"scene {sid}: реплика {sec:.1f} с длиннее {max_sec:.0f} с, разбейте на две сцены")
        path = (sc.get("visual") or {}).get("path")
        if path is None or path not in durations:
            continue
        need = sec + pause
        if durations[path] < need:
            errs.append(f"scene {sid}: клип {durations[path]:.1f} с короче нужных {need:.1f} с "
                        f"(audio {sec} + пауза {pause})")
    return errs


def _music(tl: dict, licenses: dict) -> list[str]:
    errs = check_music(tl, licenses)
    music = tl.get("music") or []
    ids = {ch.get("id") for ch in tl.get("chapters") or []}
    if music and min(m.get("from_chapter", 0) for m in music) != 1:
        errs.append("музыка: первый трек должен начинаться с главы 1")
    errs += [f"музыка: нет главы {m.get('from_chapter')}" for m in music if m.get("from_chapter") not in ids]
    return errs


def validate(tl: dict, stage: str, durations: dict[str, float] | None = None,
             licenses: dict | None = None, config: dict | None = None, sources: str = "",
             run_dir: Path | None = None, channels_root: Path = Path("channels")) -> list[str]:
    if stage not in STAGES:
        raise ValueError(f"unknown stage: {stage}")
    cfg = effective_config(config if config is not None else load_config(), tl)
    if stage == "script":
        return _script(tl, cfg)
    if stage == "visuals":
        return _visuals(tl, sources, cfg, run_dir, channels_root)
    if stage == "tts":
        return _tts(tl, durations or {}, cfg)
    return _music(tl, licenses or {})


def check_final(path: Path, config: dict, tl: dict | None = None) -> list[str]:
    r = config["render"]
    info = probe_video(Path(path))
    errs = []
    w, h = r["width"], r["height"]
    if (info["width"], info["height"]) != (w, h):
        errs.append(f"final: разрешение {info['width']}x{info['height']}, нужно {w}x{h}")
    fps = r["fps"]
    if abs(info["fps"] - fps) > 0.5:
        errs.append(f"final: fps {info['fps']:.2f}, нужно {fps}")
    if not info["has_audio"]:
        errs.append("final: нет audio дорожки")
    else:
        secs = stream_seconds(Path(path))
        if abs(secs["video"] - secs["audio"]) >= MAX_AV_DIFF_SEC:
            errs.append(f"final: звук и видео расходятся: {secs['audio']:.2f} и {secs['video']:.2f} с")
    lo, hi = duration_limits(tl or {}, config)
    if not lo <= info["duration"] <= hi:
        errs.append(f"final: длительность {info['duration']:.1f} с вне границ {lo:.0f}–{hi:.0f} с")
    return errs


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tools.validate")
    ap.add_argument("--run", required=True)
    ap.add_argument("--stage", required=True, choices=("topics",) + STAGES)
    ap.add_argument("--final", action="store_true")
    a = ap.parse_args(argv)
    run = Path(a.run)
    errs: list[str] = []
    if a.stage == "topics":
        errs = validate_topics(json.loads((run / "topics.json").read_text("utf-8")))
    else:
        cfg = load_config()
        tl = load_timeline(run)
        durations = None
        licenses = None
        if a.stage in ("visuals", "tts"):
            durations = {}
            for sc in iter_scenes(tl):
                v = sc.get("visual") or {}
                p = v.get("path")
                if p and v.get("type") == "stock":
                    fp = Path(p) if Path(p).is_absolute() else run / p
                    try:
                        durations[p] = clip_duration(fp)
                    except Exception as e:
                        errs.append(f"scene {sc.get('id')}: не удалось прочитать клип {p}: {e}")
        if a.stage == "render":
            lic = Path("assets/music/LICENSES.md")
            licenses = parse_licenses(lic) if lic.exists() else {}
        src = run / "sources.md"
        sources = src.read_text("utf-8") if src.exists() else ""
        try:
            errs += validate(tl, a.stage, durations=durations, licenses=licenses, config=cfg, sources=sources, run_dir=run)
        except ValueError as e:
            errs.append(str(e))
    if a.final:
        try:
            errs += check_final(run / "final.mp4", load_config(), load_timeline(run))
        except Exception as e:
            errs.append(f"final: {e}")
    if errs:
        print("\n".join(errs))
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
