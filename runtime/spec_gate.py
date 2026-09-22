"""Fail the version loop if comprehension artifacts are incomplete."""

from pathlib import Path
import re


def validate_comprehension_artifacts(work_dir: str) -> list[str]:
    """Return a list of error strings; empty means the spec gate passed."""
    root = Path(work_dir)
    errors = []

    list_md = root / "list.md"
    if not list_md.exists():
        errors.append("missing list.md")
    else:
        text = list_md.read_text(encoding="utf-8", errors="replace")
        unread = [
            ln.strip()
            for ln in text.splitlines()
            if "(unread)" in ln or "（未阅读）" in ln
        ]
        if unread:
            errors.append(f"list.md still has {len(unread)} unread file(s)")

    overview = root / "FuncSpec" / "overview.md"
    if not overview.exists():
        errors.append("missing FuncSpec/overview.md")

    pages = root / "FuncSpec" / "pages"
    page_files = list(pages.glob("*.md")) if pages.is_dir() else []
    if not page_files:
        errors.append("missing FuncSpec/pages/*.md")

    devspec = root / "DevSpec.md"
    if not devspec.exists():
        errors.append("missing DevSpec.md")
    else:
        text = devspec.read_text(encoding="utf-8", errors="replace")
        if not re.search(r"^##\s+V1\.0\b", text, re.M):
            errors.append("DevSpec.md has no '## V1.0' section")

    return errors
