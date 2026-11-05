# Формат «рисованный стикмен»: план работ

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `/make-video --format stickman-joke|stickman-mystery` собирает ролик из кадров, нарисованных кодом, с необязательными картами и графиками.

**Architecture:** новый модуль `tools/drawing.py` превращает JSON-описание кадра в SVG и PNG. Рисунок становится четвёртым видом в `tools/graphics.py` и обрабатывается в сборке как архивное фото. Формат это поле `format` в `timeline.json`, а `effective_config` подставляет его настройки из `config.yaml`.

**Tech Stack:** Python 3 (стандартная библиотека, PyYAML, Pillow через matplotlib), SVG, Chrome без окна, ffmpeg, pytest.

**Spec:** `docs/superpowers/specs/2026-11-05-stickman-format-design.md`

## Global Constraints

- Кадр 1920×1080, файл `assets/graphics/drawing_<id сцены>.png`, `source: generated`.
- Запуск без `--format` не меняется: все 414 тестов остаются зелёными, в `timeline.json` нет поля `format`.
- Новых пакетов Python нет. Платных сервисов нет.
- Шрифт только с открытой лицензией, лежит в `~/Library/Fonts` как шрифты каналов (`tools.channels.FONT_DIR`).
- Реплика 10–18 слов, `max_scene_sec: 8`.
- Карты, графики и таймлайны разрешает `graphics: true`, цифры только из `sources.md`.
- Весь текст проекта на русском, файлы в UTF-8, пути с кириллицей и пробелами работают.
- Команды запускать через `zsh -lc` с активным `.venv`. `.env` не читать.
- Работа идёт на ветке `feat/stickman-format`, в `main` не коммитить.

## Review Focus

1. Спецсимволы `&`, `<`, `"` в реплике на облачке: текст виден как есть, SVG не ломается.
2. Папка запуска с кириллицей, пробелами и апострофом: Chrome находит файл, картинка создаётся.
3. Правка предмета или фона в библиотеке: кадры с ним перерисовываются, хотя описание не менялось.
4. Сбой Chrome на 120-м кадре: готовые кадры не переделываются, пустой файл не считается готовым.
5. Повторный `script_merge` без `--format`: формат запуска и уже назначенные рисунки не теряются.

---

### Task 1: Рисунок из описания

**Files:**
- Create: `tools/drawing.py`, `tests/test_drawing.py`
- Create: `assets/drawing/backgrounds/{wall,hills,night,sea,square,plain}.svg`, `assets/drawing/props/{turnip,ship,scroll,bundle}.svg`, `assets/drawing/LICENSES.md`
- Modify: `config.yaml`

**Interfaces:**
- Produces: `compile_svg(spec: dict, font: str, root: Path = Path("assets/drawing")) -> str`; `library_digest(root: Path = Path("assets/drawing")) -> str`; константы `ARMS`, `LEGS`, `MOODS`, `HATS`, `HEAD_Y`, `HEAD_R`, `ITEM_KINDS = ("hero", "person", "crowd", "prop", "bubble", "board", "svg")`.
- Формат файлов фона и предмета: SVG-фрагмент без тега `<svg>`. Предмет нарисован вокруг точки (0, 0). Фон занимает весь кадр; `plain` пустой.

- [ ] **Step 1: Создать ветку и закоммитить документы**

```bash
git switch -c feat/stickman-format
git add docs/superpowers/specs/2026-11-05-stickman-format-design.md docs/superpowers/plans/2026-11-05-stickman-format.md
git commit -m "docs: описание и план формата стикмен"
```

- [ ] **Step 2: Поставить шрифт**

Скачать `Neucha-Regular.ttf` из репозитория `google/fonts`, папка `ofl/neucha`, в `~/Library/Fonts`. Проверить кириллицу: Pillow рисует «Возрождение» без пустых квадратов. Записать источник и лицензию OFL в `assets/drawing/LICENSES.md`. В `config.yaml` добавить `drawing_font: Neucha` и `drawing_font_file: Neucha-Regular.ttf`.

- [ ] **Step 3: Написать падающие тесты в `tests/test_drawing.py`**

```python
SPEC = {"background": "plain", "items": [
    {"kind": "hero", "x": 500, "y": 900, "scale": 1, "mood": "shock"},
    {"kind": "bubble", "x": 100, "y": 60, "w": 500, "h": 150, "tip": [400, 300], "lines": ["Мир & война <1>"]}]}

def test_svg_has_frame_size_and_hero_scarf():
    svg = compile_svg(SPEC, "Neucha")
    assert 'width="1920"' in svg and 'height="1080"' in svg and "#e0a92e" in svg

def test_text_is_escaped_and_xml_stays_valid():
    svg = compile_svg(SPEC, "Neucha")
    assert "Мир &amp; война &lt;1&gt;" in svg
    ET.fromstring(svg)

def test_panels_render_each_title_and_clip():
    spec = {"panels": [{"title": f"ДЕНЬ {i}", "background": "plain", "items": []} for i in (1, 2, 3)]}
    svg = compile_svg(spec, "Neucha")
    assert all(f"ДЕНЬ {i}" in svg for i in (1, 2, 3)) and svg.count("<clipPath") == 3

def test_crowd_is_stable_for_same_seed():
    spec = {"background": "plain", "items": [{"kind": "crowd", "rows": 3, "seed": 9}]}
    assert compile_svg(spec, "Neucha") == compile_svg(spec, "Neucha")

def test_prop_comes_from_library_and_unknown_raises(tmp_path):
    (tmp_path / "backgrounds").mkdir(); (tmp_path / "props").mkdir()
    (tmp_path / "backgrounds" / "plain.svg").write_text("<g/>", "utf-8")
    (tmp_path / "props" / "cup.svg").write_text('<circle id="cup"/>', "utf-8")
    spec = {"background": "plain", "items": [{"kind": "prop", "name": "cup", "x": 1, "y": 2}]}
    assert 'id="cup"' in compile_svg(spec, "Neucha", tmp_path)
    spec["items"][0]["name"] = "nope"
    with pytest.raises(ValueError, match="nope"):
        compile_svg(spec, "Neucha", tmp_path)

def test_library_digest_changes_with_prop(tmp_path):
    (tmp_path / "props").mkdir(); p = tmp_path / "props" / "cup.svg"; p.write_text("a", "utf-8")
    first = library_digest(tmp_path); p.write_text("b", "utf-8")
    assert library_digest(tmp_path) != first
```

- [ ] **Step 4: Убедиться, что тесты падают**

Run: `python3 -m pytest tests/test_drawing.py -q`
Expected: FAIL, нет модуля `tools.drawing`.

- [ ] **Step 5: Реализовать `tools/drawing.py`**

Перенести геометрию из `Проба стикмен/draw.py`: `figure`, `face`, `hat_svg`, `bubble`, `panel`, фильтры `ink` и `paper`. Сцены из пробы не переносить, их фоны и предметы вынести в `assets/drawing`. Текст всегда через `xml.sax.saxutils.escape`. Толпа строится по `random.Random(seed)`. `library_digest` хеширует `tools/drawing.py` и все файлы в `root` в сортированном порядке.

- [ ] **Step 6: Убедиться, что тесты проходят**

Run: `python3 -m pytest tests/test_drawing.py -q`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add tools/drawing.py tests/test_drawing.py assets/drawing config.yaml
git commit -m "feat: рисунок стикмена из описания"
```

### Task 2: Картинка, сборка и обложка

**Files:**
- Modify: `tools/drawing.py`, `tools/graphics.py`, `tools/render.py`, `tools/cover.py`, `tools/doctor.py`, `tools/validate.py:15-18`
- Test: `tests/test_drawing.py`, `tests/test_graphics.py`, `tests/test_render.py`, `tests/test_cover.py`, `tests/test_doctor.py`

**Interfaces:**
- Consumes: `compile_svg`, `library_digest`.
- Produces: `chrome_path() -> Path | None`; `render_png(svg: str, out: Path, attempts: int = 3) -> Path`; `render_drawing(spec: dict, font: str, out: Path) -> Path`; `STILL_TYPES = ("archive", "drawing")` в `tools/render.py`.

- [ ] **Step 1: Написать падающие тесты**

```python
needs_chrome = pytest.mark.skipif(chrome_path() is None, reason="нет Chrome")

@needs_chrome
def test_png_is_full_frame_in_folder_with_awkward_name(tmp_path):
    out = tmp_path / "Папка с пробелом и 'апострофом" / "a.png"
    render_png('<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080"/>', out)
    assert Image.open(out).size == (1920, 1080)

def test_empty_chrome_output_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(drawing, "_run_chrome", lambda svg, out: out.write_bytes(b""))
    with pytest.raises(RuntimeError):
        render_png("<svg/>", tmp_path / "a.png", attempts=1)
    assert not (tmp_path / "a.png").exists()
```

В `test_graphics.py`: `render_run` рисует `drawing` в `assets/graphics/drawing_1-1.png`, пишет `path` и `source: generated`; второй запуск ничего не перерисовывает; смена `library_digest` перерисовывает; сбой на второй сцене оставляет первую в состоянии, и после повтора рисуется только вторая. Рисование подменять через `monkeypatch` на `tools.graphics.render_drawing`.

В `test_render.py`: у сцены `drawing` в команде `build_chapter_cmd` есть `-loop` и `zoompan`, правка описания меняет `chapter_fingerprint`. В `test_cover.py`: `_pick_scene` выбирает `drawing`, если стоков нет. В `test_doctor.py`: нет Chrome или `drawing_font_file` даёт ❌.

- [ ] **Step 2: Убедиться, что тесты падают**

Run: `python3 -m pytest tests/test_drawing.py tests/test_graphics.py tests/test_render.py tests/test_cover.py tests/test_doctor.py -q`
Expected: новые тесты FAIL.

- [ ] **Step 3: Реализовать**

- `render_png`: SVG во временный файл, адрес через `Path.as_uri()`, Chrome с `--headless=new --disable-gpu --hide-scrollbars --force-device-scale-factor=1 --window-size=1920,1080 --user-data-dir=<временная папка>`, чтобы не мешать открытому браузеру. Результат пишется рядом и заменяет `out` только если файл непустой. До `attempts` попыток через `tools.common.retry`, затем `RuntimeError`.
- `tools/graphics.py`: в `render_run` ветка для `drawing` с `name = f"drawing_{scene['id']}.png"` и `digest = _digest(visual["spec"], config["drawing_font"], library_digest())`. В `--type` добавить `drawing`.
- `tools/validate.py`: `GENERATED_TYPES = ("map", "chart", "timeline", "drawing")`.
- `tools/render.py`: заменить проверку `== "archive"` на `in STILL_TYPES`. В `chapter_fingerprint` учесть `visual.spec`, если он ещё не учтён.
- `tools/cover.py`: в `_pick_scene` и в расчёте `seek` учесть `drawing`.
- `tools/doctor.py`: проверки Chrome и файла шрифта.

- [ ] **Step 4: Убедиться, что всё зелёное**

Run: `python3 -m pytest -q`
Expected: PASS, упавших нет.

- [ ] **Step 5: Commit**

```bash
git add tools tests
git commit -m "feat: кадр drawing в графике, сборке и обложке"
```

### Task 3: Формат запуска, карты и графики

**Files:**
- Create: `formats/stickman-joke.md`, `formats/stickman-mystery.md`
- Modify: `config.yaml`, `tools/common.py`, `tools/script_merge.py`, `tools/validate.py`, `tools/tts.py`, `tools/graphics.py`, `tools/render.py`, `tools/cover.py`
- Test: `tests/test_common.py`, `tests/test_script_merge.py`, `tests/test_validate.py`, `tests/test_graphics.py`

**Interfaces:**
- Produces: `effective_config(config: dict, tl: dict) -> dict` и `effective_style(style: dict, config: dict) -> dict` в `tools/common.py`; `allowed_visuals(config: dict) -> tuple[str, ...]` в `tools/validate.py`; `merge_chapters(run_dir, channel, target_sec, fmt: str | None = None) -> dict`; `script_merge --format`.

- [ ] **Step 1: Написать падающие тесты**

```python
CFG = {"pause_sec": 0.3, "max_scene_sec": 15,
       "formats": {"stickman-joke": {"max_scene_sec": 8, "pause_sec": 0.2, "graphics": True, "style": {"accent": "E0A92E"}}}}

def test_format_overrides_numbers_without_touching_source():
    got = effective_config(CFG, {"format": "stickman-joke"})
    assert got["max_scene_sec"] == 8 and got["pause_sec"] == 0.2 and CFG["max_scene_sec"] == 15

def test_no_format_returns_config_as_is():
    assert effective_config(CFG, {}) == CFG

def test_unknown_format_is_an_error():
    with pytest.raises(ValueError, match="stickman-x"):
        effective_config(CFG, {"format": "stickman-x"})

def test_format_style_replaces_only_its_keys():
    cfg = effective_config(CFG, {"format": "stickman-joke"})
    assert effective_style({"accent": "000000", "text": "FFFFFF"}, cfg) == {"accent": "E0A92E", "text": "FFFFFF"}
    assert effective_style({"accent": "000000"}, CFG) == {"accent": "000000"}

def test_allowed_visuals_follow_the_switch():
    assert allowed_visuals({"graphics": True}) == ("drawing", "map", "chart", "timeline")
    assert allowed_visuals({"graphics": False}) == ("drawing",)
```

В `test_script_merge.py`: без `fmt` поля `format` в timeline нет; `fmt` записывается; повторный вызов без `fmt` сохраняет формат и рисунок сцены с тем же `query`. В `test_validate.py`: для формата реплика на 9 секунд это ошибка, кадр `stock` это ошибка, `drawing` без `spec` это ошибка, `map` при `graphics: false` это ошибка, `map` при `graphics: true` проходит, `chart` без `data_source` по-прежнему ошибка. В `test_graphics.py`: заставка и карта получают цвета формата.

- [ ] **Step 2: Убедиться, что тесты падают**

Run: `python3 -m pytest tests/test_common.py tests/test_script_merge.py tests/test_validate.py tests/test_graphics.py -q`
Expected: новые тесты FAIL.

- [ ] **Step 3: Реализовать**

- `config.yaml`: раздел `formats` из описания системы.
- `validate()`, `synthesize_scenes`, `render_run`, `render()` и `make_cover` в начале вызывают `effective_config`. Где загружается `load_style`, результат проходит через `effective_style`.
- `_script` при наличии формата сверяет `visual.type` с `allowed_visuals`.
- Файлы форматов: манера из раздела «Форматы» описания системы, реплика 10–18 слов, `query` по-русски, когда ставить карту, график или таймлайн. Запрет нумерации фактов из `scriptwriter.md` действует.

- [ ] **Step 4: Убедиться, что всё зелёное**

Run: `python3 -m pytest -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add config.yaml formats tools tests
git commit -m "feat: форматы стикмена с картами и графиками"
```

### Task 4: Пробная глава и решение пользователя

**Files:**
- Create: `runs/history/2026-11-05-проба-стикмен/` (рабочая папка, в git не идёт)

**Interfaces:**
- Consumes: всё из задач 1–3. Описания кадров пишутся вручную, агента ещё нет.

- [ ] **Step 1: Собрать запуск**

Одна глава, 35 сцен, формат `stickman-joke`, тема по выбору из Средневековья, реплики 10–18 слов, кадры разные, среди них одна карта и один график. Подойдут сцены из `Проба стикмен`. Данные графика с проверенным источником в `sources.md`.

- [ ] **Step 2: Прогнать озвучку и сборку с замером**

Run: `/usr/bin/time -l python3 -m tools.tts --run "RUN"`, затем `python3 -m tools.graphics --run "RUN"`, затем `/usr/bin/time -l python3 -m tools.render --run "RUN"`
Expected: есть `RUN/final.mp4`. Записать время и пиковую память.

- [ ] **Step 3: Сравнить паузу**

Собрать вторую версию с `pause_sec: 0.15`. Прослушивает пользователь.

- [ ] **Step 4: Показать пользователю и остановиться**

Показать обе версии, время и память. Спросить про рубленую речь, голос Dmitry и оставить ли `graphics: true` включённым. **Дальше не идти до ответа.** Записать выбранные значения в `config.yaml`. Если сборка упёрлась в память или нужен другой голос, сначала исправить описание системы.

- [ ] **Step 5: Commit**

```bash
git add config.yaml docs
git commit -m "chore: настройки формата по итогам пробной главы"
```

### Task 5: Богатые фоны и одежда

**Files:**
- Create: `tools/backgrounds.py`, `tests/test_backgrounds.py`, `assets/drawing/backgrounds.yaml`
- Modify: `tools/drawing.py`, `tools/doctor.py`, `.env.example`, `tests/test_drawing.py`, `tests/test_doctor.py`

**Interfaces:**
- Produces: `generate_background(name: str, prompt: str, force: bool = False, root: Path = Path("assets/drawing"), fetch: Callable[[str], bytes] = fetch_image) -> Path`; `fetch_image(prompt: str) -> bytes`; `python3 -m tools.backgrounds --name N --prompt P [--force]`.

- [ ] **Step 1: Пробный запрос к Cloudflare**

Сравнить `flux-2-klein-4b` и `flux-1-schnell` на одной сцене: размер, качество, расход нормы. Записать выбор в `Ruling`, а значение в `config.yaml`, поле `background_model`. Сеть через `urllib` с `certifi`, как в `tools/stock_search.py`.

- [ ] **Step 2: Написать падающие тесты**

В `test_backgrounds.py`, с подменой `fetch`: файл `<имя>.png` имеет размер 1920×1080, в запросе есть общий стиль и запрет людей и текста, в `backgrounds.yaml` появилась строка; существующий фон без `force` не перезаписан и `fetch` не вызван; ошибка `fetch` не оставляет файл; имя с `/` или `..` отклоняется. В `test_drawing.py`: фон `.png` попадает в SVG картинкой вне группы `ink`, `.svg` работает как раньше, у героя по умолчанию есть туника и тень. В `test_doctor.py`: нет ключей Cloudflare, строка с ❌ и подсказкой, значения ключей не печатаются.

- [ ] **Step 3: Убедиться, что тесты падают**

Run: `python3 -m pytest tests/test_backgrounds.py tests/test_drawing.py tests/test_doctor.py -q`
Expected: новые тесты FAIL.

- [ ] **Step 4: Реализовать**

Ключи читать через `tools.env.read_dotenv_key` и окружение. Сеть: до 3 попыток через `tools.common.retry`, ошибка нормы даёт понятное сообщение. Обрезка и масштаб через Pillow или ffmpeg. Одежду и тени перенести из `Проба стикмен/rich.py`, `BUBBLE_SIZE = 54`.

- [ ] **Step 5: Заказать базовый набор и проверить глазами**

10 фонов для Средневековья. Собрать по одному кадру с героем на фоне, открыть и посмотреть.

- [ ] **Step 6: Убедиться, что всё зелёное, и закоммитить**

Run: `python3 -m pytest -q`
Expected: PASS.

```bash
git add tools tests assets/drawing/backgrounds assets/drawing/backgrounds.yaml config.yaml .env.example
git commit -m "feat: богатые фоны и одежда героев"
```

### Task 6: Проверки и листы кадров

**Files:**
- Modify: `tools/drawing.py`, `tools/validate.py`
- Test: `tests/test_drawing.py`, `tests/test_validate.py`

**Interfaces:**
- Consumes: `ARMS`, `LEGS`, `MOODS`, `HEAD_Y`, `HEAD_R`, `FONT_DIR` из `tools.channels`.
- Produces: `check_spec(spec: dict, measure: Callable[[str, int], float], root: Path = Path("assets/drawing")) -> list[str]`; `text_measure(font_file: str) -> Callable[[str, int], float]`; `make_sheets(run_dir: Path, per_sheet: int = 12) -> list[Path]`; `python3 -m tools.drawing --run "RUN" --sheets`.

- [ ] **Step 1: Написать падающие тесты**

```python
half = lambda s, size: len(s) * size * .5
HERO = {"kind": "hero", "x": 500, "y": 900, "scale": 1}

def errs(*items, background="plain"):
    return check_spec({"background": background, "items": list(items)}, half)

def test_good_frame_has_no_errors():
    assert errs(HERO) == []

def test_unknown_names_are_reported():
    assert errs(dict(HERO, mood="angry")) and errs(HERO, background="moon")
    assert errs({"kind": "prop", "name": "nope", "x": 1, "y": 1})

def test_long_text_does_not_fit_bubble():
    b = {"kind": "bubble", "x": 0, "y": 0, "w": 200, "h": 100, "tip": [100, 200], "lines": ["о" * 60]}
    assert any("не влезает" in e for e in errs(b))

def test_bubble_tip_on_head_is_reported():
    b = {"kind": "bubble", "x": 0, "y": 0, "w": 900, "h": 100, "tip": [500, 570], "lines": ["да"]}
    assert any("голов" in e for e in errs(HERO, b))

def test_figure_off_frame_by_more_than_ten_percent():
    assert errs(dict(HERO, x=-60)) and not errs(dict(HERO, x=160))

def test_checks_look_inside_panels():
    b = {"kind": "bubble", "x": 0, "y": 0, "w": 200, "h": 100, "tip": [100, 200], "lines": ["о" * 60]}
    assert check_spec({"panels": [{"title": "1", "background": "plain", "items": [b]}]}, half)
```

В `test_validate.py`: совпавшие описания двух сцен это ошибка с обоими номерами; ошибка `check_spec` содержит номер сцены; сцены `map` через `check_spec` не проходят. В `test_drawing.py`: `make_sheets` на 13 картинках даёт 2 файла, на листе виден номер сцены, карты и графики попадают на лист кадром из клипа, сцена без файла пропускается и называется в выводе.

- [ ] **Step 2: Убедиться, что тесты падают**

Run: `python3 -m pytest tests/test_drawing.py tests/test_validate.py -q`
Expected: новые тесты FAIL.

- [ ] **Step 3: Реализовать**

Голова фигуры это круг с центром `(x, y + HEAD_Y * scale)` и радиусом `HEAD_R * scale`, с учётом зеркала. Хвост реплики не заходит внутрь круга. Выход за край считается по габаритам фигуры: доля ширины фигуры вне кадра больше 10% это ошибка. Текст: `measure(строка, размер)` не больше ширины облачка без отступов, высота всех строк не больше высоты. Табличка проверяется так же. `_visuals` при наличии формата вызывает `check_spec` для сцен `drawing` с `text_measure(cfg["drawing_font_file"])` и сравнивает описания через `json.dumps(sort_keys=True)`. Листы делает Pillow, сетка 4×3, подпись это номер сцены; кадр из клипа снимает ffmpeg.

- [ ] **Step 4: Убедиться, что всё зелёное**

Run: `python3 -m pytest -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tools tests
git commit -m "feat: проверки кадров и листы для просмотра"
```

### Task 7: Агент, команда и документы

**Files:**
- Create: `.claude/agents/illustrator.md`
- Modify: `.claude/agents/scriptwriter.md`, `.claude/agents/qa-reviewer.md`, `.claude/skills/make-video/SKILL.md`, `CLAUDE.md`, `README.md`, `docs/journal.md`
- Test: `tests/test_agent_files.py`, `tests/test_e2e.py`

**Interfaces:**
- Consumes: `tools.graphics --set --type drawing|map|chart|timeline`, `tools.drawing --sheets`, `tools.validate --stage visuals`.

- [ ] **Step 1: Написать падающие тесты**

В `test_agent_files.py`: `TOOLS["illustrator"] = "Read, Write, Bash"`; в `SKILL.md` есть `--format`, `illustrator`, `СТОП 4`, `tools.drawing`; в `scriptwriter.md` есть `formats/`. В `test_e2e.py`: запуск с форматом и `FakeProvider` проходит `script_merge`, `validate`, `graphics`, `tts`, `render` и даёт `final.mp4`, в сценах есть `drawing` и `map`; рисование подменяется заливкой, если нет Chrome.

- [ ] **Step 2: Убедиться, что тесты падают**

Run: `python3 -m pytest tests/test_agent_files.py tests/test_e2e.py -q`
Expected: новые тесты FAIL.

- [ ] **Step 3: Написать файлы**

- `illustrator.md`: `tools: Read, Write, Bash`, `model: sonnet`. Содержит список элементов и пример описания, правило эпохи, шутку вместе с текстом для `stickman-joke`, параметры `map`, `chart`, `timeline` из `visual-planner.md`, сохранение новых предметов в `assets/drawing/props/`, разбор листов до 3 кругов. Правит только свои сцены, `timeline.json` вручную не редактирует.
- `scriptwriter.md`: блок «Если передан формат».
- `qa-reviewer.md`: для запуска с форматом пункт 6 пропускается.
- `SKILL.md`: разбор `--format`, разделы 3 и 5 и СТОП 4 по описанию системы. В шапке написать, что остановок три, а с форматом четыре.
- `CLAUDE.md`: команды, структура, контракт, СТОП 4, строка в разделе про лицензии, что рисунки наши. `README.md` и `docs/journal.md`: как запускать, как отключить карты и графики (`graphics: false`), что изменилось.

- [ ] **Step 4: Убедиться, что всё зелёное**

Run: `python3 -m pytest -q`, затем `python3 -m tools.doctor`
Expected: тесты PASS, в проверке «Всё готово.»

- [ ] **Step 5: Commit**

```bash
git add .claude CLAUDE.md README.md docs tests
git commit -m "feat: агент illustrator и команда с форматом"
```
