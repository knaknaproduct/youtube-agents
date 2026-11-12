"""Богатые фоны от нейросети: на ролик нужно 20–30 штук, героев и текст рисует код."""
from __future__ import annotations

import argparse
import base64
import datetime
import io
import json
import os
import re
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Callable, Sequence

import yaml
from PIL import Image, UnidentifiedImageError

from tools.common import load_config, retry
from tools.drawing import FRAME_H, FRAME_W, LIBRARY
from tools.env import read_dotenv_key
from tools.stock_search import ssl_context

STYLE = ("hand-drawn cartoon illustration, thick black ink outlines, flat warm colors, "
         "comic book background, full bleed, no border, no frame, ")
BAN = ", wide empty foreground, no people, no text, no letters, no signs"
NAME = re.compile(r"[a-z0-9_]+")
EDGE_SHARE = 0.015  # модель любит рисовать рамку по краю
JPEG_QUALITY = 92
TIMEOUT_SEC = 120


class QuotaError(RuntimeError):
    """Дневная норма кончилась: повторять запрос бессмысленно."""


def _key(name: str) -> str:
    value = os.environ.get(name, "").strip() or read_dotenv_key(name)
    if not value:
        raise RuntimeError(f"нет {name}: впишите его в .env")
    return value


def multipart(fields: dict, files: Sequence[tuple[str, Path]] = ()) -> tuple[bytes, str]:
    """Тело запроса multipart/form-data: текстовые поля и файлы-картинки (имя поля, путь)."""
    boundary = uuid.uuid4().hex
    chunks = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode("utf-8")
              for k, v in fields.items()]
    for field, path in files:
        path = Path(path)
        head = (f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{path.name}"\r\n'
                "Content-Type: image/jpeg\r\n\r\n")
        chunks += [head.encode("utf-8"), path.read_bytes(), b"\r\n"]
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


class AuthError(RuntimeError):
    """Cloudflare не принял ключи (401/403): это ошибка настройки, а не сбой кадра."""


class ClientError(RuntimeError):
    """Cloudflare отклонил запрос (4xx: фильтр содержимого, плохой вход): повтор не поможет."""


def cloudflare_image(prompt: str, width: int, height: int, images: Sequence[Path] = (),
                     opener=urllib.request.urlopen) -> bytes:
    """Картинка от модели Cloudflare; образцы уходят полями input_image_0, input_image_1 и так далее."""
    config = load_config()
    files = [(f"input_image_{i}", Path(p)) for i, p in enumerate(images)]
    body, content_type = multipart({"prompt": prompt, "width": width, "height": height}, files)
    url = (f"https://api.cloudflare.com/client/v4/accounts/{_key('CLOUDFLARE_ACCOUNT_ID')}"
           f"/ai/run/{config['background_model']}")
    request = urllib.request.Request(url, body, {"Authorization": f"Bearer {_key('CLOUDFLARE_API_TOKEN')}",
                                                 "Content-Type": content_type})

    def attempt() -> bytes:
        try:
            with opener(request, timeout=TIMEOUT_SEC, context=ssl_context()) as response:
                return base64.b64decode(json.load(response)["result"]["image"])
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise QuotaError("норма Cloudflare на сегодня кончилась, она сбрасывается в 03:00 по Москве") from e
            detail = f"Cloudflare ответил {e.code}: {e.read()[:200].decode('utf-8', 'replace')}"
            if e.code in (401, 403):
                raise AuthError(f"{detail}. Проверь CLOUDFLARE_ACCOUNT_ID и CLOUDFLARE_API_TOKEN в .env") from e
            if 400 <= e.code < 500:
                raise ClientError(detail) from e
            raise RuntimeError(detail) from e

    return retry(attempt, no_retry=(QuotaError, AuthError, ClientError))


def fetch_image(prompt: str) -> bytes:
    config = load_config()
    return cloudflare_image(prompt, config["background_width"], config["background_height"])


def _fit(raw: bytes) -> Image.Image:
    try:
        image = Image.open(io.BytesIO(raw)).convert("RGB")
    except (UnidentifiedImageError, OSError) as e:
        raise RuntimeError(f"сервис вернул не картинку: {e}") from e
    dx, dy = round(image.width * EDGE_SHARE), round(image.height * EDGE_SHARE)
    return image.crop((dx, dy, image.width - dx, image.height - dy)).resize((FRAME_W, FRAME_H), Image.LANCZOS)


def _remember(root: Path, name: str, prompt: str) -> None:
    path = root / "backgrounds.yaml"
    data = yaml.safe_load(path.read_text("utf-8")) if path.exists() else None
    data = data or {}
    data[name] = {"prompt": prompt, "model": load_config()["background_model"],
                  "date": datetime.date.today().isoformat()}
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=True), "utf-8")


def generate_background(name: str, prompt: str, force: bool = False, root: Path = LIBRARY,
                        fetch: Callable[[str], bytes] = fetch_image) -> Path:
    if not NAME.fullmatch(name):
        raise ValueError(f"имя фона только из латиницы, цифр и _: {name!r}")
    root = Path(root)
    out = root / "backgrounds" / f"{name}.jpg"
    if out.exists() and not force:
        return out
    picture = _fit(fetch(STYLE + prompt + BAN))
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(f"{name}.part.jpg")
    picture.save(part, "JPEG", quality=JPEG_QUALITY)
    part.replace(out)
    _remember(root, name, prompt)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Заказать фон для рисованных кадров")
    ap.add_argument("--name", required=True, help="имя фона латиницей, например market_street")
    ap.add_argument("--prompt", required=True, help="что нарисовать, по-английски")
    ap.add_argument("--force", action="store_true", help="заменить готовый фон")
    args = ap.parse_args(argv)
    try:
        print(generate_background(args.name, args.prompt, args.force))
    except (OSError, RuntimeError, ValueError, KeyError) as e:
        print(str(e), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
