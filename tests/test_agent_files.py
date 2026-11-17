"""Проверки файлов агентов, команды и правил проекта."""
import re
from pathlib import Path

import pytest
import yaml

TOOLS = {"topic-scout": "WebSearch, WebFetch, Write, Bash", "outline-writer": "Read, WebSearch, WebFetch, Write",
         "scriptwriter": "Read, Write", "copywriter": "Read, Write", "fact-checker": "Read, WebSearch, WebFetch, Write",
         "visual-planner": "Read, Write, Bash", "illustrator": "Read, Write, Bash",
         "metadata-writer": "Read, Write", "qa-reviewer": "Read, Bash"}
MODELS = {"copywriter": "opus"}  # остальные агенты на sonnet
NARRATORS = ("friend", "ironist", "storyteller")
SKILL = Path(".claude/skills/make-video/SKILL.md")


def frontmatter(path: str) -> dict:
    lines = Path(path).read_text("utf-8").splitlines()
    assert lines[0].strip() == "---", f"{path}: нет YAML-шапки"
    end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    return yaml.safe_load("\n".join(lines[1:end]))


@pytest.mark.parametrize("name", TOOLS)
def test_agents_exist_with_their_model(name):
    fm = frontmatter(f".claude/agents/{name}.md")
    assert fm["name"] == name and fm["description"].strip() and fm["model"] == MODELS.get(name, "sonnet")
    assert [t.strip() for t in str(fm["tools"]).split(",")] == TOOLS[name].split(", ")


def test_skill_has_three_stops():
    text = SKILL.read_text("utf-8")
    assert all(f"СТОП {n}" in text for n in (1, 2, 3)) and text.count("waiting_human") >= 3


def test_skill_mentions_every_tool_command():
    text = SKILL.read_text("utf-8")
    for tool in ("doctor", "validate", "script_merge", "music_search", "graphics", "tts", "render", "cover", "metadata"):
        assert f"tools.{tool}" in text


def test_skill_commands_point_to_existing_tools():
    for path in [SKILL, *Path(".claude/agents").glob("*.md"), Path("CLAUDE.md"), Path("README.md")]:
        for mod in re.findall(r"python3 -m tools\.(\w+)", path.read_text("utf-8")):
            assert Path(f"tools/{mod}.py").exists(), f"{path}: tools.{mod}"


def test_skill_mentions_every_agent():
    text = SKILL.read_text("utf-8")
    assert all(name in text for name in TOOLS)


@pytest.mark.parametrize("name", TOOLS)
def test_no_vertical_or_reel_leftovers_in_agents(name):
    text = Path(f".claude/agents/{name}.md").read_text("utf-8").lower()
    assert not re.search(r"reels|tiktok|вертикальн|1080×1920|instagram", text)


def test_claude_md_forbids_reading_env():
    text = Path("CLAUDE.md").read_text("utf-8")
    assert "не читай" in text.lower() and ".env" in text


def test_settings_deny_env():
    assert "Read(./.env)" in Path(".claude/settings.json").read_text("utf-8")


def test_scriptwriter_has_no_numbered_facts_rule():
    assert "не нумеруй" in Path(".claude/agents/scriptwriter.md").read_text("utf-8").lower()


def test_skill_knows_stickman_format():
    text = SKILL.read_text("utf-8")
    assert all(w in text for w in ("--format", "illustrator", "СТОП 4", "tools.drawing", "tools.backgrounds"))


def test_scriptwriter_reads_format_file():
    assert "formats/" in Path(".claude/agents/scriptwriter.md").read_text("utf-8")


def test_illustrator_knows_every_item_and_rule():
    text = Path(".claude/agents/illustrator.md").read_text("utf-8")
    assert all(w in text for w in ("tools.backgrounds", "tools.graphics", "tools.drawing", "assets/drawing/props", "эпох"))


@pytest.mark.parametrize("path", ["formats/stickman-joke.md", "formats/stickman-mystery.md",
                                  ".claude/agents/scriptwriter.md"])
def test_stated_line_length_fits_the_validator(path):
    assert "10–15 слов" in Path(path).read_text("utf-8")


def test_skill_splits_long_line_inside_format_without_visual_planner():
    text = SKILL.read_text("utf-8")
    assert "Реплика длиннее лимита" in text and "только для новых сцен" in text


def test_qa_sheet_survives_stream_changes_between_chapters():
    # Смена свойств кадра на границе глав пересоздаёт фильтры, и tile теряет накопленные кадры.
    text = Path(".claude/agents/qa-reviewer.md").read_text(encoding="utf-8")
    assert '-reinit_filter 0 -i "RUN/final.mp4" -vf "fps=1/10' in text


@pytest.mark.parametrize("name", NARRATORS)
def test_narrator_file_has_every_section(name):
    text = Path(f"narrators/{name}.md").read_text("utf-8")
    assert text.startswith("# ")
    assert all(f"## {section}" in text for section in ("Кто это", "Как говорит", "Чего не делает", "Пример"))


def test_skill_asks_for_narrator_before_the_work_starts():
    text = SKILL.read_text("utf-8")
    assert "--narrator" in text.split("## 0.")[0], "параметр описан в начале команды"
    prep = text.split("## 0.")[1].split("## 1.")[0]
    assert "narrators/" in prep and "RUN/narrator.md" in prep and "Жди ответа" in prep


def test_copywriter_runs_between_scriptwriter_and_merge():
    section = SKILL.read_text("utf-8").split("## 3.")[1].split("## СТОП 3")[0]
    assert section.index("scriptwriter") < section.index("copywriter") < section.index("tools.script_merge")
    assert section.index("copywriter") < section.index("fact-checker")


def test_every_script_fix_goes_back_through_copywriter():
    text = SKILL.read_text("utf-8")
    assert "copywriter" in text.split("## СТОП 3")[1].split("## 4.")[0]


def test_copywriter_keeps_facts_and_structure():
    text = Path(".claude/agents/copywriter.md").read_text("utf-8")
    assert all(w in text for w in ("RUN/narrator.md", "brand.md", "formats/", "voiceover", "research.md",
                                   "on_screen", "10–15 слов", "16–28 слов", "источники расходятся",
                                   "цифры не превращай в слова", "не придумывай", "считай год за 4 слова"))
    assert all(w in text for w in ("Согласись", "Но есть подвох", "Давай разделим", "Дальше по порядку"))


def test_scriptwriter_keeps_copywriter_text_on_fixes():
    assert "copywriter" in Path(".claude/agents/scriptwriter.md").read_text("utf-8")


def test_docs_know_copywriter():
    claude = Path("CLAUDE.md").read_text("utf-8")
    assert all(w in claude for w in ("copywriter", "narrators/", "--narrator", "model: opus"))
    assert "--narrator" in Path("README.md").read_text("utf-8")


def test_painted_story_format_rules():
    text = Path("formats/painted-story.md").read_text("utf-8")
    assert all(w in text for w in ("собирательн", "до 20 слов", "number", "sources.md", "кредит"))


def test_skill_knows_painted_story():
    text = SKILL.read_text("utf-8")
    for word in ("painted-story", "tools.paint", "--engine", "--cast"):
        assert word in text


def test_skill_asks_format_and_lists_every_format():
    import yaml
    text = SKILL.read_text("utf-8")
    assert "Нет `--format` — сначала спроси формат" in text
    formats = yaml.safe_load(Path("config.yaml").read_text("utf-8"))["formats"]
    for name in formats:
        assert f"`{name}`" in text, name
        assert Path("formats", f"{name}.md").is_file(), name


def test_illustrator_knows_painting():
    text = Path(".claude/agents/illustrator.md").read_text("utf-8")
    for word in ("painting", "--cast-new", "--ref", "number", "--scenes"):
        assert word in text


def test_metadata_writer_mentions_composite_heroes():
    text = Path(".claude/agents/metadata-writer.md").read_text("utf-8")
    assert "painted-story" in text and "собирательные" in text


def test_repaint_chain_is_set_paint_graphics_sheets():
    ill = Path(".claude/agents/illustrator.md").read_text("utf-8")
    pos = [ill.index(x) for x in ("--set <id> --type drawing --spec-file", "tools.paint --run \"RUN\" --engine ENGINE --scenes <id>",
                                  "tools.graphics --run \"RUN\"`;", "--sheets --scenes <id>")]
    assert pos == sorted(pos) and "ОДНУ сцену" in ill
    skill = SKILL.read_text("utf-8")
    assert "--cast CHANNEL --ids ID" in skill and "`max_scene_sec` (8 для стикмена, 10 для `painted-story` и `line-story`)" in skill and "лимита в 8 секунд" not in skill
    assert "⚠️" in skill and "только `cloudflare`" in skill


def test_illustrator_description_mentions_painted_story():
    assert "painted-story" in frontmatter(".claude/agents/illustrator.md")["description"]
