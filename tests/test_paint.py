"""Тесты дорисовки запуска: герои, кадры, продолжение, норма."""
import json

import pytest
import yaml
from PIL import Image

from tools import paint
from tools.backgrounds import QuotaError
from tools.paint import PaintFailed, QuotaLeft

CFG = {"background_model": "m1", "paint": {"width": 64, "height": 36, "mflux_bin": ".venv-mflux/bin",
                                       "local_model": "m", "steps": 4}}


class Fake:
    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail or {}

    def __call__(self, prompt, images, seed, out, config):
        self.calls.append({"prompt": prompt, "images": list(images), "seed": seed,
                           "size": (config["paint"]["width"], config["paint"]["height"])})
        n = len(self.calls)
        if n in self.fail:
            raise self.fail[n]
        Image.new("RGB", (8, 8), (n, 0, 0)).save(out, "JPEG")


def make(tmp_path, scene_ids=("1-1", "1-2"), cast_ids=("zhenya",), pending=False, extra=None):
    run = tmp_path / "run"
    root = tmp_path / "channels"
    (run / "assets" / "refs").mkdir(parents=True)
    Image.new("RGB", (8, 8), (9, 9, 9)).save(run / "assets" / "refs" / "car.jpg")
    (run / "assets" / "refs" / "refs.json").write_text(
        json.dumps({"car": {"path": "assets/refs/car.jpg", "license": "CC0"}}), "utf-8")
    cdir = root / "history" / "cast"
    cdir.mkdir(parents=True)
    cast = {"zhenya": {"name": "Женя", "role": "hero", "description": "рыжий"},
            "boss": {"name": "Босс", "role": "host", "description": "седой"}}
    for cid, rec in cast.items():
        if pending:
            rec["pending"] = True
        else:
            Image.new("RGB", (8, 8), (1, 1, 1)).save(cdir / f"{cid}.jpg")
    (cdir / "cast.yaml").write_text(yaml.safe_dump(cast, allow_unicode=True), "utf-8")
    scs = []
    for sid in scene_ids:
        painting = {"prompt": f"scene {sid}", "cast": list(cast_ids), "refs": ["car"]}
        painting.update((extra or {}).get(sid, {}))
        scs.append({"id": sid, "visual": {"type": "drawing", "spec": {"painting": painting, "items": []}}})
    chapters = {}
    for sc in scs:
        chapters.setdefault(sc["id"].split("-")[0], []).append(sc)
    tl = {"channel": "history", "chapters": [{"id": k, "scenes": v} for k, v in chapters.items()]}
    (run / "timeline.json").write_text(json.dumps(tl), "utf-8")
    return run, root


def go(run, root, fake, **kw):
    return paint.paint_run(run, "fake", CFG, engines={"fake": fake}, log=lambda s: None,
                           channels_root=root, **kw)


def test_second_run_draws_nothing(tmp_path):
    run, root = make(tmp_path)
    fake = Fake()
    assert go(run, root, fake)["drawn"] == ["1-1", "1-2"]
    rep = go(run, root, fake)
    assert rep["drawn"] == [] and rep["skipped"] == ["1-1", "1-2"] and len(fake.calls) == 2
    assert paint.paint_path(run, "1-1").exists()


def test_changed_prompt_redraws_only_that_scene(tmp_path):
    run, root = make(tmp_path)
    fake = Fake()
    go(run, root, fake)
    tl = json.loads((run / "timeline.json").read_text("utf-8"))
    tl["chapters"][0]["scenes"][1]["visual"]["spec"]["painting"]["prompt"] = "other"
    (run / "timeline.json").write_text(json.dumps(tl), "utf-8")
    assert go(run, root, fake)["drawn"] == ["1-2"]


def test_switching_engine_does_not_redraw(tmp_path):
    run, root = make(tmp_path)
    fake = Fake()
    go(run, root, fake)
    rep = paint.paint_run(run, "other", CFG, engines={"other": fake}, log=lambda s: None, channels_root=root)
    assert rep["drawn"] == [] and len(fake.calls) == 2


def test_images_go_cast_then_refs(tmp_path):
    run, root = make(tmp_path, scene_ids=("1-1",), cast_ids=("zhenya", "boss"))
    fake = Fake()
    go(run, root, fake)
    names = [p.name for p in fake.calls[0]["images"]]
    assert names == ["zhenya.jpg", "boss.jpg", "car.jpg"]
    assert "image 1: рыжий" in fake.calls[0]["prompt"]
    assert "image 2: седой" in fake.calls[0]["prompt"]
    assert "Женя" not in fake.calls[0]["prompt"]


def test_pending_cast_drawn_before_its_scenes_and_marked(tmp_path):
    run, root = make(tmp_path, cast_ids=("zhenya",), pending=True)
    fake = Fake()
    go(run, root, fake)
    assert len(fake.calls) == 3 and fake.calls[0]["images"] == []
    assert "full body standing" in fake.calls[0]["prompt"]
    assert fake.calls[1]["images"][0].name == "zhenya.jpg"
    rec = yaml.safe_load((root / "history" / "cast" / "cast.yaml").read_text("utf-8"))
    assert "pending" not in rec["zhenya"] and rec["zhenya"]["engine"] == "fake"
    assert rec["boss"]["pending"] is True


def test_cast_drawn_larger_with_face_detail_scenes_at_frame_size(tmp_path, monkeypatch):
    """Образец героя рисуется в cast_scale раз крупнее, кадры — в обычном размере."""
    monkeypatch.setitem(CFG["paint"], "cast_scale", 1.5)
    run, root = make(tmp_path, cast_ids=("zhenya",), pending=True)
    fake = Fake()
    go(run, root, fake)
    assert fake.calls[0]["size"] == paint.cast_size(CFG["paint"]) == (96, 48)
    assert fake.calls[1]["size"] == (64, 36)
    assert Image.open(root / "history" / "cast" / "zhenya.jpg").size == (64, 36)
    assert all("detailed expressive face" in c["prompt"] for c in fake.calls)


def test_cast_scale_rounds_to_multiple_of_16():
    assert paint.cast_size({"width": 1024, "height": 576, "cast_scale": 1.5}) == (1536, 864)
    assert paint.cast_size({"width": 1000, "height": 570}) == (1008, 576)


def test_pending_cast_of_unselected_scene_is_not_drawn(tmp_path):
    run, root = make(tmp_path, scene_ids=("1-1", "2-1"), pending=True,
                     extra={"1-1": {"cast": []}, "2-1": {"cast": ["boss"]}})
    fake = Fake()
    go(run, root, fake, scenes=["1-1"])
    assert len(fake.calls) == 1
    rec = yaml.safe_load((root / "history" / "cast" / "cast.yaml").read_text("utf-8"))
    assert rec["boss"]["pending"] is True and rec["zhenya"]["pending"] is True


def test_quota_reports_left_and_keeps_done(tmp_path):
    ids = ("1-1", "1-2", "1-3", "1-4", "1-5")
    run, root = make(tmp_path, scene_ids=ids)
    with pytest.raises(QuotaLeft) as e:
        go(run, root, Fake(fail={3: QuotaError("норма")}))
    assert e.value.left == 3
    recs = json.loads((paint.paint_path(run, "x").parent / "paint.json").read_text("utf-8"))
    assert sorted(recs) == ["1-1", "1-2"]


def test_interrupted_frame_leaves_no_file_and_no_record(tmp_path):
    run, root = make(tmp_path, scene_ids=("1-1",))

    def boom(prompt, images, seed, out, config):
        out.write_bytes(b"half")
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        go(run, root, boom)
    assert not paint.paint_path(run, "1-1").exists()
    assert not (paint.paint_path(run, "x").parent / "paint.json").exists()
    assert not list(paint.paint_path(run, "x").parent.glob("*.part*"))
    fake = Fake()
    assert go(run, root, fake)["drawn"] == ["1-1"]
    assert not list(paint.paint_path(run, "x").parent.glob("*.part*"))


def test_failed_local_frame_does_not_stop_others(tmp_path):
    run, root = make(tmp_path, scene_ids=("1-1", "1-2", "1-3"))
    rep = go(run, root, Fake(fail={2: PaintFailed("память")}))
    assert rep["failed"] == ["1-2"] and rep["drawn"] == ["1-1", "1-3"]


def test_mflux_cmd_with_refs_uses_edit_and_keeps_cyrillic_paths(tmp_path):
    cfg = {"paint": {"width": 1024, "height": 576, "mflux_bin": ".venv-mflux/bin",
                     "local_model": "Runpod/FLUX.2-klein-4B-mflux-4bit", "steps": 4}}
    a = tmp_path / "Клод Код" / "a.jpg"
    b = tmp_path / "b.jpg"
    cmd = paint.mflux_cmd("a prompt", [a, b], 7, tmp_path / "o.png", cfg)
    assert cmd[0].endswith("mflux-generate-flux2-edit")
    i = cmd.index("--image-paths")
    assert cmd[i + 1:i + 3] == [str(a), str(b)]
    assert cmd[cmd.index("--model") + 1] == "Runpod/FLUX.2-klein-4B-mflux-4bit"
    assert cmd[cmd.index("--base-model") + 1] == "flux2-klein-4b"
    assert cmd[cmd.index("--seed") + 1] == "7" and cmd[cmd.index("--steps") + 1] == "4"
    assert cmd[cmd.index("--prompt") + 1] == "a prompt"
    assert cmd[cmd.index("--output") + 1] == str(tmp_path / "o.png")


def test_mflux_cmd_without_refs_uses_generate(tmp_path):
    cfg = {"paint": {"width": 1024, "height": 576, "mflux_bin": ".venv-mflux/bin",
                     "local_model": "m", "steps": 4}}
    cmd = paint.mflux_cmd("p", [], 1, tmp_path / "o.png", cfg)
    assert cmd[0].endswith("mflux-generate-flux2") and "--image-paths" not in cmd
    assert cmd[cmd.index("--width") + 1] == "1024" and cmd[cmd.index("--height") + 1] == "576"


def test_local_engine_nonzero_exit_is_paint_failed(tmp_path, monkeypatch):
    import subprocess

    def boom(cmd, check):
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(paint.subprocess, "run", boom)
    with pytest.raises(PaintFailed):
        paint.local_engine("p", [], 1, tmp_path / "o.part.jpg", CFG)


def test_local_engine_converts_png_to_jpg(tmp_path, monkeypatch):
    def ok(cmd, check):
        Image.new("RGB", (10, 10), (5, 5, 5)).save(cmd[cmd.index("--output") + 1], "PNG")

    monkeypatch.setattr(paint.subprocess, "run", ok)
    out = tmp_path / "o.part.jpg"
    paint.local_engine("p", [], 1, out, CFG)
    assert Image.open(out).size == (64, 36) and not list(tmp_path.glob("*.png"))


def test_main_exit_codes(monkeypatch, capsys, tmp_path):
    rep = {"drawn": ["1-1"], "skipped": [], "failed": [], "left": 0}
    monkeypatch.setattr(paint, "paint_run", lambda *a, **k: rep)
    base = ["--run", str(tmp_path), "--engine", "local"]
    assert paint.main(base, config=CFG) == 0
    rep = {"drawn": [], "skipped": [], "failed": ["2-3", "2-4"], "left": 0}
    assert paint.main(base, config=CFG) == 4
    assert "2-3" in capsys.readouterr().err
    def quota(*a, **k):
        raise QuotaLeft(3)
    monkeypatch.setattr(paint, "paint_run", quota)
    assert paint.main(base, config=CFG) == 3
    assert "осталось 3 кадра" in capsys.readouterr().err
    monkeypatch.undo()
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    monkeypatch.setattr("tools.backgrounds.read_dotenv_key", lambda name: "")
    assert paint.main(["--run", str(tmp_path), "--engine", "cloudflare"], config=CFG) == 2
    assert "CLOUDFLARE" in capsys.readouterr().err


def test_cast_new_cli_adds_pending(tmp_path, capsys):
    root = tmp_path / "channels"
    code = paint.main(["--channel", "history", "--cast-new", "zhenya", "--name", "Женя",
                       "--role", "hero", "--description", "рыжий"], config=CFG, channels_root=root)
    assert code == 0
    data = yaml.safe_load((root / "history" / "cast" / "cast.yaml").read_text("utf-8"))
    assert data["zhenya"]["pending"] is True
    assert str(root / "history" / "cast" / "zhenya.jpg") in capsys.readouterr().out


def test_cast_redraw_marks_scenes_for_repaint(tmp_path, monkeypatch):
    run, root = make(tmp_path, scene_ids=("1-1", "1-2"), extra={"1-2": {"cast": ["boss"]}})
    fake = Fake()
    go(run, root, fake)
    n = len(fake.calls)
    monkeypatch.setitem(paint.ENGINES, "fake", fake)
    code = paint.main(["--channel", "history", "--cast-redraw", "zhenya", "--run", str(run),
                       "--engine", "fake"], config=CFG, channels_root=root)
    assert code == 0
    # герой + сцена 1-1; сцена 1-2 без него остаётся
    assert len(fake.calls) == n + 2
    assert "pending" not in yaml.safe_load((root / "history" / "cast" / "cast.yaml").read_text("utf-8"))["zhenya"]


def test_left_text_plural():
    from tools.paint import left_text
    assert [left_text(n) for n in (1, 3, 5, 11, 22)] == [
        "осталось 1 кадр", "осталось 3 кадра", "осталось 5 кадров", "осталось 11 кадров", "осталось 22 кадра"]


def test_prompt_parts_are_separate_sentences():
    prompt, _ = paint.build_prompt({"prompt": "a car.", "cast": ["zhenya"]},
                                   {"zhenya": {"name": "Женя", "description": "red hair."}})
    assert ". image 1: red hair. a car. " in prompt and ".." not in prompt and prompt.endswith("blank signs.")


def test_face_hint_only_with_cast():
    with_cast, _ = paint.build_prompt({"prompt": "a man.", "cast": ["zhenya"]},
                                      {"zhenya": {"name": "Женя", "description": "red hair."}})
    without, _ = paint.build_prompt({"prompt": "two doors."}, {})
    assert paint.FACE in with_cast and paint.FACE not in without


def test_model_independent_of_background_model(tmp_path):
    run, root = make(tmp_path, scene_ids=("1-1",))
    fake = Fake()
    go(run, root, fake)
    rec = json.loads((run / "assets" / "images" / "paint" / "paint.json").read_text("utf-8"))["1-1"]
    assert rec["model"] == paint.MODEL
    cfg2 = dict(CFG, background_model="other")
    rep = paint.paint_run(run, "fake", cfg2, engines={"fake": fake}, log=lambda s: None, channels_root=root)
    assert rep["drawn"] == []


def test_cloudflare_client_error_is_paint_failed_for_that_scene(tmp_path, monkeypatch):
    from tools.backgrounds import ClientError

    def boom(prompt, w, h, images):
        raise ClientError("Cloudflare ответил 400: фильтр")

    monkeypatch.setattr(paint, "cloudflare_image", boom)
    with pytest.raises(PaintFailed):
        paint.cloudflare_engine("p", [], 1, tmp_path / "o.jpg", CFG)
    run, root = make(tmp_path, scene_ids=("1-1",))
    rep = paint.paint_run(run, "cf", CFG, engines={"cf": paint.cloudflare_engine}, log=lambda s: None,
                          channels_root=root)
    assert rep["failed"] == ["1-1"]


def test_runtime_error_names_the_scene(tmp_path):
    run, root = make(tmp_path, scene_ids=("1-1",))
    with pytest.raises(RuntimeError, match="1-1"):
        go(run, root, Fake(fail={1: RuntimeError("сеть")}))


def test_default_log_flushes(capsys, monkeypatch):
    seen = {}
    monkeypatch.setattr("builtins.print", lambda *a, **k: seen.update(k))
    paint._log("x")
    assert seen.get("flush") is True


def test_cast_redraw_wrong_channel_is_error(tmp_path, monkeypatch, capsys):
    run, root = make(tmp_path)
    monkeypatch.setitem(paint.ENGINES, "fake", Fake())
    code = paint.main(["--channel", "science", "--cast-redraw", "zhenya", "--run", str(run),
                       "--engine", "fake"], config=CFG, channels_root=root)
    assert code == 2 and "history" in capsys.readouterr().err
