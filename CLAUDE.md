# youtube-agents — правила проекта

Агенты Claude Code делают горизонтальные ролики для YouTube около 20 минут (допустимо 15–25) (1920×1080, 30 fps,
H.264/AAC) и материалы для ручной публикации. Четыре канала: `science`, `history`, `business`, `money`.
Проект независим от `smm-agents`, инструменты скопированы оттуда.

## Язык

С пользователем общаемся **по-русски**. Контент только на русском, обращение на «ты».

## Команды

- `/make-video --channel <канал> [--format stickman-joke|stickman-mystery|painted-story|line-story] [--narrator friend|ironist|storyteller] [--target-sec N] <задача>` — полный цикл (`.claude/skills/make-video/`).
- `/make-video --resume "RUN"` — продолжить с места остановки по `status.json`, лучше в новом разговоре.
- `python3 -m tools.doctor` — проверка установки.
- `python3 -m tools.validate --run "RUN" --stage topics|script|visuals|tts|render [--final]`
- `python3 -m tools.script_merge --run "RUN" --channel C --target-sec N` — главы в `timeline.json`, `script.md`.
- `python3 -m tools.stock_search`, `python3 -m tools.archive_search`, `python3 -m tools.music_search` — поиск материалов.
- `python3 -m tools.yt_research "запрос" --run "RUN"` — спрос на тему: ролики YouTube (просмотры, подписчики, язык); `--wiki "Статья" --lang ru|en` — просмотры Википедии; `--subs URL --run "RUN"` — текст субтитров конкурента. Пишет в `RUN/demand.md`.
- `python3 -m tools.graphics --run "RUN"` — заставки и графика; с `--set` назначает сцене кадр, с `--set-drawings N` все рисунки главы.
- `python3 -m tools.geo --download` — данные для карт.
- `python3 -m tools.backgrounds --name N --prompt "..."` — заказать богатый фон.
- `python3 -m tools.paint --run "RUN" --engine cloudflare|local [--chapter N | --scenes 2-3,2-7]` — рисованные кадры формата `painted-story`; `--channel C --cast-new ID --name ... --role hero|host --description "..."` — новый герой канала, `--cast-redraw ID --run "RUN"` — перерисовать героя. Коды: 3 кончилась норма Cloudflare, 4 часть кадров не удалась на Mac.
- `python3 -m tools.line --run "RUN" --strip 1-2,1-5` — лента моментов анимации сцен формата `line-story` (кадры-мультфильмы линией, рисует `tools.graphics`).
- `python3 -m tools.drawing --run "RUN" --sheets [--chapter N | --scenes 2-3,2-7]` — листы кадров для просмотра.
- `python3 -m tools.produce --run "RUN" --title "..."` — озвучка, сборка, проверки и обложка одной командой.
- `python3 -m tools.tts --run "RUN"`, `python3 -m tools.render --run "RUN"` — те же шаги по отдельности.
- Ударения в озвучке: словарь `assets/pronunciation.yaml` (`договор: договОр`). `tools.tts` ставит ударения только в тексте для движка. Правка словаря переозвучивает сцены с этими словами.
- `python3 -m tools.cover --run "RUN" --title "..."`, `python3 -m tools.metadata --run "RUN"`.
- Тесты: `python3 -m pytest`.

Запускать из настоящего терминала или `zsh -lc` с активным `.venv`: иначе нет полного ffmpeg.

## Структура

```
channels/<канал>/  brand.md, style.yaml, cast/ (герои: cast.yaml и <id>.jpg)
formats/           правила текста форматов, настройки в config.yaml
narrators/         характеры рассказчика: friend, ironist, storyteller
.claude/agents/    topic-scout, outline-writer, scriptwriter, copywriter, fact-checker,
                   visual-planner, illustrator, metadata-writer, qa-reviewer
assets/music/      треки, LICENSES.md
assets/pronunciation.yaml  словарь ударений озвучки
assets/geo/        контуры стран Natural Earth
assets/drawing/    фоны, предметы, backgrounds.yaml, LICENSES.md
assets/line/props/ предметы формата line-story (наши SVG)
runs/<канал>/<ГГГГ-ММ-ДД>-<слаг>/
  narrator.md topics.json demand.md research/competitors/ outline.md research.md script/<NN>.json script.md sources.md timeline.json
  assets/{clips,images,images/paint,refs,graphics,voice}/ chapters/<NN>.{mp4,wav,hash}
  final.mp4 cover.jpg subtitles.srt youtube/{chapters.txt,metadata.md}
  attribution.txt qa.md status.json
```

## Контракт timeline.json

| Поле | Кто заполняет |
|---|---|
| `channel`, `target_sec`, `chapters[].id/title`, `scenes[].id/voiceover/on_screen`, `visual.type/query` | scriptwriter и copywriter (только `voiceover`) через `tools.script_merge` |
| `format` | `tools.script_merge --format` |
| `music[]{file, from_chapter}` | `tools.music_search --pick --run` |
| `visual` целиком | `tools.stock_search`, `tools.archive_search`, `tools.graphics --set` |
| `visual.path` графики | `tools.graphics --run` |
| `scenes[].audio`, `start`, `end`, `chapters[].start/end`, `subtitles.srt` | `tools.tts` |

Каждый шаг меняет только свои поля. Время считается в целых кадрах после озвучки.

## Правила

- **СТОПы человека:** тема, план, сценарий, в запуске с форматом ещё утверждение кадров, и перед озвучкой
  выбор голоса с оценкой времени (без `--voice`). На стопе в `status.json` пишется `waiting_human`.
- **Длина ролика:** цель 20 минут (`target_sec`), допустимо 15–25 (`duration_tolerance: 0.25`).
  Другую длину в этих границах выбирает outline-writer, если так лучше ложатся сюжет и материал,
  и пишет её в план; воду ради минут не добавляем, важное ради них не режем.
- **Автопубликации нет.**
- **Лицензии:** материал без записи о лицензии в сборку не попадает. Повтор кадра блокирует сборку.
  На Wikimedia берём только общественное достояние, CC0 и CC BY. Рисунки наши, фоны записаны в
  `assets/drawing/backgrounds.yaml`.
- **Честность:** цифры и факты не выдумываем, неподтверждённое помечаем, данные графиков только из `sources.md`.
- Файлы в UTF-8, пути с кириллицей и пробелами всегда в кавычках.
- Сетевые шаги: до 3 попыток, потом `failed` в `status.json`.
- Рабочие файлы удаляем только с подтверждения пользователя.

## Ключи

Только в `.env`, шаблон `.env.example`: `PIXABAY_API_KEY`, `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`. **Никогда не читай и не выводи .env**:
наличие ключа проверяет `tools.doctor`. Платных API нет: озвучка через бесплатный edge-tts, фоны из бесплатной нормы Cloudflare Workers AI.
Другие голоса (piper, silero, voicestudio, elevenlabs) — через папку `../Голоса для ИИ` (`voices_tool` в `config.yaml`):
голос пишется `движок:имя`, каталог и ограничения в `../Голоса для ИИ/VOICES.md`. Голос ролика задаётся
`--voice` у `tools.produce`/`tools.tts` и хранится в `timeline.json` → `voice` (поле `tools.tts`).
Ключ ElevenLabs лежит в `.env` той папки, его тоже не читай.

## Модель агентов

У агентов `model: sonnet`, у copywriter `model: opus`: живость текста зависит от модели. Чтобы поменять, правь строку `model:` в файле агента.
