"""Проверка установки: python3 -m tools.doctor (из корня проекта).

Импортирует только стандартную библиотеку и модули tools без внешних зависимостей,
чтобы работать даже до `pip install -r requirements.txt`.
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import sys
from pathlib import Path
from typing import NamedTuple

from tools.channels import CHANNELS, FONT_DIR
from tools.drawing import browser_path, is_firefox
from tools.env import read_dotenv_key
from tools.probe import ffmpeg_has_subtitles

PY_VERSION = tuple(sys.version_info[:3])
MIN_PY = (3, 9)
ROOT = Path(__file__).resolve().parent.parent
GEO_FILE = Path("assets/geo/ne_50m_admin_0_countries.geojson")
DEFAULT_MIN_FREE_GB = 10

VENV_HINT = ("активируйте окружение: source .venv/bin/activate, "
             "затем pip install -r requirements.txt (см. README, «Установка»)")
FFMPEG_HINT = ("brew install ffmpeg-full и добавьте в ~/.zprofile строку "
               "export PATH=\"$(brew --prefix ffmpeg-full)/bin:$PATH\", "
               "потом откройте новое окно терминала (см. README, «Установка»)")


class Check(NamedTuple):
    ok: bool
    label: str
    hint: str = ""
    warn: bool = False  # не блокирует: печатается ⚠️, в «Проблем» не считается


def _importable(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def check_python() -> Check:
    v = ".".join(str(x) for x in PY_VERSION)
    if tuple(PY_VERSION[:2]) >= MIN_PY:
        return Check(True, f"Python {v}")
    return Check(False, f"Python {v} (нужен 3.9 или новее)",
                 "brew install python, затем пересоздайте окружение: python3 -m venv .venv")


def check_module(module: str, label: str) -> Check:
    if _importable(module):
        return Check(True, label)
    return Check(False, f"{label}: не установлен", VENV_HINT)


def check_binary(name: str) -> Check:
    path = shutil.which(name)
    if path:
        return Check(True, f"{name}: {path}")
    return Check(False, f"{name}: не найден", FFMPEG_HINT)


def check_subtitles() -> Check:
    label = "ffmpeg умеет субтитры (фильтр subtitles)"
    try:
        ok = ffmpeg_has_subtitles()
    except OSError:
        return Check(False, f"{label}: ffmpeg не запускается", FFMPEG_HINT)
    if ok:
        return Check(True, label)
    return Check(False, f"{label}: нет — обычный ffmpeg из Homebrew собран без libass", FFMPEG_HINT)


def check_stock_key() -> Check:
    name = "PIXABAY_API_KEY"
    if os.environ.get(name, "").strip() or read_dotenv_key(name):
        return Check(True, f"{name}: найден")
    return Check(False, f"{name}: не найден",
                 "скопируйте .env.example в .env и впишите строку PIXABAY_API_KEY=ваш_ключ "
                 "(бесплатно на https://pixabay.com/api/docs/)")


def check_cloudflare_keys() -> Check:
    missing = [n for n in ("CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN")
               if not (os.environ.get(n, "").strip() or read_dotenv_key(n))]
    if missing:
        return Check(False, f"ключи Cloudflare для фонов: нет {', '.join(missing)}",
                     "впишите их в .env, шаблон в .env.example")
    return Check(True, "ключи Cloudflare для фонов")


def check_geo() -> Check:
    if GEO_FILE.is_file():
        return Check(True, "данные для карт")
    return Check(False, "данные для карт: не найдены", "выполните python3 -m tools.geo --download")


def check_channels() -> Check:
    try:
        import yaml
    except ImportError:
        return Check(False, "каналы: не прочитать без PyYAML", VENV_HINT)
    problems = []
    for channel in CHANNELS:
        folder = Path("channels") / channel
        if not (folder / "brand.md").is_file() or not (folder / "style.yaml").is_file():
            problems.append(f"{channel}: нет brand.md или style.yaml")
            continue
        font = yaml.safe_load((folder / "style.yaml").read_text("utf-8")).get("font_file", "")
        if not (FONT_DIR / font).is_file():
            problems.append(f"{channel}: нет шрифта {font} в {FONT_DIR}")
    if problems:
        return Check(False, "каналы: " + "; ".join(problems), "верните файлы канала или установите шрифт")
    return Check(True, "каналы и шрифты")


def check_chrome() -> Check:
    browser = browser_path()
    if browser:
        return Check(True, f"{'Firefox' if is_firefox(browser) else 'Chrome'} для рисованных кадров")
    return Check(False, "браузер для кадров: не найден", "установите Google Chrome или Firefox")


def check_drawing_font() -> Check:
    try:
        import yaml
        font = (yaml.safe_load(Path("config.yaml").read_text("utf-8")) or {}).get("drawing_font_file")
    except Exception:
        return Check(True, "шрифт рисунков: проверка пропущена, см. строку про config.yaml")
    if not font or (FONT_DIR / font).is_file():
        return Check(True, "шрифт рисунков")
    return Check(False, f"шрифт рисунков: нет {font} в {FONT_DIR}", "установите шрифт, ссылка в assets/drawing/LICENSES.md")


def _hf_cache() -> Path:
    if os.environ.get("HF_HUB_CACHE"):
        return Path(os.environ["HF_HUB_CACHE"])
    if os.environ.get("HF_HOME"):
        return Path(os.environ["HF_HOME"]) / "hub"
    return Path.home() / ".cache" / "huggingface" / "hub"


def check_mflux(config: dict) -> Check:
    """Локальная отрисовка кадров на Mac: mflux и модель в кэше Hugging Face."""
    paint = config.get("paint") or {}
    tool = ROOT / str(paint.get("mflux_bin", ".venv-mflux/bin")) / "mflux-generate-flux2-edit"
    model = str(paint.get("local_model", ""))
    folder = _hf_cache() / ("models--" + model.replace("/", "--"))
    missing = [n for n, ok in ((f"нет {tool}", tool.is_file()), (f"модель {model} не скачана", folder.is_dir())) if not ok]
    if not missing:
        return Check(True, "mflux и модель для рисованных кадров")
    return Check(False, f"mflux для рисованных кадров: {'; '.join(missing)}",
                 "без mflux доступен только движок cloudflare; для local: "
                 "uv venv -p 3.12 .venv-mflux && uv pip install -p .venv-mflux mflux==0.24.0, "
                 "модель скачается при первом локальном запуске tools.paint", warn=True)


def _min_free_gb() -> float:
    """Порог из config.yaml; если файл испорчен, об этом отдельно скажет check_config."""
    try:
        import yaml
    except ImportError:
        return DEFAULT_MIN_FREE_GB
    try:
        data = yaml.safe_load(Path("config.yaml").read_text("utf-8"))
        return float(data.get("min_free_gb", DEFAULT_MIN_FREE_GB))
    except (OSError, AttributeError, ValueError, yaml.YAMLError):
        return DEFAULT_MIN_FREE_GB


def check_disk() -> Check:
    free = shutil.disk_usage(".").free / 10**9
    need = _min_free_gb()
    label = f"Свободное место: {free:.0f} ГБ"
    if free >= need:
        return Check(True, label)
    return Check(False, f"{label}, нужно минимум {need:.0f} ГБ", "освободите место на диске")


def check_config(path: str = "config.yaml") -> Check:
    hint = "запускайте из корня проекта; если файл испорчен, верните его из git"
    p = Path(path)
    if not p.is_file():
        return Check(False, f"config.yaml: не найден в {Path.cwd()}", hint)
    try:
        import yaml
    except ImportError:
        return Check(False, "config.yaml: не прочитать без PyYAML", VENV_HINT)
    try:
        data = yaml.safe_load(p.read_text("utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        return Check(False, f"config.yaml: ошибка чтения ({type(e).__name__})", hint)
    if not isinstance(data, dict):
        return Check(False, "config.yaml: неверный формат", hint)
    return Check(True, "config.yaml читается")


def check_format(name: str) -> Check:
    try:
        import yaml
        formats = (yaml.safe_load(Path("config.yaml").read_text("utf-8")) or {}).get("formats") or {}
    except Exception:
        return Check(False, f"формат {name}: не прочитать config.yaml")
    if name in formats and (Path("formats") / f"{name}.md").is_file():
        return Check(True, f"формат {name}")
    return Check(False, f"формат {name}: не найден", f"есть: {', '.join(sorted(formats))}")


def run_checks(fmt: str | None = None) -> list[Check]:
    checks = [
        check_python(),
        check_module("yaml", "PyYAML"),
        check_module("edge_tts", "edge-tts"),
        check_module("matplotlib", "matplotlib"),
        check_module("yt_dlp", "yt-dlp"),
        check_binary("ffmpeg"),
        check_binary("ffprobe"),
        check_subtitles(),
        check_stock_key(),
        check_config(),
        check_geo(),
        check_channels(),
        check_disk(),
    ]
    if not fmt:
        return checks
    checks += [check_format(fmt), check_cloudflare_keys(), check_chrome(), check_drawing_font()]
    try:
        import yaml
        config = yaml.safe_load(Path("config.yaml").read_text("utf-8")) or {}
        painting = bool(((config.get("formats") or {}).get(fmt) or {}).get("painting"))
    except Exception:
        return checks  # испорченный config.yaml уже показал check_config
    return checks + ([check_mflux(config)] if painting else [])


def main(argv: list[str] = ()) -> int:
    ap = argparse.ArgumentParser(prog="tools.doctor")
    ap.add_argument("--format", help="проверить ещё и всё нужное для формата, например stickman-joke")
    checks = run_checks(ap.parse_args(list(argv)).format)
    print("Проверка установки youtube-agents:")
    for c in checks:
        print(f"{'✅' if c.ok else '⚠️' if c.warn else '❌'} {c.label}")
        if not c.ok and c.hint:
            print(f"   → {c.hint}")
    bad = sum(not c.ok and not c.warn for c in checks)
    print("Всё готово." if not bad else f"Проблем: {bad}. Исправьте пункты с ❌ и запустите проверку снова.")
    return 1 if bad else 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    sys.exit(main(sys.argv[1:]))
