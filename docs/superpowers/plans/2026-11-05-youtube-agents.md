# youtube-agents: план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Отдельный проект, где команда `/make-video` делает 20-минутный горизонтальный ролик для одного из трёх каналов и материалы для ручной публикации на YouTube.

**Architecture:** Копия инструментов `smm-agents`, переведённая со списка `scenes` на `chapters[].scenes`. Новая сборка собирает видео и голос по главам, склеивает их и сводит музыку одним проходом. Карты, графики и заставки рисуются локально через `matplotlib` и `ffmpeg`.

**Tech Stack:** Python, ffmpeg-full (libass), edge-tts, matplotlib, PyYAML, pytest, агенты и скиллы Claude Code.

**Spec:** `docs/superpowers/specs/2026-11-05-youtube-agents-design.md`

## Global Constraints

- Папка: `/Users/Nick/Desktop/Клод Код/youtube-agents`. В `smm-agents` ничего не менять, файлы только копировать.
- Видео 1920×1080, 30 fps, H.264/AAC. `target_sec: 1200`, допуск ±15% (1020–1380 с).
- Голос `ru-RU-DmitryNeural`, только `ru`. Голос -14 LUFS, музыка на 12 дБ тише, смена треков 3 с.
- Сцена не длиннее 15 с. Заставка главы 3 с. Для `target_sec >= 600` глав 6–10, иначе минимум 3.
- Обложка 1280×720.
- Wikimedia: только общественное достояние, CC0, CC BY. CC BY-SA исключён.
- Материал без лицензии и повтор материала блокируют сборку.
- Значение ключа из `.env` не читать и не выводить. Правила из `smm-agents/CLAUDE.md` о `.env` сохраняются.
- Сетевые запросы к Wikimedia идут с заголовком `User-Agent: youtube-agents/0.1`, без личных данных.
- Код совместим с Python 3.9: `from __future__ import annotations`, тест `test_py39_compat`.
- Пути в кавычках, кириллица и пробелы поддерживаются. Запуск тестов и сборки: `zsh -lc` с активным `.venv`, иначе нет полного ffmpeg.
- Публикации нет. Рабочие файлы не удалять без подтверждения пользователя.

## Review Focus

1. Путь запуска с кириллицей, пробелом, запятой и апострофом: склейка и субтитры работают (тест в задаче 5).
2. Правка главы 2 после сборки: пересобирается только она, но `final.mp4`, субтитры и таймкоды соответствуют новым длительностям (тесты в задачах 5 и 7).
3. Сборка прервана посреди главы: неполный файл не считается готовым (тест в задаче 5).
4. Вертикальный или низкий клип: не попадает в 16:9 растянутым (тесты в задачах 2 и 3).
5. Ролик без музыки, трек короче своего участка, первый трек не с главы 1: понятное поведение, а не падение ffmpeg (тесты в задачах 2 и 6).

---

### Task 1: Новый проект и перенос кода

**Files:**
- Create: `.gitignore`, `.env.example`, `.env`, `pytest.ini`, `requirements.txt`, `config.yaml`, `.claude/settings.json`, `tools/*`, `tests/*`, `fixtures/*`, `assets/music/LICENSES.md`
- Test: существующие тесты из копии

**Interfaces:**
- Produces: рабочая копия, на которой задачи 2–9 меняют код.

- [ ] **Step 1:** `git init` в `youtube-agents`, ветка `main`. Закоммитить `docs/` первым коммитом.
- [ ] **Step 2:** Скопировать из `smm-agents` файлы `.gitignore`, `.env.example`, `pytest.ini`, `requirements.txt`, `.claude/settings.json`, `config.yaml`, папки `tools/`, `tests/`, `fixtures/`. Создать `assets/music/LICENSES.md` с шапкой таблицы из `smm-agents`. Скопировать `.env` командой `cp`, не открывая его.
- [ ] **Step 3:** Добавить в `requirements.txt` строку `matplotlib>=3.8`. Создать `.venv`, установить зависимости.

Run: `python3 -c "import matplotlib; print(matplotlib.__version__)"`
Expected: версия. `.venv` в `smm-agents` работает на Python 3.15: если для него нет готового `matplotlib`, остановиться и сообщить пользователю.

- [ ] **Step 4:** Запустить `python3 -m pytest`.

Expected: PASS, как в `smm-agents`.

- [ ] **Step 5:** Commit `chore: перенос инструментов из smm-agents`.

### Task 2: Модель глав, каналы и проверки

**Files:**
- Modify: `tools/common.py`, `tools/validate.py`, `tools/licenses.py`, `config.yaml`
- Create: `tools/channels.py`, `channels/{science,history,business}/{brand.md,style.yaml}`
- Test: `tests/test_common.py`, `tests/test_validate.py`, `tests/test_licenses.py`, `tests/test_channels.py`

**Interfaces:**
- Produces:
  - `tools.common.iter_scenes(tl: dict) -> list[dict]`: сцены всех глав по порядку, те же объекты.
  - `tools.common.find_scene(tl: dict, scene_id: str) -> dict`, при отсутствии `RuntimeError` со списком id.
  - `tools.channels.load_style(channel: str, root: Path = Path("channels")) -> dict`: ключи `font`, `font_file`, `accent`, `background`, `text`, `muted`; `ValueError` при неизвестном канале.
  - `tools.channels.CHANNELS = ("science", "history", "business")`.
  - `tools.validate.validate(tl, stage, durations=None, licenses=None, config=None, sources="")`, этапы `script`, `visuals`, `tts`, `render`.
  - `tools.validate.duration_limits(tl: dict, config: dict) -> tuple[float, float]`.
  - `tools.licenses.check_music(tl, records)` и `attribution_lines(tl, records)` работают со списком `tl["music"]`; `attribution_lines` добавляет `visual.attribution` сцен.

В `config.yaml`: `width: 1920`, `height: 1080`, `target_sec: 1200`, `duration_tolerance: 0.15`, `max_scene_sec: 15`, `card_sec: 3`, `graphic_sec: 16`, `music_crossfade_sec: 3`, `on_screen_sec: 4`, `on_screen_size_px: 72`, `min_free_gb: 10`. Удалить `subtitle_highlight`, `hook_*`, `subtitle_margin_bottom_px`, `max_duration_sec`.

`style.yaml`: `science` — Exo 2 ExtraBold, `Exo2ExtraBold-Static.ttf`; `history` — Oswald Bold, `OswaldBold-Static.ttf`; `business` — Golos Text ExtraBold, `GolosTextExtraBold-Static.ttf`. Цвета разные у каналов. `brand.md` заполняется по разделу 9 документа.

- [ ] **Step 1: Write the failing tests**

```python
def test_iter_scenes_keeps_chapter_order(): ...      # ids == ["1-1", "1-2", "2-1"]
def test_limits_for_20_minutes(): assert duration_limits({"target_sec": 1200}, cfg) == (1020, 1380)
def test_script_rejects_scene_over_15_sec(): ...     # 50 слов -> ошибка с "1-1"
def test_script_chapter_count_long_needs_6_to_10(): ...
def test_script_chapter_count_short_needs_3(): ...
def test_script_rejects_duplicate_scene_id(): ...
def test_script_rejects_unknown_visual_type(): ...   # "gif"
def test_visuals_requires_license_for_stock_and_archive(): ...
def test_visuals_rejects_repeated_url(): ...         # оба id в ошибке
def test_visuals_rejects_repeated_path(): ...
def test_visuals_chart_needs_data_source_from_sources(): ...  # ссылка есть в sources
def test_visuals_rejects_portrait_clip(): ...        # width < height
def test_render_music_first_track_must_start_at_chapter_1(): ...
def test_music_empty_list_is_valid(): assert check_music({"music": []}, {}) == []
def test_every_music_track_needs_license(): ...
def test_attribution_has_music_and_visuals_without_duplicates(): ...
def test_load_style_unknown_channel(): ...           # ValueError
def test_three_channels_have_brand_and_style(): ...
```

- [ ] **Step 2:** Run `python3 -m pytest tests/test_common.py tests/test_validate.py tests/test_licenses.py tests/test_channels.py -v`. Expected: FAIL.
- [ ] **Step 3:** Реализовать перечисленные интерфейсы. Типы графики без лицензии из файла: `map`, `chart`, `timeline`, для них `source: generated`. В `visual` стока и архива обязательны `path`, `source`, `url`, `license`, `width`, `height`.
- [ ] **Step 4:** Удалить тесты вертикального формата, которых больше нет. Run `python3 -m pytest tests/test_common.py tests/test_validate.py tests/test_licenses.py tests/test_channels.py -v`. Expected: PASS.
- [ ] **Step 5:** Commit `feat: модель глав, каналы и проверки`.

### Task 3: Поиск стока, архива и музыки

**Files:**
- Modify: `tools/stock_search.py`, `tools/music_search.py`
- Create: `tools/archive_search.py`, `fixtures/commons_sample.json`
- Test: `tests/test_stock_search.py`, `tests/test_music_search.py`, `tests/test_archive_search.py`

**Interfaces:**
- Consumes: `find_scene`, `iter_scenes`.
- Produces:
  - `tools.stock_search.write_clip(run_dir, scene_id: str, cand, path) -> dict` заполняет `visual`, сохраняя `type` и `query`.
  - `tools.stock_search.used_urls(tl: dict) -> set[str]`; CLI с `--run` исключает эти кандидаты.
  - CLI `--scene` принимает строку `1-1`.
  - `tools.archive_search.parse_commons(response: dict, min_width: int = 1280) -> list[dict]`, поля как у `Candidate`.
  - CLI `python3 -m tools.archive_search "<query>" --limit N [--pick ID --run RUN --scene 1-1]` скачивает в `assets/images/`.
  - `tools.music_search.write_music(run_dir, path, from_chapter: int)`: добавляет трек в список или заменяет трек той же главы; CLI `--from-chapter N`, по умолчанию 1.

- [ ] **Step 1: Write the failing tests**

```python
def test_pixabay_picks_lightest_file_at_least_1080_high(): ...
def test_pixabay_drops_portrait_clips(): ...
def test_pixabay_drops_clips_below_1280_wide(): ...
def test_write_clip_keeps_type_and_query(): ...
def test_used_urls_excluded_from_candidates(): ...
def test_commons_keeps_pd_cc0_ccby(): ...
def test_commons_drops_ccbysa_and_unknown_license(): ...
def test_commons_keeps_author_and_strips_html(): ...
def test_commons_drops_small_and_non_image(): ...
def test_commons_retries_network_error_then_fails(): ...
def test_write_music_replaces_same_chapter(): ...
def test_write_music_sorts_by_chapter(): ...
```

- [ ] **Step 2:** Run `python3 -m pytest tests/test_stock_search.py tests/test_music_search.py tests/test_archive_search.py -v`. Expected: FAIL.
- [ ] **Step 3:** Реализовать. Commons: `action=query&generator=search&gsrnamespace=6&prop=imageinfo&iiprop=url|size|mime|extmetadata&format=json`, лицензия из `LicenseShortName`, автор из `Artist` без HTML. `TARGET_HEIGHT = 1080`. Запросы через `retry` и `default_fetch`.
- [ ] **Step 4:** Run те же тесты. Expected: PASS.
- [ ] **Step 5:** Commit `feat: поиск горизонтальных кадров, архива и нескольких треков`.

### Task 4: Озвучка, тайминги и субтитры

**Files:**
- Modify: `tools/tts.py`, `tools/timing.py`
- Test: `tests/test_tts.py`, `tests/test_timing.py`

**Interfaces:**
- Consumes: `iter_scenes`, `render.card_sec`, `render.fps`, `pause_sec`.
- Produces:
  - `tools.timing.frame_sec(sec: float, fps: int) -> float`: округление вверх до целого кадра.
  - `tools.timing.compute_timings(tl: dict, pause_sec: float, card_sec: float, fps: int) -> dict`: копия с `chapters[].start`, `chapters[].end` и `scenes[].start`, `end` от начала ролика.
  - `tools.timing.scene_segments(chapter: dict, pause_sec: float, fps: int) -> list[float]`: кадрово-точные длины сцен.
  - `tools.timing.build_srt(tl: dict) -> str`.
  - `tools.tts.synthesize_scenes(run_dir, provider, config)` работает с главами, файл `assets/voice/scene_<id>.mp3`.

- [ ] **Step 1: Write the failing tests**

```python
def test_frame_sec_rounds_up_to_frame(): assert frame_sec(1.01, 30) == pytest.approx(31 / 30)
def test_second_chapter_starts_after_first_and_card(): ...
def test_first_scene_starts_after_card(): assert first["start"] == 3
def test_total_has_no_drift_over_150_scenes(): ...   # конец равен сумме кадровых длин
def test_srt_shifted_by_cards(): ...
def test_srt_shows_digits_and_no_dots(): ...
def test_edit_one_scene_resynthesizes_only_it(): ...
def test_tts_failure_writes_failed_status(): ...
```

- [ ] **Step 2:** Run `python3 -m pytest tests/test_timing.py tests/test_tts.py -v`. Expected: FAIL.
- [ ] **Step 3:** Реализовать. `pick_voice` читает `voices.ru`, поле `lang` в `timeline.json` не используется.
- [ ] **Step 4:** Run те же тесты. Expected: PASS.
- [ ] **Step 5:** Commit `feat: тайминги глав без накопления ошибки`.

### Task 5: Сборка глав и склейка

**Files:**
- Rewrite: `tools/render.py`
- Test: `tests/test_render.py`, `tests/helpers.py`

**Interfaces:**
- Consumes: `scene_segments`, `iter_scenes`, `load_style`, `validate`.
- Produces:
  - `tools.render.chapter_fingerprint(chapter: dict, run_dir: Path, config: dict, style: dict) -> str`.
  - `tools.render.render_chapter(chapter, run_dir, config, style) -> Path`: пишет `chapters/<NN>.mp4` и `chapters/<NN>.wav`, отпечаток в `chapters/<NN>.hash`.
  - `tools.render.concat_file_line(path: Path) -> str`.
  - `tools.render.render(run_dir, config, licenses_path=DEFAULT_LICENSES) -> Path` и CLI `--run`, как в `smm-agents`.
  - `tools.render.build_chapter_ass(chapter: dict, config: dict, style: dict) -> str`: текст `on_screen`.

Сборка главы: заставка `assets/graphics/card_<id>.mp4`, затем сцены с `xfade`. Заставки создаёт задача 6, в тестах этой задачи их заменяет `make_clip`. Лёгкое движение камеры (`_zoom_filter`) только для `archive`; изображение подаётся с `-loop 1`. Сток и графика без `zoompan`, это ускоряет сборку. Голос главы: тишина `card_sec`, затем реплики, длина ровно равна длине видео. Файл пишется во временное имя и переименовывается только после успеха, `.hash` пишется последним. В этой задаче `render()` соединяет склеенное видео со склеенным голосом; задача 6 заменит это сведением с музыкой.

- [ ] **Step 1: Write the failing tests**

```python
def test_fingerprint_changes_with_scene_text_or_audio(): ...
def test_fingerprint_same_when_other_chapter_changes(): ...
def test_chapter_video_and_voice_same_length(): ...   # разница < 0.05 с
def test_rerender_skips_unchanged_chapter(): ...      # mtime не меняется
def test_edit_chapter_2_rerenders_only_it(): ...
def test_interrupted_chapter_is_not_reused(): ...     # .mp4 без .hash собирается заново
def test_failed_ffmpeg_keeps_previous_chapter_and_sets_failed(): ...
def test_path_with_cyrillic_space_comma_apostrophe(): ...
def test_concat_line_escapes_apostrophe(): ...
def test_missing_license_blocks_render(): ...
def test_repeated_clip_blocks_render(): ...
def test_image_scene_has_motion_stock_does_not(): ...
def test_on_screen_uses_channel_font_and_sec(): ...
```

- [ ] **Step 2:** Run `python3 -m pytest tests/test_render.py -v`. Expected: FAIL.
- [ ] **Step 3:** Реализовать. Перед сборкой вызвать `validate` этапов `visuals` и `render`, при ошибках `write_status` с `failed`. Склейка видео: `ffmpeg -f concat -safe 0 -i list.txt -c copy`.
- [ ] **Step 4:** Run те же тесты. Expected: PASS.
- [ ] **Step 5:** Commit `feat: сборка по главам`.

### Task 6: Звук, графика и заставки

**Files:**
- Create: `tools/audio_mix.py`, `tools/graphics.py`, `tools/geo.py`
- Modify: `tools/render.py`
- Test: `tests/test_audio_mix.py`, `tests/test_graphics.py`, `tests/test_geo.py`

**Interfaces:**
- Consumes: `render_chapter`, `load_style`, `chapters[].start`.
- Produces:
  - `tools.audio_mix.music_plan(tl: dict, total_sec: float, crossfade: float) -> list[dict]`: `file`, `start`, `end`.
  - `tools.audio_mix.mix_audio(voice_wav: Path, tl: dict, total_sec: float, config: dict, out: Path) -> Path`.
  - `tools.graphics.render_card(title: str, number: int, style: dict, sec: float, out: Path) -> Path`.
  - `tools.graphics.render_chart(spec: dict, style: dict, sec: float, out: Path) -> Path`; `spec`: `kind` (`line`/`bar`), `title`, `x`, `y`, `unit`.
  - `tools.graphics.render_timeline(spec, style, sec, out)`; `spec`: `title`, `events[{year,label}]`.
  - `tools.graphics.render_map(spec, style, sec, out)`; `spec`: `title`, `highlight[]`, `route[[lon,lat]]`.
  - `tools.graphics.render_run(run_dir, config) -> list[Path]` и CLI `python3 -m tools.graphics --run RUN`: рисует все заставки и графику сцен, пропускает готовое с тем же `spec`, записывает `visual.path`.
  - `tools.geo.load_countries(path: Path = GEO_FILE) -> dict[str, list]`; `python3 -m tools.geo --download`.

Анимация занимает 3 с, остальное удерживается через `tpad`, поэтому файлы длиной `graphic_sec` рисуются быстро. Кадры передаются в `ffmpeg` по stdin как `rawvideo`. Шрифт: `font_manager.fontManager.addfont` из `~/Library/Fonts/<font_file>`, отсутствие файла даёт понятную ошибку. Источник карт: `https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_50m_admin_0_countries.geojson` в `assets/geo/`, поле имени `NAME`. В `render()` склеить `chapters/*.wav`, вызвать `mix_audio`, соединить с видео через `-c:v copy`, записать `final.mp4` с `+faststart`.

- [ ] **Step 1: Write the failing tests**

```python
def test_music_plan_splits_by_chapter_starts(): ...
def test_music_plan_overlaps_by_crossfade(): ...
def test_music_plan_empty_without_music(): assert music_plan({"music": []}, 100, 3) == []
def test_mix_without_music_has_voice_at_minus_14(): ...
def test_short_track_loops_to_its_end(): ...
def test_music_12_db_below_voice(): ...
def test_card_is_1920x1080_exact_sec(): ...
def test_chart_clip_exact_sec(): ...
def test_chart_rejects_different_x_y_length(): ...
def test_timeline_clip_exact_sec(): ...
def test_map_unknown_country_lists_name(): ...
def test_map_with_route_renders(): ...
def test_cyrillic_title_uses_channel_font(): ...
def test_missing_font_file_clear_error(): ...
def test_render_run_skips_unchanged_spec(): ...
def test_final_av_difference_under_01_sec(): ...
```

- [ ] **Step 2:** Run `python3 -m pytest tests/test_audio_mix.py tests/test_graphics.py tests/test_geo.py -v`. Expected: FAIL.
- [ ] **Step 3:** Реализовать. Для карт в тестах использовать маленький GeoJSON в `fixtures/`.
- [ ] **Step 4:** Run те же тесты и `python3 -m tools.geo --download`. Expected: PASS, файл в `assets/geo/`.
- [ ] **Step 5:** Commit `feat: звук, карты, графики и заставки`.

### Task 7: Обложка, таймкоды, проверка установки

**Files:**
- Modify: `tools/cover.py`, `tools/doctor.py`, `tools/validate.py`
- Create: `tools/metadata.py`
- Test: `tests/test_cover.py`, `tests/test_metadata.py`, `tests/test_doctor.py`

**Interfaces:**
- Consumes: `load_style`, `attribution_lines`, `clip_duration`, `chapters/<NN>.mp4`.
- Produces:
  - `tools.metadata.chapter_marks(run_dir: Path) -> list[tuple[float, str]]`: по реальным файлам глав.
  - `tools.metadata.format_mark(sec: float) -> str`: `0:00`, `12:05`, `1:02:03`.
  - `tools.metadata.check_marks(marks) -> list[str]`.
  - `tools.metadata.write_metadata_inputs(run_dir: Path, licenses_path) -> None`: пишет `youtube/chapters.txt`, `attribution.txt`.
  - `tools.cover.make_cover(run_dir, config, title, scene_id: str | None = None, at_sec=2.0, out=None) -> Path`: 1280×720, стиль канала, первая сцена `stock` или `archive` по умолчанию.
  - `tools.doctor`: проверки `matplotlib`, файла Natural Earth, файлов каналов и шрифтов, свободного места не меньше `min_free_gb`.
  - `tools.validate.check_final` проверяет размер, fps, звук, границы длины и разницу звука и видео менее 0,1 с.

- [ ] **Step 1: Write the failing tests**

```python
def test_marks_use_real_chapter_files(): ...
def test_first_mark_is_zero(): assert format_mark(0) == "0:00"
def test_format_over_hour(): assert format_mark(3723) == "1:02:03"
def test_check_needs_three_marks(): ...
def test_check_rejects_chapter_under_10_sec(): ...
def test_marks_update_after_chapter_edit(): ...
def test_cover_size_1280x720(): ...
def test_cover_works_with_archive_image(): ...
def test_cover_requires_title(): ...
def test_doctor_reports_low_disk(): ...
def test_doctor_reports_missing_geo_and_font(): ...
def test_final_rejects_short_video(): ...
```

- [ ] **Step 2:** Run `python3 -m pytest tests/test_metadata.py tests/test_cover.py tests/test_doctor.py -v`. Expected: FAIL.
- [ ] **Step 3:** Реализовать.
- [ ] **Step 4:** Run те же тесты, затем весь `python3 -m pytest`. Expected: PASS.
- [ ] **Step 5:** Commit `feat: обложка, таймкоды и проверка установки`.

### Task 8: Агенты, команда и документация

**Files:**
- Create: `.claude/agents/{topic-scout,outline-writer,scriptwriter,fact-checker,visual-planner,metadata-writer,qa-reviewer}.md`, `.claude/skills/make-video/SKILL.md`, `CLAUDE.md`, `README.md`, `docs/journal.md`
- Test: `tests/test_agent_files.py`, `tests/test_e2e.py`

**Interfaces:**
- Consumes: все инструменты. `validate --stage topics|script|visuals|tts|render [--final]`, `tools.archive_search`, `tools.graphics`, `tools.metadata`.
- Produces: `/make-video --channel <канал> [--target-sec N] <задача>`.

Основа агентов: файлы `smm-agents`. Новые правила: `outline-writer` пишет `outline.md`; `scriptwriter` даёт авторскую подачу, факты без нумерации, в `visual` сцены пишет `type` и `query`, при правках меняет только указанные главы; `fact-checker` пишет `sources.md`, неподтверждённое помечает `НЕ ПОДТВЕРЖДЕНО`; `visual-planner` выбирает тип кадра, не повторяет кадры и использует разные типы; `metadata-writer` читает `youtube/chapters.txt` и `attribution.txt`, пишет `youtube/metadata.md`. `SKILL.md` повторяет этапы раздела 5 документа, три остановки со статусом `waiting_human`, папку `runs/<канал>/<дата>-<слаг>`, выбор 2–4 треков.

- [ ] **Step 1: Write the failing tests**

```python
def test_seven_agents_exist_with_sonnet(): ...
def test_skill_has_three_stops(): ...
def test_skill_mentions_every_tool_command(): ...
def test_no_vertical_or_reel_leftovers_in_agents(): ...
def test_full_local_pipeline_three_chapters(tmp_path): ...  # FakeProvider, make_clip, render, check_final, metadata
```

- [ ] **Step 2:** Run `python3 -m pytest tests/test_agent_files.py tests/test_e2e.py -v`. Expected: FAIL.
- [ ] **Step 3:** Написать файлы. `README.md` простым языком для пользователя без опыта разработки, с точными командами.
- [ ] **Step 4:** Run весь `python3 -m pytest`. Expected: PASS.
- [ ] **Step 5:** Commit `feat: агенты и команда /make-video`.

### Task 9: Проверка на настоящих роликах

**Files:**
- Modify: `docs/journal.md`, при необходимости инструменты и агенты по найденным ошибкам

**Interfaces:**
- Consumes: `/make-video`.

- [ ] **Step 1:** Показать пользователю образцы стиля канала `science`: заставку, карту, график. Дождаться выбора.
- [ ] **Step 2:** `/make-video --channel science --target-sec 120 <тема>`: 3 главы, карта и график, все остановки. Expected: `validate --stage render --final` выводит `OK`.
- [ ] **Step 3:** Полный ролик `/make-video --channel science <тема>`. Записать в журнал время сборки и занятое место. Expected: `OK`, длина 1020–1380 с.
- [ ] **Step 4:** Пользователь смотрит ролик и оценивает голос. Правки вносить только после его ответа.
- [ ] **Step 5:** Короткие ролики `history` и `business`, `--target-sec 120`. Expected: `OK`.
- [ ] **Step 6:** Commit `docs: итоги проверки на настоящих роликах`.
