"""Рисованные кадры: сцену рисует нейросеть, текст поверх кладёт tools.drawing."""
from __future__ import annotations

import datetime
import hashlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Callable

from tools.archive_search import load_refs
from tools.backgrounds import ClientError, QuotaError, cloudflare_image
from tools.cast import add_cast, cast_image, load_cast, mark_drawn, mark_pending
from tools.common import iter_scenes, load_config, load_timeline

STYLE = ("semi-realistic digital illustration, graphic novel style, soft shading, warm natural light, "
         "muted palette, detailed background, cinematic composition")
# проба 12.11: без этого лица выходят упрощёнными, с ним видны глаза, брови, губы
FACE = "detailed expressive faces, clearly drawn eyes with irises and highlights, defined eyebrows, nose and lips"
BAN = "no text, no letters, blank signs"
CAST_STYLE = "full body standing, single person, front view, plain light grey background"
JPEG_QUALITY = 92
# одна модель для обоих движков: смена фоновой модели не должна обесценивать нарисованные кадры
MODEL = "flux-2-klein-4b"

Engine = Callable[[str, "list[Path]", int, Path, dict], None]


def left_text(n: int) -> str:
    """«осталось 3 кадра», «осталось 5 кадров»."""
    word = "кадр" if n % 10 == 1 and n % 100 != 11 else "кадра" if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else "кадров"
    return f"осталось {n} {word}"


class QuotaLeft(RuntimeError):
    """Норма Cloudflare кончилась; `left` кадров осталось нарисовать."""

    def __init__(self, left: int):
        super().__init__(left_text(left))
        self.left = left


class PaintFailed(RuntimeError):
    """Один кадр не удался; остальные это не останавливает."""


def paint_path(run_dir: Path, scene_id: str) -> Path:
    """Где лежит нарисованная картинка сцены."""
    return Path(run_dir) / "assets" / "images" / "paint" / f"{scene_id}.jpg"


def build_prompt(painting: dict, cast: dict) -> tuple[str, list[str]]:
    """Полный запрос и ключи образцов (cast:<id>, ref:<name>) по порядку: герои, потом предметы."""
    keys = [f"cast:{c}" for c in painting.get("cast") or []] + [f"ref:{r}" for r in painting.get("refs") or []]
    lines = [f"image {i}: {cast[c]['description']}" for i, c in enumerate(painting.get("cast") or [], 1)]
    # без героев FACE не нужен: модель рисует лица на дверях, монетах и календарях (проба 19.11)
    parts = [STYLE] + ([FACE] if lines else []) + lines + [str(painting["prompt"]).strip(), BAN]
    return ". ".join(p.strip().rstrip(".") for p in parts) + ".", keys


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


def cast_size(paint_cfg: dict) -> tuple[int, int]:
    """Размер образца героя: кадр × cast_scale, кратно 16 (так требует модель).
    Крупнее кадра, чтобы лицо получило больше точек: проба 12.11, 1536×864 против 1024×576."""
    scale = float(paint_cfg.get("cast_scale", 1))
    return tuple(int(v * scale / 16 + 0.5) * 16 for v in (paint_cfg["width"], paint_cfg["height"]))


def _fit_frame(path: Path, paint_cfg: dict) -> None:
    """Образец героя в размер кадра: детали лица остаются, а кадр с 4 образцами не съедает всю память
    (проба 12.11: 4 образца 1536×864 — 8,6 ГБ и 15 минут на M1 8 ГБ)."""
    from PIL import Image

    size = (paint_cfg["width"], paint_cfg["height"])
    with Image.open(path) as image:
        if image.size == size:
            return
        small = image.convert("RGB").resize(size, Image.LANCZOS)
    part = path.with_name(path.stem + ".part.jpg")
    small.save(part, "JPEG", quality=JPEG_QUALITY)
    part.replace(path)


def cloudflare_engine(prompt: str, images: list[Path], seed: int, out: Path, config: dict) -> None:
    from PIL import Image

    w, h = config["paint"]["width"], config["paint"]["height"]
    try:
        raw = cloudflare_image(prompt, w, h, images)  # 3 попытки внутри, норма без повторов
    except ClientError as e:
        raise PaintFailed(str(e)) from e
    try:
        image = Image.open(io.BytesIO(raw)).convert("RGB")
    except OSError as e:
        raise PaintFailed(f"сервис вернул не картинку: {e}") from e
    image.resize((w, h), Image.LANCZOS).save(out, "JPEG", quality=JPEG_QUALITY)


ROOT = Path(__file__).resolve().parent.parent


def mflux_cmd(prompt: str, images: list[Path], seed: int, out: Path, config: dict) -> list[str]:
    """Команда mflux списком: пути с кириллицей и пробелами идут отдельными аргументами."""
    p = config["paint"]
    tool = "mflux-generate-flux2-edit" if images else "mflux-generate-flux2"
    cmd = [str(ROOT / p["mflux_bin"] / tool), "--model", str(p["local_model"]), "--base-model", "flux2-klein-4b",
           "--width", str(p["width"]), "--height", str(p["height"]), "--steps", str(p["steps"]),
           "--seed", str(seed), "--prompt", prompt, "--output", str(out)]
    if images:
        cmd += ["--image-paths"] + [str(i) for i in images]
    return cmd


def local_engine(prompt: str, images: list[Path], seed: int, out: Path, config: dict) -> None:
    """Рисует на Mac через mflux: он пишет PNG, мы кладём JPEG."""
    from PIL import Image

    w, h = config["paint"]["width"], config["paint"]["height"]
    png = Path(out).with_suffix(".png")
    try:
        try:
            subprocess.run(mflux_cmd(prompt, images, seed, png, config), check=True)
        except (subprocess.CalledProcessError, OSError) as e:
            raise PaintFailed(f"mflux не нарисовал кадр: {e}") from e
        if not png.exists():
            raise PaintFailed("mflux не оставил файл")
        try:
            image = Image.open(png).convert("RGB")
        except OSError as e:
            raise PaintFailed(f"mflux оставил не картинку: {e}") from e
        image.resize((w, h), Image.LANCZOS).save(out, "JPEG", quality=JPEG_QUALITY)
    finally:
        png.unlink(missing_ok=True)


ENGINES: dict[str, Engine] = {"cloudflare": cloudflare_engine, "local": local_engine}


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
    try:
        fn(prompt, images, seed, part, config)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    os.replace(part, target)


def _log(msg: str) -> None:
    print(msg, flush=True)


def paint_run(run_dir: Path, engine: str, config: dict, chapter: str | None = None,
              scenes: list[str] | None = None, engines: dict[str, Engine] = ENGINES,
              log=_log, channels_root: Path = Path("channels")) -> dict:
    run_dir = Path(run_dir)
    if engine not in engines:
        raise RuntimeError(f"неизвестный движок {engine} (есть: {', '.join(engines)})")
    fn = engines[engine]
    tl = load_timeline(run_dir)
    channel = tl["channel"]
    cast = load_cast(channel, channels_root)
    refs = load_refs(run_dir)
    model = MODEL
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
        except PaintFailed as e:
            done += 1
            log(f"{label}: не удалось: {e}")
            return False
        except RuntimeError as e:
            raise RuntimeError(f"{label}: {e}") from e
        done += 1
        log(f"кадр {done}/{total}, {label}, {round((datetime.datetime.now() - start).total_seconds())} с")
        return True

    broken: set = set()
    for cid in need_cast:
        def draw_cast(cid=cid):
            seed = int(hashlib.sha256(cid.encode()).hexdigest()[:8], 16) % 100000
            prompt = f"{STYLE}. {FACE}. {CAST_STYLE}. {str(cast[cid]['description']).strip().rstrip('.')}. {BAN}."
            target = cast_image(channel, cid, channels_root)
            target.parent.mkdir(parents=True, exist_ok=True)
            w, h = cast_size(config["paint"])
            _draw(fn, prompt, [], seed, target, {**config, "paint": {**config["paint"], "width": w, "height": h}})
            _fit_frame(target, config["paint"])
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


def _scene_list(text: str) -> list[str]:
    return [x.strip() for x in text.split(",") if x.strip()]


def main(argv: list[str] | None = None, config: dict | None = None,
         channels_root: Path = Path("channels")) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="Нарисовать кадры запуска и героев канала")
    ap.add_argument("--run", help="папка запуска")
    ap.add_argument("--engine", choices=sorted(ENGINES), help="cloudflare (норма в день) или local (mflux на Mac)")
    which = ap.add_mutually_exclusive_group()
    which.add_argument("--chapter", help="только эта глава")
    which.add_argument("--scenes", type=_scene_list, help="только эти сцены через запятую: 2-3,2-7")
    ap.add_argument("--channel", help="канал для --cast-new и --cast-redraw")
    ap.add_argument("--cast-new", metavar="ID", help="завести героя (нарисуется при первом запуске с ним)")
    ap.add_argument("--cast-redraw", metavar="ID", help="перерисовать героя и кадры этого запуска с ним")
    ap.add_argument("--name")
    ap.add_argument("--role", choices=["hero", "host"])
    ap.add_argument("--description")
    args = ap.parse_args(argv)

    def fail(msg: str, code: int) -> int:
        print(msg, file=sys.stderr)
        return code

    try:
        cfg = config if config is not None else load_config()
        if args.cast_new:
            if not (args.channel and args.name and args.role and args.description):
                return fail("для --cast-new нужны --channel, --name, --role и --description", 2)
            add_cast(args.channel, args.cast_new, args.name, args.role, args.description, channels_root)
            print(cast_image(args.channel, args.cast_new, channels_root))
            return 0
        if not (args.run and args.engine):
            return fail("нужны --run и --engine", 2)
        run_dir = Path(args.run)
        if args.engine == "cloudflare":
            from tools.backgrounds import _key
            _key("CLOUDFLARE_ACCOUNT_ID")
            _key("CLOUDFLARE_API_TOKEN")
        if args.cast_redraw:
            if not args.channel:
                return fail("для --cast-redraw нужен --channel", 2)
            run_channel = load_timeline(run_dir)["channel"]
            if args.channel != run_channel:
                return fail(f"--channel {args.channel} не совпадает с каналом запуска ({run_channel})", 2)
            mark_pending(args.channel, args.cast_redraw, channels_root)
            jsonl = paint_path(run_dir, "x").parent / "paint.json"
            records = _records(jsonl)
            kept = {k: v for k, v in records.items() if args.cast_redraw not in (v.get("cast") or [])}
            if kept != records:
                _write_records(jsonl, kept)
        report = paint_run(run_dir, args.engine, cfg, chapter=args.chapter, scenes=args.scenes,
                           channels_root=channels_root)
    except QuotaLeft as e:
        return fail(left_text(e.left), 3)
    except (RuntimeError, ValueError, OSError) as e:
        return fail(str(e), 2)
    if report["failed"]:
        return fail("не удались сцены: " + ", ".join(report["failed"]), 4)
    return 0


if __name__ == "__main__":
    sys.exit(main())
