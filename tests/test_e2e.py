import pytest

from tests.helpers import FakeProvider, durations_of, needs_ffmpeg, prepare_run
from tools.common import load_config, load_timeline
from tools.render import render
from tools.tts import synthesize_scenes
from tools.validate import check_final, validate

cfg = {**load_config(), "retry_delay_sec": 0}


@needs_ffmpeg
@pytest.mark.parametrize("lang,voice_prefix", [("ru", "ru-RU"), ("en", "en-US")])
def test_full_local_pipeline_per_language(tmp_path, lang, voice_prefix):
    run = tmp_path / f"2026-11-03-тема про кофе-{lang}"
    licenses = prepare_run(run, lang)
    p = FakeProvider(real_audio=True)
    synthesize_scenes(run, p, cfg)
    tl = load_timeline(run)
    assert validate(tl, "tts", durations=durations_of(tl, run), config=cfg) == []
    out = render(run, cfg, licenses_path=licenses)
    assert check_final(out, cfg) == []
    assert p.voices and all(v.startswith(voice_prefix) for v in p.voices)
