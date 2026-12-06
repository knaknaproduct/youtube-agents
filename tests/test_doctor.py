from __future__ import annotations

import pytest

import tools.doctor as d
from tools.channels import CHANNELS

from collections import namedtuple

Usage = namedtuple("Usage", "free")

SECRET = "pixabay-secret-value"


@pytest.fixture
def all_ok(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.yaml").write_text("pause_sec: 0.3\nrender: {width: 1080}\n", "utf-8")
    monkeypatch.setattr(d, "PY_VERSION", (3, 9, 6))
    monkeypatch.setattr(d, "_importable", lambda name: True)
    monkeypatch.setattr(d.shutil, "which", lambda name: f"/opt/homebrew/bin/{name}")
    monkeypatch.setattr(d, "ffmpeg_has_subtitles", lambda: True)
    monkeypatch.setattr(d, "browser_path", lambda: tmp_path / "chrome")
    monkeypatch.setenv("PIXABAY_API_KEY", SECRET)
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", SECRET)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", SECRET)
    monkeypatch.setattr(d, "FONT_DIR", tmp_path / "fonts")
    (tmp_path / "fonts").mkdir()
    for channel in CHANNELS:
        folder = tmp_path / "channels" / channel
        folder.mkdir(parents=True)
        (folder / "brand.md").write_text("бренд", "utf-8")
        (folder / "style.yaml").write_text(f"font_file: {channel}.ttf\n", "utf-8")
        (tmp_path / "fonts" / f"{channel}.ttf").write_bytes(b"f")
    (tmp_path / "assets" / "geo").mkdir(parents=True)
    (tmp_path / "assets" / "geo" / "ne_50m_admin_0_countries.geojson").write_text("{}", "utf-8")
    monkeypatch.setattr(d.shutil, "disk_usage", lambda p: Usage(50 * 10**9))
    return tmp_path


def test_all_ok_exit_0_and_key_value_never_printed(all_ok, capsys):
    assert d.main() == 0
    out = capsys.readouterr().out
    assert "❌" not in out and out.count("✅") == 13
    assert "найден" in out and SECRET not in out


def test_key_from_dotenv(all_ok, monkeypatch, capsys):
    monkeypatch.delenv("PIXABAY_API_KEY")
    (all_ok / ".env").write_text(f"PIXABAY_API_KEY={SECRET}\n", "utf-8")
    assert d.main() == 0
    out = capsys.readouterr().out
    assert SECRET not in out


def test_missing_key(all_ok, monkeypatch, capsys):
    monkeypatch.delenv("PIXABAY_API_KEY")
    assert d.main() == 1
    out = capsys.readouterr().out
    assert "❌ PIXABAY_API_KEY: не найден" in out and ".env" in out


def test_pixabay_key_found(all_ok, monkeypatch, capsys):
    monkeypatch.delenv("PIXABAY_API_KEY")
    (all_ok / ".env").write_text(f"PIXABAY_API_KEY={SECRET}\n", "utf-8")
    assert d.main() == 0
    out = capsys.readouterr().out
    assert "✅ PIXABAY_API_KEY: найден" in out and SECRET not in out


def test_old_python(all_ok, monkeypatch, capsys):
    monkeypatch.setattr(d, "PY_VERSION", (3, 8, 10))
    assert d.main() == 1
    assert "brew install python" in capsys.readouterr().out


def test_missing_packages_hint_venv(all_ok, monkeypatch, capsys):
    monkeypatch.setattr(d, "_importable", lambda name: name != "edge_tts")
    assert d.main() == 1
    out = capsys.readouterr().out
    assert "❌ edge-tts" in out and "source .venv/bin/activate" in out


def test_no_ffmpeg(all_ok, monkeypatch, capsys):
    monkeypatch.setattr(d.shutil, "which", lambda name: None)

    def boom():
        raise FileNotFoundError("ffmpeg")

    monkeypatch.setattr(d, "ffmpeg_has_subtitles", boom)
    assert d.main() == 1
    out = capsys.readouterr().out
    assert "❌ ffmpeg" in out and "❌ ffprobe" in out and "ffmpeg-full" in out


def test_ffmpeg_without_libass(all_ok, monkeypatch, capsys):
    monkeypatch.setattr(d, "ffmpeg_has_subtitles", lambda: False)
    assert d.main() == 1
    out = capsys.readouterr().out
    assert "❌" in out and "subtitles" in out and "brew install ffmpeg-full" in out


@pytest.mark.parametrize("content", [None, ": : not yaml [", "- just a list\n"])
def test_bad_config(all_ok, capsys, content):
    cfg = all_ok / "config.yaml"
    if content is None:
        cfg.unlink()
    else:
        cfg.write_text(content, "utf-8")
    assert d.main() == 1
    assert "❌ config.yaml" in capsys.readouterr().out


def test_doctor_reports_low_disk(all_ok, monkeypatch, capsys):
    monkeypatch.setattr(d.shutil, "disk_usage", lambda p: Usage(3 * 10**9))
    assert d.main() == 1
    assert "❌ Свободное место" in capsys.readouterr().out


def test_doctor_reports_missing_geo_and_font(all_ok, capsys):
    (all_ok / "assets" / "geo" / "ne_50m_admin_0_countries.geojson").unlink()
    (all_ok / "fonts" / "history.ttf").unlink()
    assert d.main() == 1
    out = capsys.readouterr().out
    assert "tools.geo --download" in out and "history.ttf" in out


def test_doctor_reports_missing_channel_file(all_ok, capsys):
    (all_ok / "channels" / "science" / "brand.md").unlink()
    assert d.main() == 1
    assert "science" in capsys.readouterr().out


def _format_config(root):
    (root / "config.yaml").write_text("drawing_font_file: hand.ttf\nformats: {stickman-joke: {}}\n", "utf-8")
    (root / "fonts" / "hand.ttf").write_bytes(b"f")
    (root / "formats").mkdir()
    (root / "formats" / "stickman-joke.md").write_text("манера", "utf-8")


FORMAT = ["--format", "stickman-joke"]


def test_format_checks_pass_when_all_is_ready(all_ok):
    _format_config(all_ok)
    assert d.main(FORMAT) == 0


def test_run_without_format_needs_no_chrome_font_or_cloudflare(all_ok, monkeypatch):
    monkeypatch.setattr(d, "browser_path", lambda: None)
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN")
    (all_ok / "config.yaml").write_text("drawing_font_file: hand.ttf\n", "utf-8")
    assert d.main() == 0


def test_doctor_reports_missing_chrome(all_ok, monkeypatch, capsys):
    _format_config(all_ok)
    monkeypatch.setattr(d, "browser_path", lambda: None)
    assert d.main(FORMAT) == 1
    assert "Chrome" in capsys.readouterr().out


def test_doctor_reports_missing_drawing_font(all_ok, capsys):
    _format_config(all_ok)
    (all_ok / "fonts" / "hand.ttf").unlink()
    assert d.main(FORMAT) == 1
    assert "hand.ttf" in capsys.readouterr().out


def test_doctor_reports_missing_cloudflare_key(all_ok, monkeypatch, capsys):
    _format_config(all_ok)
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN")
    assert d.main(FORMAT) == 1
    out = capsys.readouterr().out
    assert "CLOUDFLARE_API_TOKEN" in out and SECRET not in out


def test_doctor_reports_unknown_format(all_ok, capsys):
    _format_config(all_ok)
    assert d.main(["--format", "stickman-jok"]) == 1
    assert "stickman-jok" in capsys.readouterr().out


def test_doctor_painted_story_checks_mflux(all_ok, monkeypatch, capsys):
    (all_ok / "config.yaml").write_text(
        "drawing_font_file: hand.ttf\npaint: {mflux_bin: nope/bin, local_model: Org/Model}\n"
        "formats: {painted-story: {painting: true}}\n", "utf-8")
    (all_ok / "fonts" / "hand.ttf").write_bytes(b"f")
    (all_ok / "formats").mkdir()
    (all_ok / "formats" / "painted-story.md").write_text("манера", "utf-8")
    monkeypatch.setenv("HF_HUB_CACHE", str(all_ok / "hub"))
    assert d.main(["--format", "painted-story"]) == 0
    out = capsys.readouterr().out
    assert "⚠️ mflux" in out and "uv venv -p 3.12 .venv-mflux" in out and "cloudflare" in out
    assert "Проблем" not in out


def test_check_mflux_ok_with_binary_and_cached_model(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "ROOT", tmp_path)
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "mflux-generate-flux2-edit").write_text("x")
    (tmp_path / "hub" / "models--Org--Model").mkdir(parents=True)
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hub"))
    assert d.check_mflux({"paint": {"mflux_bin": "bin", "local_model": "Org/Model"}}).ok
