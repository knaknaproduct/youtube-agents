from __future__ import annotations

import pytest

import tools.doctor as d

SECRET = "pexels-secret-value"


@pytest.fixture
def all_ok(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.yaml").write_text("pause_sec: 0.3\nrender: {width: 1080}\n", "utf-8")
    monkeypatch.setattr(d, "PY_VERSION", (3, 9, 6))
    monkeypatch.setattr(d, "_importable", lambda name: True)
    monkeypatch.setattr(d.shutil, "which", lambda name: f"/opt/homebrew/bin/{name}")
    monkeypatch.setattr(d, "ffmpeg_has_subtitles", lambda: True)
    monkeypatch.setenv("PEXELS_API_KEY", SECRET)
    monkeypatch.delenv("PIXABAY_API_KEY", raising=False)
    return tmp_path


def test_all_ok_exit_0_and_key_value_never_printed(all_ok, capsys):
    assert d.main() == 0
    out = capsys.readouterr().out
    assert "❌" not in out and out.count("✅") == 8
    assert "найден" in out and SECRET not in out


def test_key_from_dotenv(all_ok, monkeypatch, capsys):
    monkeypatch.delenv("PEXELS_API_KEY")
    (all_ok / ".env").write_text(f"PEXELS_API_KEY={SECRET}\n", "utf-8")
    assert d.main() == 0
    out = capsys.readouterr().out
    assert SECRET not in out


def test_missing_key(all_ok, monkeypatch, capsys):
    monkeypatch.delenv("PEXELS_API_KEY")
    assert d.main() == 1
    out = capsys.readouterr().out
    assert "❌ PIXABAY_API_KEY: не найден" in out and ".env" in out


def test_pixabay_key_found(all_ok, monkeypatch, capsys):
    monkeypatch.delenv("PEXELS_API_KEY")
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
