"""Озвучка, проверка, сборка, финальная проверка и обложка одной командой с коротким выводом."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Callable

from tools import cover, graphics, render, validate
from tools.common import effective_config, load_config, load_timeline
from tools.tts import TTSProvider, VoiceRouter, set_voice, synthesize_scenes

TTS_ROUNDS = 5
TTS_WAIT_SEC = 60


def is_flaky_tts(error: BaseException) -> bool:
    """Случайный отказ edge-tts: сервис молчит, повтор через минуту обычно проходит."""
    return type(error).__name__ == "NoAudioReceived" or "No audio was received" in str(error)


def tts_rounds(run_dir: Path, provider: TTSProvider, config: dict, rounds: int = TTS_ROUNDS,
               wait_sec: float = TTS_WAIT_SEC, sleep: Callable[[float], None] = time.sleep) -> None:
    """Озвучка с паузой между кругами. Готовые реплики не переделываются, круг продолжает с места сбоя."""
    for n in range(1, rounds + 1):
        try:
            synthesize_scenes(run_dir, provider, config)
            return
        except Exception as e:
            if not is_flaky_tts(e) or n == rounds:
                raise
            print(f"edge-tts не ответил, круг {n + 1} из {rounds} через {wait_sec:g} с", flush=True)
            sleep(wait_sec)


def produce(run_dir: Path, title: str | None = None, provider: TTSProvider | None = None,
            config: dict | None = None, sleep: Callable[[float], None] = time.sleep) -> int:
    run = str(run_dir)
    config = config or load_config()
    print("озвучка...", flush=True)
    tts_rounds(Path(run_dir), provider or VoiceRouter(config), config, sleep=sleep)
    steps = [
        ("проверка озвучки", lambda: validate.main(["--run", run, "--stage", "tts"])),
        ("сборка", lambda: render.main(["--run", run])),
        ("финальная проверка", lambda: validate.main(["--run", run, "--stage", "render", "--final"])),
    ]
    if effective_config(config, load_timeline(Path(run_dir))).get("line"):  # кадры-мультфильмы под настоящую длину реплик
        steps.insert(1, ("кадры под голос", lambda: graphics.main(["--run", run])))
    if title:
        steps.append(("обложка", lambda: cover.main(["--run", run, "--title", title])))
    for name, step in steps:
        print(f"{name}...", flush=True)
        code = step()
        if code:
            print(f"остановлено на шаге «{name}»", file=sys.stderr)
            return code
    print("готово")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Озвучка, сборка и проверки ролика одной командой")
    ap.add_argument("--run", required=True)
    ap.add_argument("--title", help="заголовок обложки; без него обложка не делается")
    ap.add_argument("--voice", help="голос ролика «движок:имя», запоминается в timeline.json")
    args = ap.parse_args(argv)
    try:
        if args.voice:
            set_voice(Path(args.run), args.voice)
        return produce(Path(args.run), args.title)
    except Exception as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
