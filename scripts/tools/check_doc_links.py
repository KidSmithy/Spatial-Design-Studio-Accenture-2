"""Check relative links, image embeds and file:/// links in the repo's markdown files.

Usage:
    python scripts/tools/check_doc_links.py            # check all .md files
    python scripts/tools/check_doc_links.py docs README.md
Exit code is 1 if any problem is found.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[2]
SKIP_DIRS = {"node_modules", "venv", ".venv", ".git", ".agents", "__pycache__", ".playwright-mcp"}
LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
FENCE_RE = re.compile(r"^\s*(```|~~~)")


def iter_md(targets: list[str]):
    bases = [ROOT / t for t in targets] if targets else [ROOT]
    for base in bases:
        files = [base] if base.is_file() else base.rglob("*.md")
        for p in files:
            if not SKIP_DIRS.intersection(p.relative_to(ROOT).parts):
                yield p


def check(md: Path) -> list[str]:
    problems = []
    in_fence = False
    for n, line in enumerate(md.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        for target in LINK_RE.findall(line):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            if target.startswith("file:"):
                problems.append(f"{md.relative_to(ROOT)}:{n}: absolute file link: {target[:90]}")
                continue
            path = unquote(target.split("#", 1)[0])
            if not path:
                continue
            dest = (ROOT / path.lstrip("/")) if path.startswith("/") else (md.parent / path)
            if not dest.exists():
                problems.append(f"{md.relative_to(ROOT)}:{n}: broken link: {target[:90]}")
    return problems


def main() -> int:
    problems = [p for md in iter_md(sys.argv[1:]) for p in check(md)]
    for p in problems:
        print(p)
    print(f"\n{len(problems)} problem(s) found")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
