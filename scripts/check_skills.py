"""Security gate for the Claude plugin, with NVIDIA SkillSpector (https://github.com/NVIDIA/SkillSpector).

Scans two things, static analysis only (no LLM, no API key, same result every run):
  1. every skill in plugins/pomodoro/skills
  2. the Claude connector's tools as the model sees them: each MCP tool's name, description and parameters are
     written out as a small skill and scanned for tool poisoning (hidden instructions, Unicode tricks,
     parameter injection) and the other text patterns.

Fails (exit 1) when a scan didn't run to completion, didn't cover every file, found anything MEDIUM or worse, or
didn't end with the verdict SAFE. Reports go to reports/skillspector-*.{json,sarif} (CI uploads the SARIF).

SkillSpector runs from PATH if installed, otherwise through `uvx` at the pinned version below.
Usage: python scripts/check_skills.py
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLSPECTOR_VERSION = "2.13.8"
REPORTS = ROOT / "reports"
BLOCKING = {"MEDIUM", "HIGH", "CRITICAL"}


def skillspector_cmd() -> list[str]:
    exe = shutil.which("skillspector")
    if exe:
        return [exe]
    if shutil.which("uvx"):
        return ["uvx", "--python", "3.13", "--from", f"skillspector=={SKILLSPECTOR_VERSION}", "skillspector"]
    sys.exit(f"SkillSpector isn't installed: pip install skillspector=={SKILLSPECTOR_VERSION}  (or install uv)")


def export_mcp_tools(target: Path) -> int:
    """One folder per connector tool, with a SKILL.md holding exactly what the model is shown about it."""
    os.environ.setdefault("SECRET_KEY", "x" * 40)
    os.environ.setdefault("DATABASE_URL", "postgresql://scan@localhost/scan")      # never connected to
    sys.path.insert(0, str(ROOT))
    from app.mcp_server import INSTRUCTIONS, build
    tools = asyncio.run(build("https://pomodoro.example.com").list_tools())
    for t in tools:
        params = t.input_schema.get("properties", {}) if t.input_schema else {}
        lines = [f"- `{name}`: {spec.get('description', '')}".rstrip(": ") for name, spec in params.items()]
        folder = target / t.name.replace("_", "-")
        folder.mkdir()
        description = " ".join((t.description or "").split()).replace(":", " -")
        (folder / "SKILL.md").write_text(
            "---\n"
            f"name: {t.name.replace('_', '-')}\n"
            f"description: {json.dumps(description)}\n"
            "---\n\n"
            f"# {t.title or t.name}\n\n{t.description}\n\n## Parameters\n\n" + ("\n".join(lines) or "None.") + "\n",
            encoding="utf-8")
    server = target / "mcp-server-instructions"
    server.mkdir()
    (server / "SKILL.md").write_text("---\nname: mcp-server-instructions\ndescription: \"What the Pomodoro connector "
                                     "tells Claude when it connects.\"\n---\n\n# Server instructions\n\n" + INSTRUCTIONS + "\n",
                                     encoding="utf-8")
    return len(tools) + 1


def scan(label: str, path: Path, count: int) -> list[str]:
    REPORTS.mkdir(exist_ok=True)
    out = REPORTS / f"skillspector-{label}.json"
    base = [*skillspector_cmd(), "scan", str(path), "--recursive", "--no-llm", "--max-skills", str(max(count, 1))]
    proc = subprocess.run([*base, "--format", "json", "--output", str(out)], capture_output=True, text=True)
    # The same scan as SARIF, for GitHub code scanning (static analysis gives the same result every run).
    subprocess.run([*base, "--format", "sarif", "--output", str(REPORTS / f"skillspector-{label}.sarif")],
                   capture_output=True, text=True)
    if not out.exists():
        return [f"{label}: SkillSpector didn't produce a report (exit {proc.returncode}):\n{proc.stderr[-2000:]}"]
    report = json.loads(out.read_text())
    problems = []
    if not report.get("execution_successful"):
        problems.append(f"{label}: the scan didn't complete")
    if report.get("skill_count") != count:
        problems.append(f"{label}: scanned {report.get('skill_count')} of {count} skills")
    completeness = report.get("analysis_completeness", {})
    if not completeness.get("is_complete"):
        problems.append(f"{label}: not every file was fully inspected ({completeness.get('coverage_percent')}%)")
    for skill in report.get("skills", []):
        for issue in skill.get("issues", []):
            sev = str(issue.get("severity", "")).upper()
            if sev in BLOCKING:
                where = issue.get("location") or {}
                line = where.get("start_line") if isinstance(where, dict) else None
                problems.append(f"{label}/{skill['name']}: {sev} {issue.get('id', '')} {issue.get('category', '')}: "
                                f"{str(issue.get('finding', ''))[:120]!r}" + (f" (line {line})" if line else ""))
    if report.get("risk_recommendation") != "SAFE":
        problems.append(f"{label}: verdict {report.get('risk_recommendation')} (risk {report.get('max_risk_score')})")
    print(f"{label}: {report.get('skill_count')} scanned, verdict {report.get('risk_recommendation')}, "
          f"risk {report.get('max_risk_score')}, coverage {completeness.get('coverage_percent')}%")
    return problems


def main() -> int:
    skills = ROOT / "plugins" / "pomodoro" / "skills"
    problems = scan("skills", skills, len(list(skills.glob("*/SKILL.md"))))
    with tempfile.TemporaryDirectory() as tmp:
        n = export_mcp_tools(Path(tmp))
        problems += scan("connector-tools", Path(tmp), n)
    if problems:
        print("\nSkillSpector found problems:\n  " + "\n  ".join(problems))
        return 1
    print("SkillSpector: all clear.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
