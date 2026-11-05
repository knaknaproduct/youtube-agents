"""Stage validation for timeline.json / topics.json."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from tools.common import load_config, load_timeline
from tools.licenses import check_music, parse_licenses
from tools.probe import clip_duration, probe_video
from tools.timing import estimate_sec

STAGES = ("script", "visuals", "tts", "render")


def validate_topics(data: dict) -> list[str]:
    topics = data.get("topics") or []
    errs = []
    if len(topics) != 5:
        errs.append(f"topics: нужно ровно 5 тем, найдено {len(topics)}")
    for i, t in enumerate(topics):
        tid = t.get("id", i)
        for f in ("title", "why", "risks"):
            if not str(t.get(f) or "").strip():
                errs.append(f"topic {tid}: пустое поле '{f}'")
        if len([s for s in (t.get("sources") or []) if str(s).strip()]) < 2:
            errs.append(f"topic {tid}: нужно минимум 2 источника")
    return errs


def _script(tl: dict, cfg: dict) -> list[str]:
    errs = []
    if tl.get("lang") not in ("ru", "en"):
        errs.append(f"lang: должен быть 'ru' или 'en', найдено {tl.get('lang')!r}")
    seen = set()
    total = 0.0
    for n, sc in enumerate(tl.get("scenes") or [], 1):
        sid = sc.get("id")
        if not isinstance(sid, int) or isinstance(sid, bool):
            errs.append(f"scene {n}: id должен быть целым числом")
        elif sid in seen:
            errs.append(f"scene {sid}: повторяющийся id")
        else:
            seen.add(sid)
        label = sid if isinstance(sid, int) else n
        vo = (sc.get("voiceover") or "").strip()
        if not vo:
            errs.append(f"scene {label}: пустой voiceover")
        else:
            total += estimate_sec(vo)
        if not (sc.get("stock_query") or "").strip():
            errs.append(f"scene {label}: пустой stock_query")
    mx = cfg.get("max_duration_sec", 60)
    if total > mx:
        errs.append(f"script: оценка {total:.1f} с превышает max_duration_sec={mx}")
    return errs


def _visuals(tl: dict) -> list[str]:
    errs = []
    for n, sc in enumerate(tl.get("scenes") or [], 1):
        label = sc.get("id", n)
        clip = sc.get("clip")
        if not clip:
            errs.append(f"scene {label}: нет clip")
            continue
        for f in ("path", "source", "url", "license"):
            if not str(clip.get(f) or "").strip():
                errs.append(f"scene {label}: clip.{f} пустое")
    return errs


def _tts(tl: dict, durations: dict, cfg: dict) -> list[str]:
    errs = []
    pause = cfg.get("pause_sec", 0.3)
    for n, sc in enumerate(tl.get("scenes") or [], 1):
        label = sc.get("id", n)
        sec = (sc.get("audio") or {}).get("sec")
        if not isinstance(sec, (int, float)) or sec <= 0:
            errs.append(f"scene {label}: audio.sec должен быть > 0")
            continue
        path = (sc.get("clip") or {}).get("path")
        if path is None or path not in durations:
            continue
        need = sec + pause
        if durations[path] < need:
            errs.append(f"scene {label}: клип {durations[path]:.1f} с короче нужных {need:.1f} с "
                        f"(audio {sec} + пауза {pause})")
    return errs


def validate(tl: dict, stage: str, durations: dict[str, float] | None = None,
             licenses: dict | None = None, config: dict | None = None) -> list[str]:
    if stage not in STAGES:
        raise ValueError(f"unknown stage: {stage}")
    cfg = config if config is not None else load_config()
    if stage == "script":
        return _script(tl, cfg)
    if stage == "visuals":
        return _visuals(tl)
    if stage == "tts":
        return _tts(tl, durations or {}, cfg)
    return check_music(tl, licenses or {})


def check_final(path: Path, config: dict) -> list[str]:
    r = config.get("render", {})
    info = probe_video(Path(path))
    errs = []
    w, h = r.get("width", 1080), r.get("height", 1920)
    if (info["width"], info["height"]) != (w, h):
        errs.append(f"final: разрешение {info['width']}x{info['height']}, нужно {w}x{h}")
    fps = r.get("fps", 30)
    if abs(info["fps"] - fps) > 0.5:
        errs.append(f"final: fps {info['fps']:.2f}, нужно {fps}")
    if not info["has_audio"]:
        errs.append("final: нет audio дорожки")
    mx = config.get("max_duration_sec", 60)
    if info["duration"] > mx:
        errs.append(f"final: длительность {info['duration']:.1f} с превышает max_duration_sec={mx}")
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
            for sc in tl.get("scenes") or []:
                p = (sc.get("clip") or {}).get("path")
                if p:
                    fp = Path(p) if Path(p).is_absolute() else run / p
                    try:
                        durations[p] = clip_duration(fp)
                    except Exception as e:
                        errs.append(f"scene {sc.get('id')}: не удалось прочитать клип {p}: {e}")
        if a.stage == "render":
            lic = Path("assets/music/LICENSES.md")
            licenses = parse_licenses(lic) if lic.exists() else {}
        errs += validate(tl, a.stage, durations=durations, licenses=licenses, config=cfg)
    if a.final:
        try:
            errs += check_final(run / "final.mp4", load_config())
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
