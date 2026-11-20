"""Разведчик тем без Claude Code: модель Ollama на компьютере или Omniroute по ключу + те же инструменты спроса.

Делает ту же работу, что агент topic-scout, и пишет RUN/topics.json и RUN/demand.md в том же виде,
поэтому дальше можно продолжить в Claude Code: /make-video --resume "RUN".

Цифры спроса и оценки demand и gap считает код по выводу tools.yt_research, модель их не выдумывает.
Модель придумывает кандидатов, оценивает историю, кадры, проверяемость и попадание в задачу и пишет упаковку.

Запуск из корня проекта:
    .venv/bin/python -m standalone.topic_scout --channel science "чем заняты чёрные дыры"
    .venv/bin/python -m standalone.topic_scout --api omniroute --channel science "чем заняты чёрные дыры"
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

from tools import yt_research as yr
from tools.common import retry, write_status
from tools.env import read_dotenv_key
from tools.stock_search import default_fetch, ssl_context
from tools.validate import MAX_VIDEO_TITLE, validate_topics

OLLAMA_URL = "http://localhost:11434/api/chat"
OLLAMA_MODEL = "qwen3.5:4b"
OMNIROUTE_URL = "http://localhost:20128/v1"
OMNIROUTE_MODEL = "auto"
CANDIDATES = 15
STATE_FILE = "scout_state.json"  # оценённые кандидаты: при сбое следующий запуск начинает с упаковки
RUN_DIRS = ("assets/clips", "assets/images", "assets/graphics/specs", "assets/voice", "script", "youtube")
NOT_PRIMARY = ("wikipedia.org", "wikimedia.org", "wikidata.org", "youtube.com", "youtu.be")


# ---------- модель ----------

def setting(name: str, default: str = "") -> str:
    """Настройка из переменной окружения, иначе из .env проекта (значение на экран не выводится)."""
    return os.environ.get(name) or read_dotenv_key(name) or default


def make_llm(api: str, model: Optional[str]) -> dict:
    if api == "ollama":
        return {"api": api, "model": model or OLLAMA_MODEL}
    key = setting("OMNIROUTE_API_KEY")
    if not key:
        raise SystemExit("Нет ключа: добавь строку OMNIROUTE_API_KEY=... в файл .env проекта "
                         "(инструкция в standalone/README.md).")
    url = setting("OMNIROUTE_URL", OMNIROUTE_URL).rstrip("/")
    for name, value in (("OMNIROUTE_API_KEY", key), ("OMNIROUTE_URL", url)):
        if not value.isascii() or " " in value:
            raise SystemExit(f"В .env строка {name} содержит русские буквы или пробелы: похоже, там остался "
                             "пример из инструкции. Впиши настоящее значение (инструкция в standalone/README.md).")
    if not url.startswith(("http://", "https://")):
        raise SystemExit("OMNIROUTE_URL в .env должен начинаться с http:// или https:// и заканчиваться на /v1.")
    return {"api": api, "key": key, "url": url, "model": model or setting("OMNIROUTE_MODEL", OMNIROUTE_MODEL)}


def _post(url: str, body: dict, headers: dict) -> dict:
    req = urllib.request.Request(url, json.dumps(body).encode("utf-8"),
                                 {"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=900, context=ssl_context()) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_json(text: str) -> dict:
    """JSON из ответа модели: без ```-обёртки и текста вокруг."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError(f"в ответе модели нет JSON: {text[:200]}")
    return json.loads(text[start:end + 1])


def conform(data: dict, schema: dict) -> dict:
    """Проверяет ответ по схеме: нужные поля на месте, оценки целые от 1 до 5."""
    if not isinstance(data, dict):
        raise ValueError("ответ модели не объект")
    for key in schema["required"]:
        if key not in data:
            raise ValueError(f"в ответе модели нет поля {key}")
        kind = schema["properties"][key].get("type")
        if kind == "integer":
            data[key] = max(1, min(5, int(round(float(data[key])))))
        elif kind == "string":
            data[key] = str(data[key] or "").strip()
    return data


def ask(llm: dict, system: str, user: str, schema: dict) -> dict:
    """Один вопрос модели; ответ — объект JSON по схеме."""
    if llm["api"] == "ollama":
        body = {"model": llm["model"], "stream": False, "think": False, "format": schema,
                "options": {"temperature": 0.6, "num_ctx": 8192},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        return retry(lambda: conform(json.loads(_post(OLLAMA_URL, body, {})["message"]["content"]), schema),
                     attempts=2, delay_sec=2)

    user += ("\n\nОтветь только объектом JSON без пояснений. Схема JSON:\n"
             + json.dumps(schema, ensure_ascii=False))
    body = {"model": llm["model"], "temperature": 0.6, "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    headers = {"Authorization": f"Bearer {llm['key']}"}
    url = llm["url"] + "/chat/completions"

    def call() -> dict:
        try:
            out = _post(url, body, headers)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise SystemExit("Omniroute не принял ключ: проверь OMNIROUTE_API_KEY в .env.")
            if e.code == 400 and "response_format" in body:
                body.pop("response_format")  # не все модели умеют режим JSON: просим JSON словами
            raise
        return conform(parse_json(out["choices"][0]["message"]["content"] or ""), schema)

    return retry(call, attempts=4, delay_sec=15)  # бесплатные модели и связь с ними бывают нестабильны


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props)}


STR, SCORE = {"type": "string"}, {"type": "integer", "minimum": 1, "maximum": 5}

CANDIDATES_SCHEMA = _obj({"candidates": {"type": "array", "items": _obj(
    {"title": STR, "query_ru": STR, "query_en": STR, "wiki": STR})}})
JUDGE_SCHEMA = _obj({"fit": SCORE, "story": SCORE, "visuals": SCORE, "facts": SCORE, "why": STR, "risks": STR})
PACK_SCHEMA = _obj({"hook": STR, "video_title": STR, "thumbnail": STR, "angle": STR})


def system_prompt(brand: str, fmt: Optional[str]) -> str:
    visuals = ("Формат ролика " + fmt + ": кадры рисуются, нужны люди, места и предметы, которые легко нарисовать."
               if fmt else "Кадры ролика: архив в общественном достоянии, сток, карты и графики.")
    return ("Ты разведчик тем для YouTube-канала. Ролики около 20 минут, поэтому теме нужна глубина: история "
            "с развитием, загадка или спор, а не один факт. Пиши по-русски, обращение на «ты». "
            "Цифр и фактов не выдумывай. " + visuals + "\n\nОписание канала:\n" + brand)


def brainstorm(llm: dict, system: str, task: str) -> list[dict]:
    """Кандидаты с запросами для YouTube и Википедии; добирает, пока не наберётся CANDIDATES."""
    found: list[dict] = []
    for _ in range(3):
        need = CANDIDATES - len(found)
        if need <= 0:
            break
        taken = "; ".join(c["title"] for c in found)
        user = (f"Задача: {task}\n\nПридумай {need + 3} разных тем для длинного ролика строго по этой задаче. "
                "У каждой темы свой главный предмет: не две темы про одно и то же явление, событие или человека. "
                "Смешивай типы: конкретная история с героями, загадка, спор учёных, недавнее открытие, миф и "
                "правда о нём. Ищи истории, которые популярны на английском YouTube и почти не рассказаны "
                "по-русски. Не бери темы из раздела «Запретное».\n"
                "Для каждой: title — короткое рабочее название по-русски; query_ru — как тему ищут на YouTube "
                "по-русски (2–5 слов); query_en — поисковый запрос по-английски (2–5 слов); wiki — название "
                "статьи русской Википедии про главный предмет темы."
                + (f"\nЭти темы уже есть, их предметы не повторяй: {taken}" if taken else ""))
        seen = {c["title"].strip().lower() for c in found}
        for c in ask(llm, system, user, CANDIDATES_SCHEMA).get("candidates") or []:
            if isinstance(c, dict) and all(str(c.get(k) or "").strip() for k in ("title", "query_ru", "query_en")) \
                    and c["title"].strip().lower() not in seen:
                seen.add(c["title"].strip().lower())
                found.append(c)
    return found[:CANDIDATES]


# ---------- спрос (код, без модели) ----------

class _Quiet:
    """Глушит сообщения yt-dlp: отказы YouTube по отдельным роликам не мешают итогу."""

    def debug(self, msg: str) -> None:
        pass

    warning = error = info = debug


def quiet_extract(url: str, flat: bool) -> dict:
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "logger": _Quiet()}
    if flat:
        opts["extract_flat"] = "in_playlist"
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(url, download=False)


def wiki_links(title: str, lang: str) -> list[str]:
    """Внешние ссылки статьи Википедии без самой Википедии и YouTube: документы, исследования, СМИ."""
    url = (f"https://{lang}.wikipedia.org/w/api.php?action=query&prop=extlinks&ellimit=100&format=json"
           "&titles=" + urllib.parse.quote(title))
    try:
        pages = json.loads(retry(lambda: default_fetch(url)).decode("utf-8"))["query"]["pages"]
    except Exception:
        return []
    links = [l.get("*") or l.get("url") or "" for p in pages.values() for l in p.get("extlinks") or []]
    links = [("https:" + l if l.startswith("//") else l) for l in links]
    return [l for l in links if l.startswith("http") and not any(d in l for d in NOT_PRIMARY)]


def best_long(videos: list[dict], ru: Optional[bool] = None) -> Optional[dict]:
    long_ = [v for v in videos if (v.get("duration") or 0) >= yr.LONG_SEC and (ru is None or yr.is_ru(v) == ru)]
    return max(long_, key=lambda v: v.get("views") or 0, default=None)


def demand_for(c: dict, run: Path, today: dt.date) -> dict:
    """Ищет спрос по кандидату, дописывает таблицы в RUN/demand.md и возвращает цифры и ссылки."""
    d: dict = {"ok": True, "videos": [], "wiki": None, "wiki_avg": None, "links": []}
    yr._append(str(run), f"# Кандидат: {c['title']}\n")
    for q in (c["query_ru"], c["query_en"]):
        try:
            vids = yr.search(q, limit=10, details=4, extract=quiet_extract)
            d["videos"] += vids
            yr._append(str(run), yr.report(q, vids, today))
        except Exception as e:
            d["ok"] = False
            yr._append(str(run), f"## YouTube: «{q}»\n\nОшибка: {e}\n")
    for lang, query in (("ru", c.get("wiki") or c["title"]), ("en", c["query_en"])):
        try:
            title, views = yr.wiki_lookup(query, lang, today)
        except Exception:
            continue
        if views:
            yr._append(str(run), yr.wiki_report(title, lang, views, query=query))
            d["wiki"] = (title, lang)
            d["wiki_avg"] = sum(views) / len(views)
            d["links"] = wiki_links(title, lang)
            break
    return d


def demand_score(d: dict) -> int:
    """Оценка спроса по таблице агента topic-scout."""
    best = (best_long(d["videos"]) or {}).get("views") or 0
    outliers = sum(1 for v in d["videos"] if (yr.ratio(v) or 0) >= 1)
    score = 5 if best >= 1_000_000 or outliers >= 2 else 4 if best >= 300_000 else \
        3 if best >= 30_000 else 2 if best >= 10_000 else 1
    return min(score, 2) if not d["ok"] else score


def gap_score(d: dict) -> int:
    """Пустое место на русском: чем слабее лучший русский длинный ролик, тем выше."""
    ru = (best_long(d["videos"], ru=True) or {}).get("views") or 0
    return 5 if ru < 50_000 else 4 if ru < 200_000 else 3 if ru < 500_000 else 2 if ru < 1_000_000 else 1


def _video(v: Optional[dict]) -> str:
    if not v:
        return "нет"
    return f"{yr._num(v.get('views'))} («{v['title'][:60]}», {yr._dur(v.get('duration'))})"


def demand_text(d: dict) -> str:
    out = sum(1 for v in d["videos"] if (yr.ratio(v) or 0) >= 1)
    text = (f"Лучший длинный ролик на любом языке: {_video(best_long(d['videos']))}; "
            f"просмотров больше, чем подписчиков: {out}.")
    if d["wiki"]:
        text += f" Википедия {d['wiki'][1]} «{d['wiki'][0]}»: {yr._num(d['wiki_avg'])} просмотров в месяц."
    return text if d["ok"] else "Спрос: часть данных не получена. " + text


def gap_text(d: dict) -> str:
    return f"Лучший длинный ролик на русском: {_video(best_long(d['videos'], ru=True))}."


def sources(d: dict) -> list[str]:
    """Первоисточник из статьи Википедии, сама статья и лучший ролик; не хватает — ещё ссылки из статьи."""
    out = d["links"][:1]
    if d["wiki"]:
        title, lang = d["wiki"]
        out.append(f"https://{lang}.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_")))
    best = best_long(d["videos"])
    if best:
        out.append(yr.video_url(best["id"]))
    if len(out) < 2:
        out += d["links"][1:3]
    return out


# ---------- оценка и упаковка (модель) ----------

def judge(llm: dict, system: str, task: str, c: dict, d: dict) -> dict:
    user = (f"Задача пользователя: {task}\nТема: {c['title']}\n"
            f"Спрос (настоящие цифры): {demand_text(d)} {gap_text(d)}\n\n"
            "Оцени тему от 1 до 5:\n"
            "fit — 5: точно по задаче и по нише канала; 3: рядом; 1: про другое.\n"
            "story — 5: герой, ставки, поворот и ответ в конце; 3: есть развитие, но нет поворота; "
            "1: один факт, растянуть на 20 минут нечем.\n"
            "visuals — 5: есть что показать почти в каждой сцене; 3: половину сцен; 1: показывать нечего.\n"
            "facts — 5: первичные источники, документы, исследования; 3: вторичные пересказы; 1: слухи.\n"
            "why — одно-два предложения: почему это смотреть 20 минут (развитие, поворот, ответ).\n"
            "risks — одно-два предложения: спорность, устаревание, хватит ли кадров.")
    return ask(llm, system, user, JUDGE_SCHEMA)


def pack(llm: dict, system: str, c: dict, d: dict) -> dict:
    user = (f"Тема: {c['title']}\nПочему смотреть: {c['why']}\nНа русском: {gap_text(d)}\n\n"
            f"video_title — название ролика до {MAX_VIDEO_TITLE} символов: обещает то, что ролик правда даёт, "
            "любопытство без обмана, без «ШОК» и капслока.\n"
            "thumbnail — что нарисовано на обложке и текст до 4 слов в виде «...; текст: «...»». Текст не повторяет "
            "название, а дополняет.\n"
            "hook — первая фраза ролика: открывает загадку или обещает ответ, без «привет» и «сегодня расскажу».\n"
            "angle — одним предложением наш угол: чего нет в русских роликах.")
    p = ask(llm, system, user, PACK_SCHEMA)
    if len(p["video_title"]) > MAX_VIDEO_TITLE:
        p["video_title"] = p["video_title"][:MAX_VIDEO_TITLE].rsplit(" ", 1)[0].rstrip(" ,:—-")
    return p


def pick_top(cands: list[dict]) -> tuple:
    """Пять лучших по сумме оценок, у каждой своя статья Википедии; остальным — причина отказа."""
    top, reasons, subjects = [], {}, {}
    for c in sorted(cands, key=lambda c: c["sum"], reverse=True):
        subject = c["d"]["wiki"][0] if c["d"]["wiki"] else None
        if c["fit"] <= 2:
            reasons[id(c)] = "не по задаче"
        elif c["story"] == 1 or c["facts"] == 1:
            reasons[id(c)] = "история или проверяемость 1"
        elif len(sources(c["d"])) < 2:
            reasons[id(c)] = "не нашлось двух ссылок"
        elif subject and subject in subjects:
            reasons[id(c)] = f"повтор темы «{subjects[subject]}»"
        elif len(top) < 5:
            top.append(c)
            if subject:
                subjects[subject] = c["title"]
        else:
            s = c["scores"]
            reasons[id(c)] = f"сумма {c['sum']} (спрос {s['demand']}, пустое место {s['gap']}, история {s['story']})"
    rejected = [{"title": c["title"], "reason": reasons[id(c)]} for c in cands if c not in top]
    return top, rejected


# ---------- запуск ----------

def slug(task: str) -> str:
    words = re.findall(r"[\wё]+", task.lower())[:3]
    return "-".join(words) or "темы"


def make_run(channel: str, task: str, run: Optional[str]) -> Path:
    path = Path(run) if run else Path("runs") / channel / f"{dt.date.today().isoformat()}-{slug(task)}"
    for sub in RUN_DIRS:
        (path / sub).mkdir(parents=True, exist_ok=True)
    return path


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(prog="standalone.topic_scout",
                                 description="Разведчик тем без Claude Code: Ollama или Omniroute")
    ap.add_argument("task", help="задача, например «чем заняты чёрные дыры»")
    ap.add_argument("--channel", required=True, choices=("science", "history", "business", "money"))
    ap.add_argument("--format", dest="fmt", help="формат ролика, если есть: stickman-joke, painted-story …")
    ap.add_argument("--narrator", choices=("friend", "ironist", "storyteller"),
                    help="характер рассказчика: скопировать в RUN/narrator.md, чтобы продолжить в Claude Code")
    ap.add_argument("--run", help="папка запуска; без неё runs/<канал>/<дата>-<слаг>")
    ap.add_argument("--api", choices=("ollama", "omniroute"), default="ollama",
                    help="ollama — модель на компьютере; omniroute — по ключу OMNIROUTE_API_KEY из .env")
    ap.add_argument("--model", help=f"модель; по умолчанию {OLLAMA_MODEL} для ollama, "
                                    f"OMNIROUTE_MODEL из .env или «{OMNIROUTE_MODEL}» для omniroute")
    a = ap.parse_args(argv)

    llm = make_llm(a.api, a.model)
    brand = Path(f"channels/{a.channel}/brand.md").read_text("utf-8")
    system = system_prompt(brand, a.fmt)
    run = make_run(a.channel, a.task, a.run)
    if a.narrator and not (run / "narrator.md").exists():
        shutil.copy(f"narrators/{a.narrator}.md", run / "narrator.md")
    today = dt.date.today()
    print(f"Папка запуска: {run}\nМодель: {a.api} / {llm['model']}\n")

    where = "Запущена ли Ollama (ollama serve)?" if a.api == "ollama" else \
        "Проверь интернет, OMNIROUTE_URL и OMNIROUTE_MODEL в .env; у бесплатных моделей мог кончиться дневной лимит."
    state = run / STATE_FILE
    if state.exists():
        cands = json.loads(state.read_text("utf-8"))
        print(f"Продолжаю: {len(cands)} тем уже оценены в прошлый раз ({state.name}), сразу к шагу 4.\n")
    else:
        print("1/4 Придумываю кандидатов…", flush=True)
        try:
            cands = brainstorm(llm, system, a.task)
        except Exception as e:
            print(f"Модель не ответила: {e}. {where}", file=sys.stderr)
            write_status(run, "topics", "failed", "модель не ответила")
            return 1
        if len(cands) < CANDIDATES:
            print(f"Модель дала только {len(cands)} кандидатов, нужно {CANDIDATES}.", file=sys.stderr)
            write_status(run, "topics", "failed", "мало кандидатов")
            return 1

        print(f"2/4 Проверяю спрос на YouTube и в Википедии ({len(cands)} тем, несколько минут)…", flush=True)
        for i, c in enumerate(cands, 1):
            print(f"   {i}/{len(cands)} {c['title']}", flush=True)
            c["d"] = demand_for(c, run, today)

        print("3/4 Оцениваю истории…", flush=True)
        failed = 0
        for c in cands:
            try:
                c.update(judge(llm, system, a.task, c, c["d"]))
            except Exception as e:
                failed += 1
                c.update(fit=1, story=1, visuals=1, facts=1, why="", risks=f"модель не оценила: {e}")
            c["scores"] = {"demand": demand_score(c["d"]), "gap": gap_score(c["d"]),
                           "story": c["story"], "visuals": c["visuals"], "facts": c["facts"]}
            c["sum"] = sum(c["scores"].values())
        if failed > len(cands) - 5:
            print(f"Модель не оценила {failed} тем из {len(cands)}. {where}", file=sys.stderr)
            write_status(run, "topics", "failed", "модель не оценила темы")
            return 1
        state.write_text(json.dumps(cands, ensure_ascii=False), "utf-8")

    top, rejected = pick_top(cands)
    if len(top) < 5:
        print(f"Подходящих тем только {len(top)}: остальные не по задаче, повторяются или без ссылок. "
              "Запусти ещё раз или сформулируй задачу шире.", file=sys.stderr)
        write_status(run, "topics", "failed", "меньше 5 подходящих тем")
        return 1

    print("4/4 Пишу названия, обложки и зацепки…", flush=True)
    topics = []
    for i, c in enumerate(top, 1):
        try:
            p = pack(llm, system, c, c["d"])
        except Exception as e:
            print(f"Модель не ответила: {e}. {where}\nОценённые темы сохранены: запусти ту же команду ещё раз, "
                  "продолжу с этого шага.", file=sys.stderr)
            write_status(run, "topics", "failed", "модель не ответила на шаге упаковки")
            return 1
        topics.append({"id": i, "title": c["title"], "hook": p["hook"],
                       "packaging": {"video_title": p["video_title"], "thumbnail": p["thumbnail"]},
                       "demand": demand_text(c["d"]), "gap": gap_text(c["d"]) + " Наш угол: " + p["angle"],
                       "scores": c["scores"], "why": c["why"], "risks": c["risks"], "sources": sources(c["d"])})

    data = {"task": a.task, "topics": topics, "rejected": rejected}
    (run / "topics.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")

    errs = validate_topics(data)
    if errs:
        print("\nПроверка нашла ошибки:\n" + "\n".join(errs), file=sys.stderr)
        write_status(run, "topics", "failed", "ошибки проверки тем")
        return 1
    write_status(run, "topics", "waiting_human", "выбор темы")

    print(f"\nГотово: {run / 'topics.json'}\n")
    for t in topics:
        print(f"{t['id']}. {t['packaging']['video_title']}  (сумма {sum(t['scores'].values())})")
        print(f"   {t['demand']}\n   {t['gap']}\n")
    print(f"Отброшено тем: {len(rejected)}:")
    for r in rejected:
        print(f"   — {r['title']}: {r['reason']}")
    print(f"\nПодробности спроса: {run / 'demand.md'}")
    print(f'Продолжить в Claude Code: /make-video --resume "{run}"')
    return 0


if __name__ == "__main__":
    sys.exit(main())
