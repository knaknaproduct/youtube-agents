"""Фоны от нейросети: заказ, размер и запись в библиотеку."""
import io

import pytest
import yaml
from PIL import Image

import base64
import json
import urllib.error

from tools.backgrounds import QuotaError, cloudflare_image, generate_background, multipart


def _picture(size=(1344, 768)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, "green").save(out, "JPEG")
    return out.getvalue()


class Fetch:
    def __init__(self):
        self.prompts = []

    def __call__(self, prompt):
        self.prompts.append(prompt)
        return _picture()


def test_background_is_saved_full_frame(tmp_path):
    path = generate_background("market", "улица", root=tmp_path, fetch=Fetch())
    assert path == tmp_path / "backgrounds" / "market.jpg"
    assert Image.open(path).size == (1920, 1080)


def test_prompt_gets_common_style_and_ban_on_people_and_text(tmp_path):
    fetch = Fetch()
    generate_background("market", "medieval street", root=tmp_path, fetch=fetch)
    assert "medieval street" in fetch.prompts[0]
    assert "ink outlines" in fetch.prompts[0] and "no people" in fetch.prompts[0] and "no text" in fetch.prompts[0]


def test_record_is_written_to_the_list(tmp_path):
    generate_background("market", "улица", root=tmp_path, fetch=Fetch())
    generate_background("hall", "зал", root=tmp_path, fetch=Fetch())
    data = yaml.safe_load((tmp_path / "backgrounds.yaml").read_text("utf-8"))
    assert data["market"]["prompt"] == "улица" and data["hall"]["prompt"] == "зал"
    assert data["market"]["model"] and data["market"]["date"]


def test_existing_background_is_kept_without_force(tmp_path):
    fetch = Fetch()
    generate_background("market", "улица", root=tmp_path, fetch=fetch)
    generate_background("market", "другая улица", root=tmp_path, fetch=fetch)
    assert len(fetch.prompts) == 1


def test_force_replaces_background(tmp_path):
    fetch = Fetch()
    generate_background("market", "улица", root=tmp_path, fetch=fetch)
    generate_background("market", "другая улица", force=True, root=tmp_path, fetch=fetch)
    assert len(fetch.prompts) == 2


def test_failed_request_leaves_no_file(tmp_path):
    def broken(prompt):
        raise RuntimeError("норма кончилась")

    with pytest.raises(RuntimeError):
        generate_background("market", "улица", root=tmp_path, fetch=broken)
    assert not (tmp_path / "backgrounds" / "market.jpg").exists()


def test_broken_picture_leaves_no_file(tmp_path):
    with pytest.raises(RuntimeError):
        generate_background("market", "улица", root=tmp_path, fetch=lambda p: b"not a picture")
    assert not (tmp_path / "backgrounds" / "market.jpg").exists()


@pytest.mark.parametrize("name", ["../evil", "a/b", "", "Улица"])
def test_unsafe_name_is_rejected(tmp_path, name):
    with pytest.raises(ValueError):
        generate_background(name, "улица", root=tmp_path, fetch=Fetch())


def test_multipart_carries_image_files(tmp_path):
    jpg = tmp_path / "ref.jpg"
    jpg.write_bytes(b"\xff\xd8JPEGBYTES")
    body, content_type = multipart({"prompt": "p"}, [("input_image_0", jpg)])
    assert content_type.startswith("multipart/form-data; boundary=")
    assert b'name="input_image_0"; filename="' in body
    assert b"JPEGBYTES" in body and b'name="prompt"' in body


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, *a):
        return json.dumps(self.payload).encode()


def _cf_env(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acc")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "tok")


def test_cloudflare_image_sends_images_in_order(tmp_path, monkeypatch):
    _cf_env(monkeypatch)
    first, second = tmp_path / "a.jpg", tmp_path / "b.jpg"
    first.write_bytes(b"FIRSTIMG")
    second.write_bytes(b"SECONDIMG")
    seen = []

    def opener(request, timeout=None, context=None):
        seen.append(request)
        return _Response({"result": {"image": base64.b64encode(b"RESULT").decode()}})

    out = cloudflare_image("p", 1024, 576, [first, second], opener=opener)
    assert out == b"RESULT" and len(seen) == 1
    body = seen[0].data
    assert body.index(b'name="input_image_0"') < body.index(b'name="input_image_1"')
    assert body.index(b"FIRSTIMG") < body.index(b"SECONDIMG")


def test_cloudflare_quota_is_not_retried(monkeypatch):
    _cf_env(monkeypatch)
    calls = []

    def opener(request, timeout=None, context=None):
        calls.append(1)
        raise urllib.error.HTTPError("u", 429, "quota", {}, None)

    with pytest.raises(QuotaError):
        cloudflare_image("p", 1024, 576, opener=opener)
    assert len(calls) == 1


def test_cloudflare_4xx_is_client_error_without_retry(monkeypatch):
    from tools.backgrounds import ClientError
    _cf_env(monkeypatch)
    calls = []

    def opener(request, timeout=None, context=None):
        calls.append(1)
        raise urllib.error.HTTPError("u", 400, "bad", {}, io.BytesIO(b"filtered"))

    with pytest.raises(ClientError):
        cloudflare_image("p", 1024, 576, opener=opener)
    assert len(calls) == 1


@pytest.mark.parametrize("code", [401, 403])
def test_cloudflare_bad_key_is_auth_error_not_client_error(monkeypatch, code):
    from tools.backgrounds import AuthError, ClientError
    _cf_env(monkeypatch)
    calls = []

    def opener(request, timeout=None, context=None):
        calls.append(1)
        raise urllib.error.HTTPError("u", code, "no", {}, io.BytesIO(b"denied"))

    with pytest.raises(AuthError) as err:
        cloudflare_image("p", 1024, 576, opener=opener)
    assert not isinstance(err.value, ClientError) and len(calls) == 1
