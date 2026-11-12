# Рисованные кадры с героями и формат painted-story — план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** кадры, нарисованные FLUX.2 klein-4b по образцам героев канала (Cloudflare или локальный mflux), карточки цифр и формат `painted-story` в конвейере `/make-video`.

**Architecture:** рисованный кадр — вид `drawing` с полем `painting` вместо `background`. Новый `tools/paint.py` рисует картинки сцен и героев двумя движками и пишет `paint.json`; `tools.drawing` кладёт картинку под наш текст, остальная сборка не меняется. Герои канала — `tools/cast.py`, образцы предметов — `RUN/assets/refs/` через `tools.archive_search --ref`. Карточки цифр — новый рендерер `number` в `tools.graphics`.

**Tech Stack:** Python (совместимость с 3.9, см. `tests/test_py39_compat.py`), Pillow, matplotlib, PyYAML, ffmpeg, Cloudflare Workers AI, mflux 0.24 в отдельном `.venv-mflux` (Python 3.12), pytest.

**Spec:** `docs/superpowers/specs/2026-11-12-painted-frames-design.md`

## Global Constraints

- Модель `@cf/black-forest-labs/flux-2-klein-4b`; локальная `Runpod/FLUX.2-klein-4B-mflux-4bit`, `--base-model flux2-klein-4b`, `--steps 4`.
- Размер рисованного кадра 1024×576 (`paint.width`, `paint.height` в `config.yaml`).
- Образцов на кадр (`cast` + `refs`) не больше 4; порядок в запросе: сначала `cast`, потом `refs`.
- Образец героя — одна фигура в полный рост на нейтральном сером фоне.
- Лицензии образцов предметов: общественное достояние, CC0, CC BY (`tools.archive_search._allowed`).
- Коды `tools.paint`: 0 всё нарисовано, 2 ошибка настройки или сети, 3 кончилась норма Cloudflare (печатает «осталось N кадров»), 4 часть кадров не удалась на Mac (печатает список).
- Сеть: 3 попытки (`tools.common.retry`), норма (`QuotaError`) без повторов.
- Файлы пишутся через `.part` и переименование. Пути с кириллицей и пробелами — только списком аргументов `subprocess`, без shell.
- Платных API нет. `.env` не читать и не выводить: ключи только через `tools.backgrounds._key`.
- Тексты для пользователя и агентов по-русски, на «ты» в контенте.
- Стиль формата: `font: Golos Text ExtraBold`, `font_file: GolosTextExtraBold-Static.ttf`, `accent: B8862B`, `alarm: B03A2E`, `background: F3EEE3`, `text: 1B1712`, `muted: 8A7652`.

## Review Focus

- Прерванный запуск `tools.paint` (Ctrl+C, сон Mac) посреди кадра: ни битого `.jpg`, ни записи в `paint.json` о недорисованном кадре; повторный запуск дорисовывает только его и следующие (тест в задаче 5).
- Норма кончилась на середине: всё нарисованное до этого записано в `paint.json`, «осталось N» считает только недорисованные выбранные сцены (тест в задаче 5).
- Путь проекта с кириллицей и пробелом («Клод Код») в аргументах mflux (тест в задаче 6).
- Герой `pending`, нужный только сценам вне `--scenes`, не рисуется; нужный выбранным — рисуется раньше них (тест в задаче 5).
- Рисованный кадр без картинки при `tools.graphics --run`: понятная ошибка с командой `tools.paint`, а не падение Chrome на пустом фоне (тест в задаче 4).

---

### Task 1: запрос к Cloudflare с образцами

**Files:**
- Modify: `tools/backgrounds.py` (`_multipart`, `fetch_image`)
- Test: `tests/test_backgrounds.py`

**Interfaces:**
- Produces: `cloudflare_image(prompt: str, width: int, height: int, images: Sequence[Path] = (), opener=urllib.request.urlopen) -> bytes` — ответ модели из `config["background_model"]`, файлы уходят полями `input_image_0..3`; `QuotaError` при 429. `multipart(fields: dict, files: Sequence[tuple[str, Path]] = ()) -> tuple[bytes, str]`. `fetch_image(prompt)` вызывает `cloudflare_image(prompt, background_width, background_height)`.

- [ ] **Step 1: Тесты.** `test_multipart_carries_image_files`: `multipart({"prompt": "p"}, [("input_image_0", jpg)])` — тело содержит `name="input_image_0"; filename="` и байты файла, тип `multipart/form-data; boundary=`. `test_cloudflare_image_sends_images_in_order`: подменённый `opener` получает запрос, в теле `input_image_0` перед `input_image_1`, возвращается декодированный `result.image`. `test_cloudflare_quota_is_not_retried`: opener бросает `HTTPError` 429 один раз → `QuotaError`, вызовов 1. Ключи в тестах через `monkeypatch.setenv`.
- [ ] **Step 2:** `python3 -m pytest tests/test_backgrounds.py -v` — новые тесты FAIL (нет `cloudflare_image`).
- [ ] **Step 3:** Реализовать `multipart` и `cloudflare_image`; `fetch_image` через них; поведение фонов не меняется.
- [ ] **Step 4:** `python3 -m pytest tests/test_backgrounds.py -v` — PASS, старые тесты тоже.
- [ ] **Step 5:** `git commit -m "feat: запрос к Cloudflare с картинками-образцами"`

### Task 2: герои канала

**Files:**
- Create: `tools/cast.py`
- Test: `tests/test_cast.py`

**Interfaces:**
- Produces: `CAST_DIR = "cast"`; `load_cast(channel: str, root: Path = Path("channels")) -> dict[str, dict]` (пустой словарь без файла); `cast_image(channel, cid, root) -> Path` (`channels/<канал>/cast/<id>.jpg`); `add_cast(channel, cid, name, role, description, root) -> dict` — пишет запись `{name, role, description, created, pending: True}`, `role` из `("hero", "host")`, `cid` по `[a-z0-9_]+`, повтор `cid` — `ValueError`; `mark_drawn(channel, cid, engine: str, seed: int, root) -> None` — снимает `pending`, пишет `engine`, `seed`. Канал проверяется по `tools.channels.CHANNELS`.

- [ ] **Step 1: Тесты.** `test_add_cast_writes_pending_record` (yaml в UTF-8, имя «Женя» читается обратно); `test_add_cast_rejects_bad_id_role_and_duplicate` (три `ValueError`); `test_mark_drawn_clears_pending`; `test_load_cast_without_file_is_empty`; `test_unknown_channel_is_error`.
- [ ] **Step 2:** `python3 -m pytest tests/test_cast.py -v` — FAIL (нет модуля).
- [ ] **Step 3:** Реализовать `tools/cast.py` (yaml через `safe_dump(allow_unicode=True, sort_keys=True)`, запись через `.part`).
- [ ] **Step 4:** `python3 -m pytest tests/test_cast.py -v` — PASS.
- [ ] **Step 5:** `git commit -m "feat: библиотека героев канала"`

### Task 3: образцы предметов и авторы в attribution.txt

**Files:**
- Modify: `tools/archive_search.py` (`main`, новые `load_refs`, `write_ref`)
- Modify: `tools/licenses.py` (`attribution_lines`), `tools/metadata.py:60`
- Test: `tests/test_archive_search.py`, `tests/test_licenses.py`

**Interfaces:**
- Produces: `REFS_DIR = "assets/refs"`; `load_refs(run_dir: Path) -> dict[str, dict]` из `RUN/assets/refs/refs.json` (пустой без файла); `write_ref(run_dir, name, candidate: dict, path: Path) -> dict` — запись `{path, source, url, license, attribution, width, height}`, `path` относительно `RUN`. CLI: `--ref NAME` вместе с `--run` и `--pick`, без `--scene`; `--ref` и `--scene` вместе — ошибка argparse; `NAME` по `[a-z0-9_]+`; файл `RUN/assets/refs/NAME.<ext>`. `attribution_lines(tl, records, refs: dict | None = None)` добавляет строки образцов в том же виде, что архивные кадры, и тем же фильтром `_no_credit_needed`.

- [ ] **Step 1: Тесты.** `test_pick_ref_downloads_into_refs_and_records_license` (подменённый `search` и `download`, в `refs.json` лицензия кандидата); `test_ref_and_scene_together_is_error` (код 2 от argparse); `test_attribution_includes_cc_by_refs` и `test_attribution_skips_cc0_refs`.
- [ ] **Step 2:** `python3 -m pytest tests/test_archive_search.py tests/test_licenses.py -v` — новые FAIL.
- [ ] **Step 3:** Реализовать; `tools/metadata.py` передаёт `load_refs(run_dir)`.
- [ ] **Step 4:** те же тесты — PASS.
- [ ] **Step 5:** `git commit -m "feat: образцы предметов с записью о лицензии"`

### Task 4: описание кадра с painting в tools.drawing и tools.graphics

**Files:**
- Modify: `tools/drawing.py` (`compile_svg`, `render_drawing`, `check_spec`, `_used_files`)
- Modify: `tools/graphics.py` (`render_run`, ветка `drawing`)
- Test: `tests/test_drawing.py`, `tests/test_graphics.py`

**Interfaces:**
- Consumes: путь картинки `paint_path(run_dir, scene_id) -> Path` из задачи 5 — до неё определить в `tools/paint.py` только эту функцию: `RUN/assets/images/paint/<scene_id>.jpg`.
- Produces: `PAINT_ITEM_KINDS = ("bubble", "board", "prop", "svg")`; `MAX_PAINT_IMAGES = 4`; `compile_svg(spec, font, root=LIBRARY, picture: Path | None = None) -> str` и `render_drawing(spec, font, out, picture: Path | None = None) -> Path` — при `painting` картинка `picture` идёт вместо фона (как `.jpg`-фон в `_background`), без `picture` — `ValueError` с текстом `python3 -m tools.paint`. `check_spec` для `painting`: пустой `prompt`, `panels`, `background` вместе с `painting`, элемент не из `PAINT_ITEM_KINDS`, `len(cast) + len(refs) > 4` — ошибки. В `render_run` отпечаток кадра включает sha256 байтов картинки; нет файла — `RuntimeError("сцена 2-3: нет рисунка, запусти python3 -m tools.paint --run ...")`.

- [ ] **Step 1: Тесты.** `test_painting_spec_errors` (пять случаев выше, каждый своим `assert`); `test_painting_picture_replaces_background` (в SVG data-URI картинки, нет `backgrounds/plain`); `test_painting_without_picture_is_clear_error`; в `test_graphics.py`: `test_render_run_painted_drawing_redraws_when_picture_changes` (Chrome подменён, как в существующих тестах рисунков) и `test_render_run_painted_drawing_without_picture_names_tools_paint`.
- [ ] **Step 2:** `python3 -m pytest tests/test_drawing.py tests/test_graphics.py -v` — новые FAIL.
- [ ] **Step 3:** Реализовать.
- [ ] **Step 4:** те же тесты — PASS.
- [ ] **Step 5:** `git commit -m "feat: рисованный кадр как вид drawing"`

### Task 5: tools.paint — дорисовка запуска, герои, норма

**Files:**
- Create: `tools/paint.py`
- Modify: `config.yaml` (секция `paint`)
- Test: `tests/test_paint.py`

**Interfaces:**
- Consumes: `cloudflare_image` (задача 1), `load_cast`, `cast_image`, `mark_drawn` (задача 2), `load_refs` (задача 3), `paint_path` (задача 4).
- Produces:
  - `config.yaml`: `paint: {width: 1024, height: 576, mflux_bin: .venv-mflux/bin, local_model: Runpod/FLUX.2-klein-4B-mflux-4bit, steps: 4}`.
  - `STYLE` (текст из спецификации, раздел 3), `CAST_STYLE = "full body standing, single person, front view, plain light grey background"`.
  - `Engine = Callable[[str, list[Path], int, Path, dict], None]` — рисует `prompt` с образцами в `out` (jpg нужного размера).
  - `build_prompt(painting: dict, cast: dict) -> tuple[str, list[str]]` — полный запрос и ключи образцов (`cast:<id>`, `ref:<name>`) по порядку; описание героя подставляется как `image N (<name>): <description>`.
  - `scene_seed(scene_id: str) -> int` — `"2-7"` → `2007`; `painting.seed` важнее.
  - `paint_digest(prompt, image_paths: list[Path], seed, model) -> str`.
  - `paint_run(run_dir, engine: str, config, chapter: str | None = None, scenes: list[str] | None = None, engines: dict[str, Engine] = ENGINES, log=print) -> PaintReport`, где `PaintReport = {"drawn": list, "skipped": list, "failed": list, "left": int}`; при `QuotaError` бросает `QuotaLeft(left: int)`.
  - `paint.json` рядом с кадрами: по `scene_id` — `prompt`, `cast`, `refs`, `seed`, `model`, `engine`, `digest`, `date`; пишется после каждого кадра.

- [ ] **Step 1: Тесты** (движок-заглушка пишет картинку и запоминает вызовы):
  - `test_second_run_draws_nothing`;
  - `test_changed_prompt_redraws_only_that_scene`;
  - `test_switching_engine_does_not_redraw`;
  - `test_images_go_cast_then_refs` (порядок путей в вызове движка);
  - `test_pending_cast_drawn_before_its_scenes_and_marked` (`pending` снят, `engine` записан);
  - `test_pending_cast_of_unselected_scene_is_not_drawn` (`scenes=["1-1"]`);
  - `test_quota_reports_left_and_keeps_done` (заглушка бросает `QuotaError` на третьем кадре из пяти → `QuotaLeft.left == 3`, два кадра в `paint.json`);
  - `test_interrupted_frame_leaves_no_file_and_no_record` (заглушка пишет `.part` и бросает `KeyboardInterrupt` → нет `.jpg` и записи; повторный запуск рисует его);
  - `test_failed_local_frame_does_not_stop_others` (одна сцена бросает `PaintFailed` → `failed == ["1-2"]`, остальные нарисованы).
- [ ] **Step 2:** `python3 -m pytest tests/test_paint.py -v` — FAIL.
- [ ] **Step 3:** Реализовать `paint_run`; движок `cloudflare` — через `cloudflare_image` с `retry(..., no_retry=(QuotaError,))`, ответ приводится к `paint.width×height` через Pillow. Кадры выбираются по `timeline.json` (сцены с `visual.type == "drawing"` и `spec.painting`).
- [ ] **Step 4:** `python3 -m pytest tests/test_paint.py -v` — PASS.
- [ ] **Step 5:** `git commit -m "feat: tools.paint рисует кадры и героев с продолжением с места"`

### Task 6: локальный движок mflux и командная строка tools.paint

**Files:**
- Modify: `tools/paint.py` (`mflux_cmd`, `local_engine`, `main`)
- Test: `tests/test_paint.py`

**Interfaces:**
- Produces: `mflux_cmd(prompt, images: list[Path], seed, out: Path, config) -> list[str]` — без образцов `<mflux_bin>/mflux-generate-flux2`, с образцами `mflux-generate-flux2-edit --image-paths p1 p2 ...`; всегда `--model <local_model> --base-model flux2-klein-4b --width 1024 --height 576 --steps 4 --seed N --prompt ... --output <out.png>`. `local_engine` запускает через `subprocess.run(list, check=True)`, PNG → jpg; ненулевой код или нет файла → `PaintFailed`. CLI:
  - `--run RUN --engine cloudflare|local [--chapter N | --scenes 2-3,2-7]` → коды из Global Constraints, ход в stdout: `кадр 12/58, 2-7, 141 с`;
  - `--channel C --cast-new ID --name ... --role hero|host --description ...` → код 0, печатает путь будущего образца;
  - `--channel C --cast-redraw ID --run RUN --engine ...` (вместо `--force` спецификации: перерисовать героя и кадры этого запуска с ним) — снимает отметку и удаляет записи его сцен из `paint.json`, затем обычный `paint_run`.
- [ ] **Step 1: Тесты.** `test_mflux_cmd_with_refs_uses_edit_and_keeps_cyrillic_paths` (путь `tmp_path / "Клод Код" / "a.jpg"` лежит в списке одним элементом); `test_mflux_cmd_without_refs_uses_generate`; `test_local_engine_nonzero_exit_is_paint_failed` (подмена `subprocess.run`); `test_main_exit_codes` (0, 3 с текстом «осталось 3 кадров», 4 со списком сцен, 2 без ключа Cloudflare); `test_cast_new_cli_adds_pending`; `test_cast_redraw_marks_scenes_for_repaint`.
- [ ] **Step 2:** `python3 -m pytest tests/test_paint.py -v` — новые FAIL.
- [ ] **Step 3:** Реализовать.
- [ ] **Step 4:** `python3 -m pytest tests/test_paint.py -v` — PASS.
- [ ] **Step 5:** `git commit -m "feat: локальный mflux и командная строка tools.paint"`

### Task 7: карточки цифр

**Files:**
- Modify: `tools/graphics.py` (`render_number`, `RENDERERS`, `--type`)
- Test: `tests/test_graphics.py`

**Interfaces:**
- Produces: `render_number(spec: dict, style: dict, sec: float, out: Path) -> Path`, `RENDERERS["number"]`. Виды `single` (`label`, `value`, `note`), `change` (`label`, `from`, `to`, `note`), `pair` (`label`, `left: [число, подпись]`, `right: [...]`); `alarm: true` → цвет `style["alarm"]` (по умолчанию `B03A2E`, если в стиле нет). Источник внизу из `spec["source_label"]`, если есть. Анимация через `_animate`: первая секунда — прозрачность 0→1 и подъём на 20 px; во `change` второе число с задержкой 0,5 с. Размер шрифта цифры уменьшается, пока ширина текста больше 0,86 ширины кадра. Неизвестный вид или нет поля — `ValueError`.
- [ ] **Step 1: Тесты.** `test_number_kinds_render` (три вида, у каждого выходной mp4 нужной длины, через существующий помощник проверки клипа); `test_number_alarm_uses_alarm_color` (цвет пикселя крупной цифры на последнем кадре близок к `B03A2E`); `test_long_number_fits_frame` (`value` из 30 символов: крайние столбцы кадра одного цвета с фоном); `test_unknown_number_kind_is_error`.
- [ ] **Step 2:** `python3 -m pytest tests/test_graphics.py -k number -v` — FAIL.
- [ ] **Step 3:** Реализовать.
- [ ] **Step 4:** `python3 -m pytest tests/test_graphics.py -v` — PASS.
- [ ] **Step 5:** `git commit -m "feat: карточки цифр"`

### Task 8: формат painted-story и проверки

**Files:**
- Modify: `config.yaml` (`formats.painted-story`), `tools/validate.py` (`allowed_visuals`, `GENERATED_TYPES`, `SOURCED_TYPES`, `_drawings`, `validate`, `main`), `tools/doctor.py` (`run_checks`, новая `check_mflux`)
- Create: `formats/painted-story.md`
- Test: `tests/test_validate.py`, `tests/test_doctor.py`, `tests/test_agent_files.py`

**Interfaces:**
- Consumes: `load_cast` (задача 2), `load_refs` (задача 3).
- Produces: формат из спецификации, раздел 6 (`max_scene_sec: 10`, `pause_sec: 0.25`, `graphics: true`, `painting: true`, `style` из Global Constraints). `allowed_visuals(config)` с `painting: true` добавляет `"number"`. `validate(tl, stage, ..., run_dir: Path | None = None)`: для кадров с `painting` — неизвестный герой канала и образец без записи в `refs.json` или с лицензией вне `_allowed` — ошибки `scene <id>: ...`; `main` передаёт `run_dir`. `check_mflux(config) -> Check` — есть `<mflux_bin>/mflux-generate-flux2-edit` и папка модели в кэше Hugging Face; вызывается в `run_checks`, когда у формата `painting: true`. `formats/painted-story.md` — правила текста из спецификации, раздел 6, в манере `formats/stickman-joke.md`.
- [ ] **Step 1: Тесты.** `test_number_allowed_only_with_painting`; `test_painting_unknown_cast_is_error`; `test_painting_ref_without_license_is_error`; `test_painting_ref_with_cc_by_sa_is_error`; `test_doctor_painted_story_checks_mflux` (подменённый путь без файла → ❌ с подсказкой `uv venv -p 3.12 .venv-mflux`); формат добавлен в параметры `test_agent_files.py` для `formats/*.md`.
- [ ] **Step 2:** `python3 -m pytest tests/test_validate.py tests/test_doctor.py tests/test_agent_files.py -v` — новые FAIL.
- [ ] **Step 3:** Реализовать.
- [ ] **Step 4:** те же тесты — PASS; `python3 -m pytest` — весь набор PASS.
- [ ] **Step 5:** `git commit -m "feat: формат painted-story"`

### Task 9: лист героев канала

**Files:**
- Modify: `tools/drawing.py` (`make_cast_sheet`, `main`)
- Test: `tests/test_drawing.py`

**Interfaces:**
- Produces: `make_cast_sheet(channel: str, ids: list[str] | None = None, out_dir: Path, root: Path = Path("channels")) -> Path` — `cast_<канал>.jpg`, образцы в ряд с подписью «имя (id, роль)»; без `ids` — все. CLI: `python3 -m tools.drawing --cast business [--ids zhenya,kostya] --run RUN` кладёт лист в `RUN/assets/graphics/sheets/`.
- [ ] **Step 1: Тест** `test_cast_sheet_has_every_member` (две заглушки-картинки → один jpg, ширина растёт с числом героев).
- [ ] **Step 2:** `python3 -m pytest tests/test_drawing.py -k cast -v` — FAIL.
- [ ] **Step 3:** Реализовать.
- [ ] **Step 4:** тот же тест — PASS.
- [ ] **Step 5:** `git commit -m "feat: лист героев канала"`

### Task 10: агенты, команда make-video, CLAUDE.md

**Files:**
- Modify: `.claude/agents/illustrator.md`, `.claude/skills/make-video/SKILL.md`, `.claude/agents/metadata-writer.md`, `.claude/agents/scriptwriter.md` (если там перечислены форматы), `CLAUDE.md`
- Test: `tests/test_agent_files.py`

**Interfaces:**
- Consumes: команды задач 3, 5–9.
- Содержание:
  - `illustrator.md`: раздел «Рисованные кадры»: поле `painting` (пример из спецификации, раздел 3), герои упоминаются как «the man from image 1», один герой — один образец, не больше двух образцов без нужды, текст только через `board`/`bubble`, пустые вывески; новые герои через `tools.paint --cast-new`; образцы предметов через `tools.archive_search --ref`; карточки `number` через `tools.graphics --set ... --type number --data-source`. Два прохода: описания главы; после рисования — листы и правки, перерисовка до 3 сцен через `tools.paint --scenes` с переданным движком. Агент не запускает `tools.paint` на всю главу.
  - `make-video/SKILL.md`: `painted-story` в списке форматов и в описании навыка; раздел 5 для формата с `painting`: проход 1 иллюстратора по главам → вопрос пользователю о движке → `tools.paint --run` в фоне → коды 3 и 4 по таблице спецификации → проход 2 иллюстратора → лист героев `tools.drawing --cast` на СТОПе 4.
  - `metadata-writer.md`: для `painted-story` блок «Важно» о собирательных героях.
  - `CLAUDE.md`: команда `tools.paint`, `painted-story` в `/make-video`, `channels/<канал>/cast/` и `RUN/assets/{refs,images/paint}` в структуре.
- [ ] **Step 1: Тесты** в `test_agent_files.py`: `test_skill_knows_painted_story` (в SKILL.md есть `painted-story`, `tools.paint`, `--engine`); `test_illustrator_knows_painting` (`painting`, `--cast-new`, `--ref`, `number`); `test_metadata_writer_mentions_composite_heroes`.
- [ ] **Step 2:** `python3 -m pytest tests/test_agent_files.py -v` — FAIL.
- [ ] **Step 3:** Править файлы.
- [ ] **Step 4:** `python3 -m pytest` — весь набор PASS.
- [ ] **Step 5:** `git commit -m "docs: агенты и make-video знают painted-story"`

### Task 11: установка mflux и живая проверка

**Files:**
- Modify: `.gitignore` (`.venv-mflux/`), `docs/journal.md`

- [ ] **Step 1:** `uv venv -p 3.12 .venv-mflux && VIRTUAL_ENV=.venv-mflux uv pip install mflux==0.24.0`; модель уже в `~/.cache/huggingface`.
- [ ] **Step 2:** `python3 -m tools.doctor --format painted-story` — все ✅.
- [ ] **Step 3:** Тестовый запуск в `runs/business/2026-11-12-проба-рисовки`: один герой через `--cast-new`, три сцены с `painting` (одна с образцом Haval из `archive_search --ref`, CC0), одна карточка `number`. `tools.paint --engine local`, затем `--engine cloudflare` на копии с другим `seed`. `tools.graphics --run`, `tools.drawing --sheets`. Посмотреть лист глазами.
- [ ] **Step 4:** Записать в `docs/journal.md`: время кадра на Mac, сколько нейронов ушло на кадр Cloudflare (разница в дневной норме), что видно на листе.
- [ ] **Step 5:** `git commit -m "chore: mflux для рисованных кадров, замеры в журнале"` (только свои файлы, пробная папка запуска не коммитится).
