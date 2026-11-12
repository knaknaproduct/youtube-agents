"""Рисованные кадры: сцену рисует нейросеть, текст поверх кладёт tools.drawing."""
from __future__ import annotations

import datetime
import hashlib
import io
import json
import os
from pathlib import Path
from typing import Callable

from tools.archive_search import load_refs
from tools.backgrounds import QuotaError, cloudflare_image
from tools.cast import cast_image, load_cast, mark_drawn
from tools.common import iter_scenes, load_timeline

STYLE = ("semi-realistic digital illustration, graphic novel style, soft shading, warm natural light, "
         "muted palette, detailed background, cinematic composition")
BAN = "no text, no letters, blank signs"
CAST_STYLE = "full body standing, single person, front view, plain light grey background"
JPEG_QUALITY = 92

Engine = Callable[[str, "list[Path]", int, Path, dict], None]


class QuotaLeft(RuntimeError):
    """Норма Cloudflare кончилась; `left` кадров осталось нарисовать."""

    def __init__(self, left: int):
        super().__init__(f"осталось {left} кадров")
        self.left = left


class PaintFailed(RuntimeError):
    """Один кадр не удался; остальные это не останавливает."""


def paint_path(run_dir: Path, scene_id: str) -> Path:
    """Где лежит нарисованная картинка сцены."""
    return Path(run_dir) / "assets" / "images" / "paint" / f"{scene_id}.jpg"


def build_prompt(painting: dict, cast: dict) -> tuple[str, list[str]]:
    """Полный запрос и ключи образцов (cast:<id>, ref:<name>) по порядку: герои, потом предметы."""
    keys = [f"cast:{c}" for c in painting.get("cast") or []] + [f"ref:{r}" for r in painting.get("refs") or []]
    lines = [f"image {i} ({cast[c]['name']}): {cast[c]['description']}."
             for i, c in enumerate(painting.get("cast") or [], 1)]
    parts = [STYLE] + lines + [str(painting["prompt"]).strip(), BAN]
    return " ".join(parts), keys


def scene_seed(scene_id: str) -> int:
    """\"2-7\" -> 2007: перерисовка даёт тот же кадр."""
    a, _, b = scene_id.partition("-")
    return int(a) * 1000 + int(b)


def paint_digest(prompt: str, image_paths: list[Path], seed: int, model: str) -> str:
    h = hashlib.sha256()
    for part in (prompt, str(seed), model):
        h.update(part.encode("utf-8") + b"\0")
    for p in image_paths:
        h.update(hashlib.sha256(Path(p).read_bytes()).digest())
    return h.hexdigest()


def cloudflare_engine(prompt: str, images: list[Path], seed: int, out: Path, config: dict) -> None:
    from PIL import Image

    w, h = config["paint"]["width"], config["paint"]["height"]
    raw = cloudflare_image(prompt, w, h, images)  # 3 попытки внутри, норма без повторов
    try:
        image = Image.open(io.BytesIO(raw)).convert("RGB")
    except OSError as e:
        raise PaintFailed(f"сервис вернул не картинку: {e}") from e
    image.resize((w, h), Image.LANCZOS).save(out, "JPEG", quality=JPEG_QUALITY)


ENGINES: dict[str, Engine] = {"cloudflare": cloudflare_engine}


def _records(path: Path) -> dict:
    return json.loads(path.read_text("utf-8")) if path.exists() else {}


def _write_records(path: Path, data: dict) -> None:
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    os.replace(part, path)


def _draw(fn: Engine, prompt: str, images: list[Path], seed: int, target: Path, config: dict) -> None:
    """Движок пишет в .part.jpg, на место файл встаёт только целым."""
    part = target.with_name(target.stem + ".part.jpg")
    part.unlink(missing_ok=True)
    fn(prompt, images, seed, part, config)
    os.replace(part, target)


def paint_run(run_dir: Path, engine: str, config: dict, chapter: str | None = None,
              scenes: list[str] | None = None, engines: dict[str, Engine] = ENGINES,
              log=print, channels_root: Path = Path("channels")) -> dict:
    run_dir = Path(run_dir)
    if engine not in engines:
        raise RuntimeError(f"неизвестный движок {engine} (есть: {', '.join(engines)})")
    fn = engines[engine]
    tl = load_timeline(run_dir)
    channel = tl["channel"]
    cast = load_cast(channel, channels_root)
    refs = load_refs(run_dir)
    model = config["background_model"]
    chosen = []
    for ch in tl.get("chapters") or []:
        if chapter is not None and str(ch.get("id")) != str(chapter):
            continue
        for sc in ch.get("scenes") or []:
            vis = sc.get("visual") or {}
            painting = (vis.get("spec") or {}).get("painting")
            if vis.get("type") == "drawing" and painting and (scenes is None or sc["id"] in scenes):
                chosen.append((sc["id"], painting))
    need_cast: list[str] = []
    for sid, painting in chosen:
        for cid in painting.get("cast") or []:
            if cid not in cast:
                raise RuntimeError(f"сцена {sid}: героя {cid} нет в канале {channel}")
            if cast[cid].get("pending"):
                if cid not in need_cast:
                    need_cast.append(cid)
            elif not cast_image(channel, cid, channels_root).exists():
                raise RuntimeError(f"сцена {sid}: у героя {cid} нет картинки, нарисуй его (--cast-new)")
        for name in painting.get("refs") or []:
            if name not in refs:
                raise RuntimeError(f"сцена {sid}: образца {name} нет в refs.json")
            if not (run_dir / refs[name]["path"]).exists():
                raise RuntimeError(f"сцена {sid}: файл образца {name} не найден")
    jsonl = paint_path(run_dir, "x").parent / "paint.json"
    jsonl.parent.mkdir(parents=True, exist_ok=True)
    records = _records(jsonl)

    def plan(sid: str, painting: dict):
        prompt, keys = build_prompt(painting, cast)
        paths = [cast_image(channel, k[5:], channels_root) if k.startswith("cast:") else run_dir / refs[k[4:]]["path"]
                 for k in keys]
        return prompt, keys, paths, painting.get("seed", scene_seed(sid))

    def current(sid: str, painting: dict) -> bool:
        """Кадр уже нарисован: запись совпала и файл на месте."""
        if any(c in need_cast for c in painting.get("cast") or []):
            return False
        prompt, _, paths, seed = plan(sid, painting)
        rec = records.get(sid)
        return bool(rec) and paint_path(run_dir, sid).exists() and rec["digest"] == paint_digest(prompt, paths, seed, model)

    todo = [(sid, p) for sid, p in chosen if not current(sid, p)]
    report = {"drawn": [], "skipped": [sid for sid, p in chosen if (sid, p) not in todo], "failed": [], "left": 0}
    total = len(need_cast) + len(todo)
    done = 0
    t0 = datetime.datetime.now()

    def run_one(label: str, action) -> bool:
        nonlocal done
        start = datetime.datetime.now()
        try:
            action()
        except QuotaError as e:
            raise QuotaLeft(total - done) from e
        except PaintFailed:
            done += 1
            return False
        done += 1
        log(f"кадр {done}/{total}, {label}, {round((datetime.datetime.now() - start).total_seconds())} с")
        return True

    broken: set = set()
    for cid in need_cast:
        def draw_cast(cid=cid):
            seed = int(hashlib.sha256(cid.encode()).hexdigest()[:8], 16) % 100000
            prompt = f"{STYLE} {CAST_STYLE} {cast[cid]['description']}. {BAN}"
            target = cast_image(channel, cid, channels_root)
            target.parent.mkdir(parents=True, exist_ok=True)
            _draw(fn, prompt, [], seed, target, config)
            mark_drawn(channel, cid, engine, seed, channels_root)
        if not run_one(cid, draw_cast):
            broken.add(cid)
    for sid, painting in todo:
        if broken & set(painting.get("cast") or []):
            report["failed"].append(sid)
            done += 1
            continue

        def draw_scene(sid=sid, painting=painting):
            prompt, keys, paths, seed = plan(sid, painting)
            target = paint_path(run_dir, sid)
            _draw(fn, prompt, paths, seed, target, config)
            records[sid] = {"prompt": prompt, "cast": list(painting.get("cast") or []),
                            "refs": list(painting.get("refs") or []), "seed": seed, "model": model,
                            "engine": engine, "digest": paint_digest(prompt, paths, seed, model),
                            "date": datetime.date.today().isoformat()}
            _write_records(jsonl, records)
        (report["drawn"] if run_one(sid, draw_scene) else report["failed"]).append(sid)
    return report
