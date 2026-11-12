"""Тесты дорисовки запуска: герои, кадры, продолжение, норма."""
import json

import pytest
import yaml
from PIL import Image

from tools import paint
from tools.backgrounds import QuotaError
from tools.paint import PaintFailed, QuotaLeft

CFG = {"background_model": "m1", "paint": {"width": 64, "height": 36}}


class Fake:
    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail or {}

    def __call__(self, prompt, images, seed, out, config):
        self.calls.append({"prompt": prompt, "images": list(images), "seed": seed})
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
    assert "image 1 (Женя): рыжий" in fake.calls[0]["prompt"]
    assert "image 2 (Босс): седой" in fake.calls[0]["prompt"]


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
    fake = Fake()
    assert go(run, root, fake)["drawn"] == ["1-1"]
    assert not list(paint.paint_path(run, "x").parent.glob("*.part*"))


def test_failed_local_frame_does_not_stop_others(tmp_path):
    run, root = make(tmp_path, scene_ids=("1-1", "1-2", "1-3"))
    rep = go(run, root, Fake(fail={2: PaintFailed("память")}))
    assert rep["failed"] == ["1-2"] and rep["drawn"] == ["1-1", "1-3"]
