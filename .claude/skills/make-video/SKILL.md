---
name: make-video
description: Полный цикл длинного ролика для YouTube от задачи до final.mp4, обложки и материалов для публикации, с тремя остановками на решение пользователя, а в форматах стикмена и painted-story с четырьмя. Запуск /make-video --channel science|history|business [--format stickman-joke|stickman-mystery|painted-story] [--narrator friend|ironist|storyteller] [--voice движок:имя] [--target-sec N] <задача>. Продолжение с места остановки: /make-video --resume <RUN>.
---

# /make-video

Аргументы: `$ARGUMENTS`

Общайся с пользователем **по-русски**. Команды запускай из корня проекта. Ничего не публикуй.

`CHANNEL` берётся из `--channel`, `TARGET` из `--target-sec` (по умолчанию `target_sec` из
`config.yaml`), всё остальное это задача. `RUN` это папка запуска, например
`runs/science/2026-11-05-чёрные дыры`. Пути всегда в двойных кавычках.
`VOICE` это голос из `--voice`: строка из каталога `../Голоса для ИИ/VOICES.md`
(`ru-RU-DmitryNeural`, `piper:ru_RU-denis-medium`, `silero:aidar`, `elevenlabs:…`). Без него
голос канала из `config.yaml`.
`BRAND` это `channels/CHANNEL/brand.md`. `FORMAT` берётся из `--format`, без него ролик собирается
из стоков и архива. `NARRATOR` это характер рассказчика из `--narrator`, имя файла в `narrators/`.

**Запись статуса** (дальше «статус `<этап> <состояние> "<пояснение>"`»):

```bash
python3 -c "import sys; from tools.common import write_status; write_status(*sys.argv[1:5])" "RUN" topics waiting_human "выбор темы"
```

**Новый разговор на каждый этап.** Длинный разговор дорог: каждый ход перечитывает всё сказанное.
На каждом СТОПе после показа материалов добавь строку: «Ответ можно дать и в новом разговоре:
`/make-video --resume "RUN"` — так дешевле». Пользователь сам решает, где продолжать.

**Если инструмент упал:** покажи ошибку как есть, скажи, что этап помечен `failed`, предложи
повторить и не иди дальше. Повторный запуск продолжает с места сбоя: готовое не переделывается.

## Продолжение: `--resume RUN`

Канал и формат возьми из `RUN/timeline.json` (`channel`, `format`), до сценария из пути `RUN`
и `RUN/topics.json`; рассказчик уже в `RUN/narrator.md`. Прочитай `RUN/status.json` и продолжи с
первого невыполненного пункта. Сделанное заново не запускай.

| Состояние | Куда идти |
|---|---|
| `topics waiting_human` | СТОП 1, темы из `RUN/topics.json` |
| `topics done`, нет `outline.md` | раздел 2 |
| `outline waiting_human` | СТОП 2 |
| `outline done`, нет `script waiting_human` и `script done` | раздел 3; глава с готовым `script/NN.json` не пишется заново |
| `script waiting_human` | СТОП 3 |
| `script done`, в `timeline.json` пустой `music` | раздел 4 |
| музыка есть, нет `visuals waiting_human` и `visuals done` | раздел 5; главы, где у каждой сцены есть `visual.spec`, пропусти |
| `visuals waiting_human` | СТОП 4, листы из `RUN/assets/graphics/sheets/`; если пояснение «норма Cloudflare» — снова вопрос шага 4 (код 3) раздела 5 |
| `visuals done` или запуск без формата с готовым видеорядом, нет `final.mp4` | раздел 6 |
| есть `final.mp4`, нет `qa.md` | раздел 8 |
| есть `qa.md`, нет `youtube/metadata.md` | раздел 9 |

Этап `failed`: покажи его пояснение и повтори этот этап.

## 0. Подготовка

1. Нет `--format` — сначала спроси формат ролика одним вопросом и посоветуй один под задачу. Варианты:
   без формата (стоки и архив), `stickman-joke` (стикмен с шутками), `stickman-mystery` (стикмен,
   загадка и расследование), `painted-story` (рисованная история с героями канала и карточками цифр).
   Список форматов — ключи `formats` в `config.yaml` и файлы `formats/*.md`. **Жди ответа.** Затем
   `python3 -m tools.doctor`, с форматом `python3 -m tools.doctor --format FORMAT`. Есть ❌ — покажи вывод и остановись. Предупреждение ⚠️ (например, нет mflux) не останавливает.
2. Нет канала или задачи — спроси и остановись. Канал только `science`, `history`, `business`.
3. Придумай слаг и создай `RUN` с папками `assets/clips`, `assets/images`, `assets/graphics/specs`,
   `assets/voice`, `script`, `youtube`.
4. Нет `--narrator` — покажи характеры из `narrators/`: название, для чего подходит, пример «сухо» и
   «так», посоветуй один под задачу. **Жди ответа.** Скопируй `narrators/NARRATOR.md` в `RUN/narrator.md`.
   Этот файл можно править под ролик. Если он уже есть, при повторном запуске не перезаписывай.
5. Голос. Есть `--voice` или пользователь назвал голос — найди строку в `../Голоса для ИИ/VOICES.md`
   (нет в разделе «Русские голоса» — скажи, что такой голос в сборку не подключается, и предложи похожий)
   и запиши её одной строкой в `RUN/voice.txt`. Пользователь просит выбрать — покажи русские голоса из
   каталога: строка, пол, можно ли для монетизации; предупреди, что ElevenLabs на 20 минут не хватит.
   **Жди ответа.** Не просит — не спрашивай, будет голос канала.

## 1. Темы

Вызови **topic-scout** (задача, `RUN`, текст `BRAND`), затем
`python3 -m tools.validate --run "RUN" --stage topics`. Ошибки — снова topic-scout с полным
`topics.json` и строками ошибок, до 3 кругов.

## СТОП 1: выбор темы

Статус `topics waiting_human "выбор темы"`. Покажи 5 тем: название, почему, риски, ссылки.
**Жди ответа.** Затем статус `topics done "тема N"`.

## 2. План

Вызови **outline-writer** (`RUN`, номер темы, путь к `BRAND`, `TARGET`, уточнения).

## СТОП 2: утверждение плана

Статус `outline waiting_human "утверждение плана"`. Покажи `RUN/outline.md`. **Жди «ок» или
правок.** Правки — снова outline-writer. После «ок» статус `outline done "утверждён"`.

## 3. Сценарий и факты

1. Вызови **scriptwriter** отдельно для каждой главы, по порядку: `RUN`, номер главы, путь к `BRAND`, длина главы из плана и `FORMAT`, если он есть.
2. Вызови **copywriter** отдельно для каждой главы, по порядку: `RUN`, номер главы, путь к `BRAND` и `FORMAT`, если он есть.
3. `python3 -m tools.script_merge --run "RUN" --channel CHANNEL --target-sec TARGET`, при наличии формата добавь `--format FORMAT`
4. `python3 -m tools.validate --run "RUN" --stage script`. Ошибки длины — copywriter только для этих сцен, снова шаг 3. Другие ошибки — scriptwriter для этих глав, затем copywriter для изменённых сцен и снова шаг 3.
5. Вызови **fact-checker** с `RUN`. Статус `НЕ ПОДТВЕРЖДЕНО` — scriptwriter для этих глав с текстом проблемы, затем copywriter для изменённых сцен и снова шаги 3–5.

## СТОП 3: утверждение сценария

Статус `script waiting_human "утверждение сценария"`. Покажи `RUN/script.md` и строки из
`RUN/sources.md`, кроме `подтверждено`. **Жди «ок» или правок.** Механические правки (цифры
словами, написание названий, опечатки) вноси сам прямо в `voiceover` нужных сцен `RUN/script/*.json`, без
агентов. Остальные правки меняют только указанные главы: правки о манере и языке — copywriter, правки о содержании — scriptwriter и затем copywriter для изменённых сцен. После этого шаги 3–5 из раздела 3. После «ок» статус `script done "утверждён"`.

## 4. Музыка

1. `python3 -m tools.music_search "calm ambient" --min-duration 120 --limit 8`. Запрос под тему, на
   английском; пустая выдача — сократи до одного-двух слов.
2. Покажи список: название, автор, длительность, лицензия, ссылка. Предложи 2–4 трека и с каких глав
   они играют или вариант «без музыки». **Жди ответа.**
3. Для каждого трека: `python3 -m tools.music_search "<тот же запрос>" --min-duration 120 --limit 8 --pick <id> --run "RUN" --from-chapter N`.
   Первый трек играет с главы 1.

## 5. Видеоряд

**С форматом:**

1. Вызови **illustrator** отдельно для каждой главы, по порядку: `RUN`, `FORMAT`, номер главы. Так у
   каждого запуска короткий контекст. Фоны он заказывает через `python3 -m tools.backgrounds`; список
   заказанных фонов передавай следующему запуску, чтобы фоны переходили из главы в главу.
2. `python3 -m tools.validate --run "RUN" --stage visuals`. Ошибки — illustrator только для этих сцен.
3. `python3 -m tools.graphics --run "RUN"`
4. `python3 -m tools.drawing --run "RUN" --sheets`
5. Сам просмотри все листы по «Планке качества» из `.claude/agents/illustrator.md`. Брак верни
   illustrator списком сцен, затем шаги 2–3 и `python3 -m tools.drawing --run "RUN" --sheets --scenes <сцены>`:
   открывай только этот лист исправлений, а не все листы заново.

**Формат `painted-story` (кадры с `painting`).** Шаги 1–5 выше заменяются так:

1. **Проход 1.** Вызови **illustrator** отдельно для каждой главы, по порядку: `RUN`, `FORMAT`, номер главы,
   проход «описания». Он пишет описания кадров и заводит новых героев, но не рисует.
2. `python3 -m tools.validate --run "RUN" --stage visuals`. Ошибки — illustrator только для этих сцен.
3. **Спроси пользователя, чем рисовать:** `cloudflare` (бесплатная норма, быстро, сбрасывается в 03:00 по
   Москве) или `local` (на Mac, без лимита, от пяти минут на кадр). Если `doctor` показал ⚠️ про mflux,
   предложи только `cloudflare`. **Жди ответа.**
4. `python3 -m tools.paint --run "RUN" --engine ENGINE` **в фоне** (на Mac это часы). Сначала он рисует
   образцы новых героев, потом кадры; прерванный запуск продолжается с места. Код выхода:
   - **0**: всё нарисовано, дальше.
   - **2**: ошибка настройки или сети (нет ключа, нет mflux или модели; сообщение называет сцену или героя). Покажи вывод как есть, статус
     `visuals failed "<пояснение>"`, остановись.
   - **3**: кончилась норма Cloudflare, команда печатает «осталось N кадров». **Всегда спрашивай
     пользователя:** ждать сброса в 03:00 по Москве (потом повторить ту же команду) или дорисовать сейчас
     на Mac (`--engine local`). Сам движок не переключай. Уже нарисованное не переделывается. Пока ждёшь
     ответа, статус `visuals waiting_human "норма Cloudflare"`.
   - **4**: часть кадров не удалась на Mac, команда печатает список сцен. Покажи его и предложи повторить
     только их: `python3 -m tools.paint --run "RUN" --engine local --scenes <сцены>`.
5. `python3 -m tools.graphics --run "RUN"`, затем `python3 -m tools.drawing --run "RUN" --sheets`.
6. **Проход 2.** Вызови **illustrator** по главам: проход «проверка», движок из шага 3. Он смотрит листы
   по «Планке качества» и перерисовывает 1–3 сцены через `--scenes` (при `local` по одной сцене за вызов);
   больше брака вернёт списком, тогда перерисуй их сам: для каждой сцены правка `specs/<id>.json`,
   `tools.graphics --set <id> --type drawing --spec-file ...`, `tools.paint --engine ENGINE --scenes <сцены>`.
   После перерисовок (illustrator или твоих) всегда `python3 -m tools.graphics --run "RUN"` и
   `python3 -m tools.drawing --run "RUN" --sheets --scenes <сцены>`, иначе лист покажет старый кадр.
7. Лист новых героев канала: `python3 -m tools.drawing --run "RUN" --cast CHANNEL --ids <новые id>` (файл
   `RUN/assets/graphics/sheets/cast_CHANNEL.jpg`). Покажи его на СТОПе 4 вместе с листами кадров.

На СТОПе 4 правка героя это `python3 -m tools.paint --channel CHANNEL --cast-redraw ID --run "RUN" --engine ENGINE`:
перерисуются все кадры запуска с этим героем. После неё обязательно `python3 -m tools.graphics --run "RUN"`,
`python3 -m tools.drawing --run "RUN" --sheets` и `python3 -m tools.drawing --run "RUN" --cast CHANNEL --ids ID`
(лист героя), только потом СТОП 4. Правка одного кадра это illustrator и `--scenes`.

**СТОП 4: утверждение кадров.** Статус `visuals waiting_human "утверждение кадров"`. Покажи листы
`sheet_*.jpg` из `RUN/assets/graphics/sheets/`. **Жди «ок» или номера сцен с правками.** Правки — illustrator для этих
сцен, затем шаги 2–4. В `painted-story` вместо этого: illustrator (проход «описания») для этих сцен,
`tools.validate --stage visuals`, `tools.graphics --run "RUN" --set <id> --type drawing --spec-file "RUN/assets/graphics/specs/<id>.json"`
для каждой сцены, `tools.paint --run "RUN" --engine ENGINE --scenes <сцены>`, `tools.graphics --run "RUN"`,
`tools.drawing --run "RUN" --sheets --scenes <сцены>`; порядок строго такой: set, paint, graphics, листы. После «ок» статус `visuals done "утверждены"`, переходи к разделу 6.

**Без формата:**

1. Вызови **visual-planner** с `RUN`.
2. `python3 -m tools.validate --run "RUN" --stage visuals`. Ошибки — visual-planner только для этих сцен.
3. `python3 -m tools.graphics --run "RUN"`

## 6. Озвучка и сборка

1. Придумай заголовок обложки до 4 слов, последнее слово самое важное. Он не утверждает того, чего не
   было (вопрос вместо утверждения, если факт спорный).
2. `python3 -m tools.produce --run "RUN" --title "<заголовок>"`: озвучка, её проверка, сборка, финальная
   проверка и обложка одной командой. Есть `RUN/voice.txt` — добавь `--voice "<его строка>"`.
   Ошибка `VoiceSetupError` (нет ключа, неверный голос) — покажи её и не повторяй. Отказы edge-tts команда пережидает сама: 5 кругов с паузой в минуту,
   готовые реплики не переделываются. Запускай в фоне, если ждать больше двух минут.
3. Команда остановилась на «проверка озвучки»: смотри шаг 4. На другом шаге — покажи ошибку как есть.
4. Клип короче реплики — visual-planner для этих сцен, затем шаг 5.2–5.3 и снова этот раздел, до 3
   кругов. Реплика длиннее 15 секунд — scriptwriter разбивает сцену, затем шаг 3 раздела 3 и раздел 6.
   **С форматом** шаг другой. Реплика длиннее лимита формата, `max_scene_sec` (8 для стикмена, 10 для `painted-story`) — scriptwriter разбивает сцену, затем шаг 3
   раздела 3 и **illustrator** только для новых сцен, шаги 2–4 раздела 5 (в `painted-story` — цепочка правок СТОПа 4
   с `tools.paint --scenes`), СТОП 4 только по новым кадрам и снова
   этот раздел. Клипов у рисунков нет, visual-planner не вызывай.

## 7. Отдельные шаги

Если нужно повторить только часть: `python3 -m tools.tts --run "RUN"`, `python3 -m tools.render --run "RUN"`,
`python3 -m tools.validate --run "RUN" --stage render --final`, `python3 -m tools.cover --run "RUN" --title "..."`.

## 8. Проверка качества

Вызови **qa-reviewer** с `RUN`, сохрани его ответ без изменений в `RUN/qa.md`. Вердикт «нужны правки» —
покажи их и спроси, исправлять ли.

## 9. Материалы для публикации

1. `python3 -m tools.metadata --run "RUN"`
2. Вызови **metadata-writer** с `RUN` и путём к `BRAND`.

## 10. Итог

Покажи пути к `final.mp4`, `cover.jpg`, `subtitles.srt`, `youtube/metadata.md`, вердикт проверки и
напомни: публикация вручную, файл субтитров загружается вместе с роликом. Спроси, удалять ли рабочие
файлы. Без подтверждения ничего не удаляй.
