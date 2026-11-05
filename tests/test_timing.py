import math

import pytest

from tools.numerals import with_digits
from tools.timing import build_srt as _build_srt
from tools.timing import compute_timings, estimate_sec, format_srt_time, frame_sec, scene_segments


def build_srt(scenes):
    return _build_srt({"chapters": [{"scenes": scenes}]})


def _tl(*chapters):
    return {"chapters": [{"id": i, "title": "т", "scenes": [{"id": f"{i}-{n}", "audio": {"sec": sec}}
                                                            for n, sec in enumerate(c, 1)]}
                         for i, c in enumerate(chapters, 1)]}


def timed(*chapters, pause=0.3):
    return compute_timings(_tl(*chapters), pause, 3, 30)


def test_frame_sec_rounds_up_to_frame():
    assert frame_sec(1.01, 30) == pytest.approx(31 / 30)


def test_frame_sec_keeps_exact_frame():
    assert frame_sec(1.5, 30) == 1.5


def test_first_scene_starts_after_card():
    first = timed([2.0])["chapters"][0]["scenes"][0]
    assert first["start"] == 3 and first["end"] == 5


def test_scene_starts_after_previous_and_pause():
    second = timed([2.0, 1.0])["chapters"][0]["scenes"][1]
    assert second["start"] == pytest.approx(3 + 69 / 30)


def test_second_chapter_starts_after_first_and_card():
    tl = timed([2.0], [1.0])
    one, two = tl["chapters"]
    assert one["start"] == 0 and two["start"] == one["end"] == pytest.approx(3 + 69 / 30)
    assert two["scenes"][0]["start"] == pytest.approx(two["start"] + 3)


def test_total_has_no_drift_over_150_scenes():
    secs = [1.234 + (i % 7) / 10 for i in range(150)]
    chapters = [secs[i:i + 15] for i in range(0, 150, 15)]
    tl = timed(*chapters)
    expected = sum(math.ceil((s + 0.3) * 30) for s in secs) / 30 + 3 * 10
    assert tl["chapters"][-1]["end"] == pytest.approx(expected, abs=1e-6)


def test_chapter_length_is_whole_frames():
    tl = timed([1.234, 2.345], [0.777])
    for ch in tl["chapters"]:
        frames = (ch["end"] - ch["start"]) * 30  # время хранится с точностью до 1 мс
        assert frames == pytest.approx(round(frames), abs=0.05)


def test_scene_segments_are_frame_exact():
    assert scene_segments(_tl([1.01])["chapters"][0], 0.0, 30) == [pytest.approx(31 / 30)]


def test_compute_timings_rejects_missing_audio():
    with pytest.raises(ValueError, match="scene 1-1"):
        compute_timings({"chapters": [{"id": 1, "scenes": [{"id": "1-1"}]}]}, 0.3, 3, 30)


def test_compute_timings_does_not_mutate_input():
    tl = _tl([2.0])
    compute_timings(tl, 0.3, 3, 30)
    assert "start" not in tl["chapters"][0]["scenes"][0]


def test_format_srt_time():
    assert format_srt_time(3.5) == "00:00:03,500"
    assert format_srt_time(3661.25) == "01:01:01,250"


def test_format_srt_time_rounds_float_artifacts():
    assert format_srt_time(3.4999999) == "00:00:03,500"
    assert format_srt_time(1.9999999) == "00:00:02,000"


def test_build_srt_single_cue_keeps_cyrillic_and_quotes():
    s = {"voiceover": "Привет, «мир»", "start": 0.0, "end": 2.0, "audio": {"sec": 2.0}}
    assert build_srt([s]) == "1\n00:00:00,000 --> 00:00:02,000\nПривет, «мир»\n\n"


def test_build_srt_chunks_long_phrase_with_word_timings():
    words = [{"text": t, "start": i * 0.4, "end": i * 0.4 + 0.4} for i, t in enumerate("ж б л г д".split())]
    srt = build_srt([{"voiceover": "ж б л г д", "start": 10.0, "end": 12.0, "audio": {"sec": 2.0, "words": words}}])
    assert "00:00:10,000 --> 00:00:11,200\nж б л\n" in srt and "00:00:11,200 --> 00:00:12,000\nг д\n" in srt


def test_build_srt_numbers_continuously():
    scenes = [
        {"voiceover": "один", "start": 0.0, "end": 1.0, "audio": {"sec": 1.0}},
        {"voiceover": "два", "start": 1.3, "end": 2.3, "audio": {"sec": 1.0}},
    ]
    srt = build_srt(scenes)
    assert "\n2\n00:00:01,300 --> 00:00:02,300\nдва\n\n" in srt


def test_estimate_sec():
    assert estimate_sec("слово") == 2.0 and estimate_sec(" ".join(["слово"] * 10)) == 4.0


def _words(text):
    return [{"text": w.strip(".,:«»"), "start": float(i), "end": i + 1.0} for i, w in enumerate(text.split())]


def _cues(text):
    srt = build_srt([{"voiceover": text, "start": 0.0, "end": 9.0, "audio": {"sec": 9.0, "words": _words(text)}}])
    return [block.split("\n")[2] for block in srt.strip().split("\n\n")]


def test_build_srt_restores_punctuation_and_breaks_on_it():
    assert _cues("Город-остров, где нельзя продавать жвачку. Пять фактов о Сингапуре.") == [
        "Город-остров,", "где нельзя продавать жвачку", "5 фактов о Сингапуре",
    ]


def test_build_srt_balances_long_phrase_without_lonely_word():
    assert _cues("ж б л г д м") == ["ж б л", "г д м"]


def test_build_srt_does_not_end_cue_on_preposition():
    assert _cues("из-за жвачки на датчиках дверей метро.") == ["из-за жвачки", "на датчиках дверей метро"]


def test_build_srt_keeps_quotes():
    assert _cues("Это «мир» вокруг.") == ["Это «мир» вокруг"]


def test_build_srt_keeps_word_missing_from_voiceover():
    words = [{"text": "нью", "start": 0.0, "end": 1.0}, {"text": "метров", "start": 1.0, "end": 2.0}]
    srt = build_srt([{"voiceover": "NEW метров.", "start": 0.0, "end": 2.0, "audio": {"sec": 2.0, "words": words}}])
    assert "нью метров\n" in srt


def _digits(text):
    return " ".join(w["text"] for w in with_digits(_words_plain(text)))


def _words_plain(text):
    return [{"text": w, "start": float(i), "end": i + 1.0} for i, w in enumerate(text.split())]


def test_with_digits_turns_years_and_percents_into_numbers():
    assert _digits("С тысяча девятьсот девяносто второго жвачку") == "С 1992 жвачку"
    assert _digits("В две тысячи двадцать пятом около девяноста одного процента домохозяйств") == "В 2025 около 91% домохозяйств"
    assert _digits("В две тысячи двадцатом ЮНЕСКО") == "В 2020 ЮНЕСКО"
    assert _digits("около сорока метров.") == "около 40 метров."
    assert _digits("Пять фактов") == "5 фактов"


def test_with_digits_leaves_lone_ordinals_and_plain_words():
    assert _digits("Какой факт второго удивил") == "Какой факт второго удивил"
    assert _digits("один из них и тысячи людей") == "один из них и тысячи людей"
    assert _digits("два, три") == "2, 3"
    assert _digits("пять шесть") == "5 6"


def test_with_digits_spans_timing_of_all_words():
    merged = with_digits(_words_plain("две тысячи двадцать"))
    assert merged == [{"text": "2020", "start": 0.0, "end": 3.0}]


def test_srt_shifted_by_cards():
    tl = timed([2.0], [1.0])
    for sc, text in zip([s for c in tl["chapters"] for s in c["scenes"]], ["один", "два"]):
        sc["voiceover"] = text
    srt = _build_srt(tl)
    assert "00:00:03,000 --> 00:00:05,000\nодин" in srt
    assert srt.split("\n")[5].startswith("00:00:08,300")


def test_srt_shows_digits_and_no_dots():
    assert _cues("Пять фактов.") == ["5 фактов"]


def test_estimate_matches_measured_dmitry_pace():
    # пробный ролик: 255 слов заняли около 125 секунд
    assert estimate_sec(" ".join(["слово"] * 20)) == 10.0
