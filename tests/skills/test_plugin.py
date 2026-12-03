"""The Claude plugin in plugins/pomodoro: manifests, skills (Agent Skills spec), and that every connector tool a
skill tells Claude to call really exists on our MCP server, with the arguments the skill uses.

No database or network needed. SkillSpector (security scan) runs separately: scripts/check_skills.py.
"""

import asyncio
import json
import re
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.nodb

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugins" / "pomodoro"
SKILLS = sorted(p.parent for p in (PLUGIN / "skills").glob("*/SKILL.md"))
NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
# `tool_name(arg, other)` or `tool_name` in a skill's text
TOOL_CALL = re.compile(r"`((?:get|save|plan|update|delete|list|review|search)(?:_[a-z]+)*)(?:\(([^)`]*)\))?`")


def frontmatter(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    assert m, f"{path}: needs YAML frontmatter between --- lines"
    return yaml.safe_load(m.group(1)), m.group(2)


@pytest.fixture(scope="module")
def tools() -> dict:
    """name → input schema properties, from the real MCP server."""
    from app.mcp_server import build
    listed = asyncio.run(build("https://pomodoro.example.com").list_tools())
    return {t.name: set((t.input_schema or {}).get("properties", {})) for t in listed}


def test_marketplace_lists_the_plugin():
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    assert NAME.match(market["name"]) and market["owner"]["name"]
    [entry] = market["plugins"]
    assert entry["name"] == "pomodoro" and (ROOT / entry["source"]).resolve() == PLUGIN


def test_plugin_manifest():
    m = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())
    assert m["name"] == "pomodoro" and re.fullmatch(r"\d+\.\d+\.\d+", m["version"])
    assert m["license"] == "MIT" and (PLUGIN / "LICENSE").exists()
    server = m["mcpServers"]["pomodoro"]
    assert server["type"] == "http" and server["url"].startswith("https://") and server["url"].endswith("/mcp")
    assert m["homepage"].startswith("https://") and server["url"] == m["homepage"] + "/mcp"   # scripts/plugin_url.py keeps these in step


def test_there_are_skills():
    assert {p.name for p in SKILLS} >= {"focus-sessions", "study-coach", "study-setup", "weekly-review", "research-companion"}


@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: p.name)
def test_skill_follows_the_agent_skills_spec(skill):
    meta, body = frontmatter(skill / "SKILL.md")
    assert set(meta) <= {"name", "description", "license", "allowed-tools", "metadata", "compatibility"}, meta.keys()
    assert meta["name"] == skill.name and NAME.match(meta["name"]) and len(meta["name"]) <= 64
    desc = meta["description"]
    assert isinstance(desc, str) and 50 <= len(desc) <= 1024
    assert "<" not in desc and ">" not in desc                  # no tags in what the model sees before loading
    assert re.search(r"\bUse (when|for)\b", desc), "the description should say when to use the skill"
    assert len(body.splitlines()) <= 500 and body.strip().startswith("# ")


@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: p.name)
def test_skills_only_call_tools_that_exist(skill, tools):
    _, body = frontmatter(skill / "SKILL.md")
    calls = TOOL_CALL.findall(body)
    assert calls, "a Pomodoro skill should use the Pomodoro tools"
    for name, args in calls:
        assert name in tools, f"{skill.name} mentions `{name}`, which the connector doesn't have"
        for arg in filter(None, (a.strip().split("=")[0].strip() for a in args.split(","))):
            if re.fullmatch(r"[a-z_]+", arg):
                assert arg in tools[name], f"{skill.name}: `{name}` has no argument `{arg}` (it has {sorted(tools[name])})"


def test_every_write_tool_is_covered_by_some_skill(tools):
    text = "\n".join((s / "SKILL.md").read_text() for s in SKILLS)
    unused = sorted(t for t in tools if t.startswith(("save_", "plan_", "update_", "review_")) and f"`{t}" not in text)
    assert not unused, f"tools no skill explains: {unused}"


@pytest.mark.parametrize("path", [PLUGIN / "README.md", *(s / "SKILL.md" for s in SKILLS)], ids=lambda p: p.parent.name)
def test_relative_links_point_at_files_that_exist(path):
    for target in re.findall(r"\]\((?!https?://|mailto:|#)([^)#]+)", path.read_text()):
        assert (path.parent / target).exists(), f"{path.name}: broken link {target}"
