---
name: make-video
description: Полный цикл длинного ролика для YouTube от задачи до final.mp4, обложки и материалов для публикации, с тремя остановками на решение пользователя, а в формате стикмена с четырьмя. Запуск /make-video --channel science|history|business [--format stickman-joke|stickman-mystery] [--narrator friend|ironist|storyteller] [--target-sec N] <задача>.
---

# /make-video

Аргументы: `$ARGUMENTS`

Общайся с пользователем **по-русски**. Команды запускай из корня проекта. Ничего не публикуй.

`CHANNEL` берётся из `--channel`, `TARGET` из `--target-sec` (по умолчанию `target_sec` из
`config.yaml`), всё остальное это задача. `RUN` это папка запуска, например
`runs/science/2026-11-05-чёрные дыры`. Пути всегда в двойных кавычках.
`BRAND` это `channels/CHANNEL/brand.md`. `FORMAT` берётся из `--format`, без него ролик собирается
из стоков и архива. `NARRATOR` это характер рассказчика из `--narrator`, имя файла в `narrators/`.

**Запись статуса** (дальше «статус `<этап> <состояние> "<пояснение>"`»):

```bash
python3 -c "import sys; from tools.common import write_status; write_status(*sys.argv[1:5])" "RUN" topics waiting_human "выбор темы"
```

**Если инструмент упал:** покажи ошибку как есть, скажи, что этап помечен `failed`, предложи
повторить и не иди дальше. Повторный запуск продолжает с места сбоя: готовое не переделывается.

## 0. Подготовка

1. `python3 -m tools.doctor`, с форматом `python3 -m tools.doctor --format FORMAT`. Есть ❌ — покажи вывод и остановись.
2. Нет канала или задачи — спроси и остановись. Канал только `science`, `history`, `business`.
3. Придумай слаг и создай `RUN` с папками `assets/clips`, `assets/images`, `assets/graphics/specs`,
   `assets/voice`, `script`, `youtube`.
4. Нет `--narrator` — покажи характеры из `narrators/`: название, для чего подходит, пример «сухо» и
   «так», посоветуй один под задачу. **Жди ответа.** Скопируй `narrators/NARRATOR.md` в `RUN/narrator.md`.
   Этот файл можно править под ролик. Если он уже есть, при повторном запуске не перезаписывай.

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
`RUN/sources.md`, кроме `подтверждено`. **Жди «ок» или правок.** Правки меняют только указанные
главы: правки о манере и языке — copywriter, правки о содержании — scriptwriter и затем copywriter для изменённых сцен. После этого шаги 3–5 из раздела 3. После «ок» статус `script done "утверждён"`.

## 4. Музыка

1. `python3 -m tools.music_search "calm ambient" --min-duration 120 --limit 8`. Запрос под тему, на
   английском; пустая выдача — сократи до одного-двух слов.
2. Покажи список: название, автор, длительность, лицензия, ссылка. Предложи 2–4 трека и с каких глав
   они играют или вариант «без музыки». **Жди ответа.**
3. Для каждого трека: `python3 -m tools.music_search "<тот же запрос>" --min-duration 120 --limit 8 --pick <id> --run "RUN" --from-chapter N`.
   Первый трек играет с главы 1.

## 5. Видеоряд

**С форматом:**

1. Вызови **illustrator** с `RUN` и `FORMAT`. Фоны он заказывает через `python3 -m tools.backgrounds`.
2. `python3 -m tools.validate --run "RUN" --stage visuals`. Ошибки — illustrator только для этих сцен.
3. `python3 -m tools.graphics --run "RUN"`
4. `python3 -m tools.drawing --run "RUN" --sheets`

**СТОП 4: утверждение кадров.** Статус `visuals waiting_human "утверждение кадров"`. Покажи листы из
`RUN/assets/graphics/sheets/`. **Жди «ок» или номера сцен с правками.** Правки — illustrator для этих
сцен, затем шаги 2–4. После «ок» статус `visuals done "утверждены"`, переходи к разделу 6.

**Без формата:**

1. Вызови **visual-planner** с `RUN`.
2. `python3 -m tools.validate --run "RUN" --stage visuals`. Ошибки — visual-planner только для этих сцен.
3. `python3 -m tools.graphics --run "RUN"`

## 6. Озвучка

1. `python3 -m tools.tts --run "RUN"`. Ошибка `No audio was received` — случайный отказ сервиса: подожди
   минуту и повтори, до 5 раз. Готовые реплики не переделываются.
2. `python3 -m tools.validate --run "RUN" --stage tts`
3. Клип короче реплики — visual-planner для этих сцен, затем шаг 5.2–5.3 и снова этот раздел, до 3
   кругов. Реплика длиннее 15 секунд — scriptwriter разбивает сцену, затем шаг 3 раздела 3 и раздел 6.
   **С форматом** шаг другой. Реплика длиннее лимита в 8 секунд — scriptwriter разбивает сцену, затем шаг 3
   раздела 3 и **illustrator** только для новых сцен, шаги 2–4 раздела 5, СТОП 4 только по новым кадрам и снова
   этот раздел. Клипов у рисунков нет, visual-planner не вызывай.

## 7. Сборка

1. `python3 -m tools.render --run "RUN"`
2. `python3 -m tools.validate --run "RUN" --stage render --final`
3. Придумай заголовок обложки до 4 слов, последнее слово самое важное:
   `python3 -m tools.cover --run "RUN" --title "<заголовок>"`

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
