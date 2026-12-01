"""Keep the two SKILL.md copies identical (spec §2: copies, not symlinks).

Usage: python scripts/sync_skills.py   (from repo root)
Copies .agents/skills/experiment-tree-workflow/SKILL.md to .claude/skills/.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

SRC = Path(".agents/skills/experiment-tree-workflow/SKILL.md")
DST = Path(".claude/skills/experiment-tree-workflow/SKILL.md")


def main() -> int:
    root = Path.cwd()
    src = root / SRC
    if not src.is_file():
        print(f"sync_skills: missing {src}", file=sys.stderr)
        return 1
    dst = root / DST
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    print(f"sync_skills: {DST} <- {SRC}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
