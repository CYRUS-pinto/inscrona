"""Validate OpenCode skill structure (SKILL.md frontmatter, naming, triggers).

Usage:
    python scripts/skills_lint.py [skill_dir ...]

With no args, scans project skill roots: .opencode/skills, .claude/skills,
.agents/skills. Exit 0 = pass, 1 = errors, 2 = warnings only.
Stdlib only.
"""

import re
import sys
from pathlib import Path

NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
TRIGGER_HINTS = ("when", "use for", "use when", "trigger", "use this")
SKILL_ROOTS = [".opencode/skills", ".claude/skills", ".agents/skills"]

errors: list[str] = []
warnings: list[str] = []


def err(msg: str) -> None:
    errors.append(msg)
    print(f"ERROR: {msg}")


def warn(msg: str) -> None:
    warnings.append(msg)
    print(f"WARN:  {msg}")


def parse_frontmatter(text: str) -> tuple[dict[str, str], int]:
    """Return (fields, body_start_line). Minimal YAML-subset parser."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, 0
    fields: dict[str, str] = {}
    for i, line in enumerate(lines[1:], start=2):
        if line.strip() == "---":
            return fields, i
        if ":" in line and not line.startswith((" ", "\t")):
            key, _, value = line.partition(":")
            fields[key.strip()] = value.strip().strip("\"'")
    return {}, 0  # no closing fence found


def lint_skill(skill_dir: Path) -> None:
    label = skill_dir.as_posix()
    md = skill_dir / "SKILL.md"
    if not md.is_file():
        err(f"{label}: missing SKILL.md (must be all caps)")
        return
    text = md.read_text(encoding="utf-8", errors="replace")
    front, _ = parse_frontmatter(text)
    if not front:
        err(f"{label}: missing or unparsable YAML frontmatter (need --- block)")
        return

    name = front.get("name", "")
    desc = front.get("description", "")
    if not name:
        err(f"{label}: frontmatter missing required 'name'")
    else:
        if name != skill_dir.name:
            err(f"{label}: name '{name}' must match directory '{skill_dir.name}'")
        if not (1 <= len(name) <= 64) or not NAME_RE.match(name):
            err(f"{label}: name '{name}' must match ^[a-z0-9]+(-[a-z0-9]+)*$ (1-64 chars)")
    if not desc:
        err(f"{label}: frontmatter missing required 'description'")
    else:
        if not (1 <= len(desc) <= 1024):
            err(f"{label}: description must be 1-1024 chars (got {len(desc)})")
        if not any(h in desc.lower() for h in TRIGGER_HINTS):
            warn(f"{label}: description lacks trigger clause (add 'Use when ...')")

    body = text.split("---", 2)[-1] if text.startswith("---") else text
    if len(body.splitlines()) < 5:
        warn(f"{label}: body looks thin (<5 lines), add usage guidance")
    for abs_hint in ("C:\\Users", "C:/Users", "/home/", "/Users/"):
        if abs_hint in body:
            warn(f"{label}: body contains absolute path '{abs_hint}' (breaks portability)")
            break


def collect(targets: list[str]) -> list[Path]:
    if targets:
        return [Path(t) for t in targets if Path(t).is_dir()]
    found: list[Path] = []
    for root in SKILL_ROOTS:
        rp = Path(root)
        if rp.is_dir():
            found.extend(sorted(p for p in rp.iterdir() if p.is_dir()))
    return found


def main(argv: list[str]) -> int:
    skills = collect(argv)
    if not skills:
        print("skills-lint: no skills found (checked .opencode/skills, .claude/skills, .agents/skills)")
        return 0
    for s in skills:
        lint_skill(s)
    print(f"\nskills-lint: {len(skills)} skill(s), {len(errors)} error(s), {len(warnings)} warning(s)")
    if errors:
        return 1
    return 2 if warnings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
