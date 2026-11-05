"""Проверки файлов агентов, команды и правил проекта."""
import re
from pathlib import Path

import pytest
import yaml

TOOLS = {"topic-scout": "WebSearch, WebFetch, Write", "outline-writer": "Read, WebSearch, WebFetch, Write",
         "scriptwriter": "Read, Write", "fact-checker": "Read, WebSearch, WebFetch, Write",
         "visual-planner": "Read, Write, Bash", "illustrator": "Read, Write, Bash",
         "metadata-writer": "Read, Write", "qa-reviewer": "Read, Bash"}
SKILL = Path(".claude/skills/make-video/SKILL.md")


def frontmatter(path: str) -> dict:
    lines = Path(path).read_text("utf-8").splitlines()
    assert lines[0].strip() == "---", f"{path}: нет YAML-шапки"
    end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    return yaml.safe_load("\n".join(lines[1:end]))


@pytest.mark.parametrize("name", TOOLS)
def test_seven_agents_exist_with_sonnet(name):
    fm = frontmatter(f".claude/agents/{name}.md")
    assert fm["name"] == name and fm["description"].strip() and fm["model"] == "sonnet"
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
