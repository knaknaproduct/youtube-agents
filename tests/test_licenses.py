import pytest

from tools.licenses import attribution_lines, check_music, parse_licenses

HEADER = "| file | source | url | license | attribution_required | downloaded | screenshot |"
SEP = "|---|---|---|---|---|---|---|"
EXAMPLE = "| EXAMPLE.mp3 | Pixabay Music | https://example.org/x | Pixabay Content License | no | 2026-01-01 | shots/x.png |"
ROW = "| тёплый джаз.mp3 | Incompetech | https://example.org/t | CC BY 4.0 | yes | 2026-11-03 | shots/t.png |"


@pytest.fixture
def recs(tmp_path):
    p = tmp_path / "LICENSES.md"
    p.write_text("Заметка\n\n" + "\n".join([HEADER, SEP, EXAMPLE, ROW]) + "\n", encoding="utf-8")
    return parse_licenses(p)


def test_parse_licenses_handles_cyrillic_filenames(recs):
    assert list(recs) == ["тёплый джаз.mp3"]
    assert recs["тёплый джаз.mp3"]["source"] == "Incompetech"
    assert recs["тёплый джаз.mp3"]["attribution_required"] is True


def test_check_music_blocks_track_without_record():
    errs = check_music({"music": [{"file": "assets/music/нет.mp3", "from_chapter": 1}]}, {})
    assert len(errs) == 1 and "LICENSES.md" in errs[0] and "нет.mp3" in errs[0]


def test_check_music_passes_without_music_block():
    assert check_music({}, {}) == []


def test_attribution_lines_only_for_required(recs):
    tl = {"music": [{"file": "assets/music/тёплый джаз.mp3", "from_chapter": 1}]}
    assert attribution_lines(tl, recs) == ["Music: тёплый джаз.mp3 (Incompetech, https://example.org/t)"]
    recs["тёплый джаз.mp3"]["attribution_required"] = False
    assert attribution_lines(tl, recs) == []


def _write(tmp_path, row):
    p = tmp_path / "L.md"
    p.write_text("\n".join([HEADER, SEP, row]) + "\n", encoding="utf-8")
    return p


def test_escaped_pipe_in_url_parses(tmp_path):
    row = r"| a.mp3 | S | https://x/?a=b\|c | CC BY | yes | 2026-11-03 | s.png |"
    r = parse_licenses(_write(tmp_path, row))["a.mp3"]
    assert r["url"] == "https://x/?a=b|c" and r["attribution_required"] is True


def test_unescaped_pipe_raises(tmp_path):
    row = "| a.mp3 | S | https://x/?a=b|c | CC BY | yes | 2026-11-03 | s.png |"
    with pytest.raises(ValueError, match="L.md:3"):
        parse_licenses(_write(tmp_path, row))


def test_short_row_raises(tmp_path):
    with pytest.raises(ValueError, match="L.md:3"):
        parse_licenses(_write(tmp_path, "| a.mp3 |"))


def test_empty_license_or_url_raises(tmp_path):
    with pytest.raises(ValueError, match="license"):
        parse_licenses(_write(tmp_path, "| a.mp3 | S | https://x |  | yes | d | s |"))
    with pytest.raises(ValueError, match="url"):
        parse_licenses(_write(tmp_path, "| a.mp3 | S |  | CC | yes | d | s |"))


import unicodedata


@pytest.mark.parametrize("row_form,file_form", [("NFC", "NFD"), ("NFD", "NFC")])
def test_unicode_normalization_matches_track(tmp_path, row_form, file_form):
    name = "тёплый йогурт.mp3"
    row = f"| {unicodedata.normalize(row_form, name)} | S | https://x | CC BY | yes | d | s |"
    recs = parse_licenses(_write(tmp_path, row))
    tl = {"music": [{"file": "assets/music/" + unicodedata.normalize(file_form, name), "from_chapter": 1}]}
    assert unicodedata.normalize(file_form, name) != unicodedata.normalize(row_form, name)
    assert check_music(tl, recs) == []
    assert attribution_lines(tl, recs) == [f"Music: {unicodedata.normalize('NFC', name)} (S, https://x)"]


@pytest.mark.parametrize("value,expected", [
    ("yes", True), ("Да", True), (" TRUE ", True), ("1", True),
    ("no", False), ("НЕТ", False), ("false", False), ("0", False),
])
def test_attribution_required_values(tmp_path, value, expected):
    row = f"| a.mp3 | S | https://x | CC | {value} | d | s |"
    assert parse_licenses(_write(tmp_path, row))["a.mp3"]["attribution_required"] is expected


@pytest.mark.parametrize("value", ["", "maybe", "y", "требуется"])
def test_attribution_required_unknown_value_raises(tmp_path, value):
    row = f"| a.mp3 | S | https://x | CC | {value} | d | s |"
    with pytest.raises(ValueError, match="L.md:3.*attribution_required"):
        parse_licenses(_write(tmp_path, row))


def test_music_empty_list_is_valid():
    assert check_music({"music": []}, {}) == []


def test_every_music_track_needs_license(recs):
    tl = {"music": [{"file": "assets/music/тёплый джаз.mp3", "from_chapter": 1},
                    {"file": "assets/music/нет.mp3", "from_chapter": 3}]}
    errs = check_music(tl, recs)
    assert len(errs) == 1 and "нет.mp3" in errs[0]


def _archive(url, author):
    return {"visual": {"type": "archive", "source": "Wikimedia Commons", "url": url,
                       "license": "CC BY 4.0", "attribution": author}}


def test_attribution_has_music_and_visuals_without_duplicates(recs):
    tl = {"music": [{"file": "assets/music/тёплый джаз.mp3", "from_chapter": 1},
                    {"file": "assets/music/тёплый джаз.mp3", "from_chapter": 3}],
          "chapters": [{"scenes": [_archive("https://c/1", "Анна"), _archive("https://c/1", "Анна")]}]}
    assert attribution_lines(tl, recs) == [
        "Music: тёплый джаз.mp3 (Incompetech, https://example.org/t)",
        "Анна, Wikimedia Commons, CC BY 4.0 (https://c/1)"]


def test_stock_authors_stay_out_of_attribution():
    tl = {"music": [], "chapters": [{"scenes": [{"visual": {
        "type": "stock", "source": "Pixabay", "url": "u", "license": "Pixabay", "attribution": "Боб"}}]}]}
    assert attribution_lines(tl, {}) == []


def test_attribution_skips_public_domain_and_cc0_archive():
    def scene(i, lic):
        return {"id": str(i), "visual": {"type": "archive", "attribution": f"Автор {i}", "source": "wikimedia", "license": lic, "url": f"https://x/{i}"}}
    tl = {"music": [], "chapters": [{"id": 1, "scenes": [scene(1, "Public domain"), scene(2, "CC0"), scene(3, "CC BY 4.0")]}]}
    assert attribution_lines(tl, {}) == ["Автор 3, wikimedia, CC BY 4.0 (https://x/3)"]


def _ref(license_name):
    return {"vase": {"path": "assets/refs/vase.jpg", "source": "Wikimedia Commons", "url": "https://c/v",
                     "license": license_name, "attribution": "Иван", "width": 1, "height": 1}}


def test_attribution_includes_cc_by_refs():
    line = "Иван, Wikimedia Commons, CC BY 4.0 (https://c/v)"
    assert attribution_lines({}, {}, refs=_ref("CC BY 4.0")) == [line]
    tl = {"chapters": [{"scenes": [{"visual": {"type": "archive", "attribution": "Иван", "source": "Wikimedia Commons",
                                                "license": "CC BY 4.0", "url": "https://c/v"}}]}]}
    assert attribution_lines(tl, {}, refs=_ref("CC BY 4.0")) == [line]


def test_attribution_skips_cc0_refs():
    assert attribution_lines({}, {}, refs=_ref("CC0 1.0")) == []
    assert attribution_lines({}, {}, refs=_ref("Public domain")) == []


def test_attribution_cc_by_ref_without_author_falls_back_to_source():
    refs = _ref("CC BY 4.0")
    refs["vase"]["attribution"] = ""
    assert attribution_lines({}, {}, refs=refs) == ["Wikimedia Commons, Wikimedia Commons, CC BY 4.0 (https://c/v)"]
