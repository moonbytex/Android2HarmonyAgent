"""Filesystem tools: read / write / glob / grep / edit."""

import base64
import fnmatch
import json as _json
import re
from collections import defaultdict
from pathlib import Path

_IMAGE_MIME_MAP = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}

EXCLUDE_DIRS = {
    ".git", ".svn", "node_modules", "build", "dist",
    ".gradle", "gradle", ".idea", "captures",
    "oh_modules", ".ohpm", ".hvigor", ".preview", ".cxx",
    "_runs",
}

# Never searchable, even if the glob pattern names the directory.
PROTECTED_DIRS = {"_runs"}
_UNREAD_MARKERS = ("（未阅读）", "(unread)")


def resolve_path(path: str, work_dir: str) -> Path:
    p = Path(path)
    if p.is_absolute():
        return p
    return (Path(work_dir) / p).resolve()


def is_android_tree(path: Path) -> bool:
    return any(part.lower().endswith("_android") for part in Path(path).resolve().parts)


def is_runs_tree(path: Path) -> bool:
    return any(part == "_runs" for part in Path(path).resolve().parts)


def refuse_runs(path: Path) -> str:
    return f"Error: refusing to access experiment logs under _runs/: {path}"


def _is_image_file(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in _IMAGE_MIME_MAP


def _read_image(path: Path) -> dict:
    mime_type = _IMAGE_MIME_MAP.get(path.suffix.lower())
    with open(path, "rb") as f:
        image_data = f.read()
    return {
        "type": "image",
        "mime": mime_type,
        "data": base64.b64encode(image_data).decode("utf-8"),
        "path": str(path),
    }


def _update_list_md(read_files: list[str], work_dir: str):
    list_md_path = resolve_path("list.md", work_dir)
    if not list_md_path.exists():
        return
    try:
        content = list_md_path.read_text(encoding="utf-8")
        lines = content.split("\n")
        updated = False
        for fp in read_files:
            fp = fp.strip()
            if not fp:
                continue
            fp_norm = fp.replace("\\", "/")
            for i, line in enumerate(lines):
                stripped = line.strip()
                if not stripped.startswith("- "):
                    continue
                item = stripped[2:].strip()
                unread_marker = next((m for m in _UNREAD_MARKERS if item.endswith(m)), "")
                if not unread_marker:
                    continue
                list_path = item[: -len(unread_marker)].strip().replace("\\", "/")
                if fp_norm == list_path or fp_norm.endswith("/" + list_path):
                    lines[i] = line.replace(unread_marker, "")
                    updated = True
                    break
        if updated:
            list_md_path.write_text("\n".join(lines), encoding="utf-8")
    except Exception:
        pass


def tool_read(
    file_path: str = "",
    offset: int = 0,
    limit: int = 500,
    file_paths=None,
    work_dir: str = ".",
    update_list_md: bool = False,
):
    normalized_paths: list[str] = []
    if file_paths is not None:
        if isinstance(file_paths, str):
            try:
                parsed = _json.loads(file_paths)
                if isinstance(parsed, list):
                    normalized_paths.extend(str(p) for p in parsed)
                else:
                    normalized_paths.append(str(parsed))
            except (_json.JSONDecodeError, ValueError):
                normalized_paths.append(file_paths)
        elif isinstance(file_paths, list):
            normalized_paths.extend(str(p) for p in file_paths)
        else:
            normalized_paths.append(str(file_paths))
    if file_path:
        normalized_paths.append(file_path)
    if not normalized_paths:
        return "Error: No file path specified. Provide either `file_path` or `file_paths`."

    results = []
    image_results = {}
    read_files: list[str] = []

    for fp in normalized_paths:
        fp = fp.strip()
        if not fp:
            continue
        p = resolve_path(fp, work_dir)
        if is_runs_tree(p):
            results.append(f"--- {fp} ---\n{refuse_runs(p)}")
            continue
        if not p.exists():
            results.append(f"--- {fp} ---\nError: File not found: {fp}")
            continue
        if not p.is_file():
            results.append(f"--- {fp} ---\nError: Not a file: {fp}")
            continue
        if _is_image_file(p):
            image_results[fp] = _read_image(p)
            read_files.append(fp)
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
            lines = text.splitlines()
            if offset < 0:
                offset = 0
            use_limit = limit if limit > 0 else len(lines)
            if use_limit < len(lines) - offset and limit > 0:
                slice_lines = lines[offset: offset + use_limit]
                numbered = "\n".join(f"{i + offset + 1}\t{l}" for i, l in enumerate(slice_lines))
                numbered += (
                    f"\n\n... (showing {use_limit} of {len(lines)} lines; "
                    "pass a larger limit or another offset to continue)"
                )
            else:
                slice_lines = lines[offset: offset + use_limit] if limit > 0 else lines[offset:]
                numbered = "\n".join(f"{i + offset + 1}\t{l}" for i, l in enumerate(slice_lines))
            if len(normalized_paths) > 1:
                results.append(f"--- {fp} ---\n{numbered}")
            else:
                results.append(numbered)
            read_files.append(fp)
        except Exception as e:
            results.append(f"--- {fp} ---\nError reading file: {e}")

    if read_files and update_list_md:
        _update_list_md(read_files, work_dir)

    if image_results:
        output: list = list(results)
        for fp, img in image_results.items():
            output.append(f"--- {fp} ---")
            output.append(img)
        return output

    if not results:
        return "Error: No valid files found in the provided paths."
    return "\n\n".join(results)


def tool_write(file_path: str, content: str, work_dir: str = ".") -> str:
    try:
        p = resolve_path(file_path, work_dir)
        if is_runs_tree(p):
            return refuse_runs(p)
        if is_android_tree(p):
            return f"Error: refusing to write inside the Android project tree: {p}"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return f"Successfully wrote {len(content)} bytes to {p}"
    except Exception as e:
        return f"Error writing file: {e}"


def tool_edit(
    file_path: str,
    old_string: str,
    new_string: str,
    work_dir: str = ".",
    replace_all: bool = False,
) -> str:
    try:
        p = resolve_path(file_path, work_dir)
        if is_runs_tree(p):
            return refuse_runs(p)
        if is_android_tree(p):
            return f"Error: refusing to edit inside the Android project tree: {p}"
        if not p.exists():
            return f"Error: File not found: {file_path}"
        text = p.read_text(encoding="utf-8")
        count = text.count(old_string)
        if count == 0:
            return f"Error: old_string not found in {file_path}"
        if replace_all:
            new_text = text.replace(old_string, new_string)
        else:
            if count > 1:
                return (
                    f"Error: old_string appears {count} times in {file_path}. "
                    "Use replace_all=true or make old_string more specific."
                )
            new_text = text.replace(old_string, new_string, 1)
        p.write_text(new_text, encoding="utf-8")
        return f"Successfully edited {p} ({count if replace_all else 1} occurrence(s) replaced)"
    except Exception as e:
        return f"Error editing file: {e}"


def tool_glob(
    pattern: str,
    path: str = ".",
    work_dir: str = ".",
    max_results: int = 500,
    collapse_threshold: int = 10,
) -> str:
    try:
        root = resolve_path(path, work_dir)
        if is_runs_tree(root):
            return refuse_runs(root)
        if not root.exists():
            return f"Error: Directory not found: {path}"

        pattern_parts = set(pattern.replace("\\", "/").split("/"))
        effective_exclude = (EXCLUDE_DIRS - pattern_parts) | PROTECTED_DIRS
        artifact_extensions = {".hap", ".apk", ".aar", ".jar", ".so", ".dll", ".exe"}
        if pattern.startswith("**/") and any(pattern.endswith(ext) for ext in artifact_extensions):
            effective_exclude = {d for d in effective_exclude if d not in {"build", "dist", ".gradle", "gradle"}}

        matches = []
        for p in root.glob(pattern):
            if p.is_file():
                if is_runs_tree(p):
                    continue
                parts = set(p.parts)
                if not parts & effective_exclude:
                    try:
                        rel = p.relative_to(root)
                    except ValueError:
                        rel = p
                    matches.append(str(rel))

        matches.sort(key=lambda x: (x.replace("\\", "/").count("/"), x.lower().replace("\\", "/")))
        if not matches:
            return f"No files matched pattern '{pattern}' in {path}"

        enable_collapse = len(matches) > 200

        def _split_path(rel_path: str) -> tuple[str, str]:
            normalized = rel_path.replace("\\", "/")
            if "/" in normalized:
                dir_part, filename = normalized.rsplit("/", 1)
                return dir_part, filename
            return "", rel_path

        dir_ext_groups: dict[tuple[str, str], list[str]] = defaultdict(list)
        for rel_path in matches:
            dir_part, filename = _split_path(rel_path)
            ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
            dir_ext_groups[(dir_part, ext)].append(rel_path)

        output_lines = []
        seen_collapsed: set[tuple[str, str]] = set()
        for rel_path in matches:
            dir_part, filename = _split_path(rel_path)
            ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
            key = (dir_part, ext)
            group = dir_ext_groups[key]
            if enable_collapse and len(group) > collapse_threshold:
                if key not in seen_collapsed:
                    seen_collapsed.add(key)
                    remaining = len(group) - 1
                    suffix = f".{ext} files" if ext else "files"
                    output_lines.append(f"{group[0]}  (+{remaining} more {suffix})")
            else:
                output_lines.append(rel_path)

        if len(output_lines) >= max_results:
            return f"(Showing first {max_results} results)\n" + "\n".join(output_lines[:max_results])
        return "\n".join(output_lines)
    except Exception as e:
        return f"Error in glob: {e}"


def tool_grep(
    pattern: str,
    path: str = ".",
    glob: str = "*",
    type: str = "",
    output_mode: str = "content",
    case_sensitive: bool = False,
    max_results: int = 100,
    work_dir: str = ".",
) -> str:
    try:
        root = resolve_path(path, work_dir)
        if is_runs_tree(root):
            return refuse_runs(root)
        if not root.exists():
            return f"Error: Path not found: {path}"

        flags = 0 if case_sensitive else re.IGNORECASE
        regex = re.compile(pattern, flags)
        results = []
        file_matches = []
        file_counts: dict[str, int] = {}

        def _rel(entry: Path) -> str:
            try:
                return str(entry.relative_to(root)) if root.is_dir() else entry.name
            except ValueError:
                return str(entry)

        def _search_file(file_path: Path):
            if glob != "*":
                if not fnmatch.fnmatch(file_path.name, glob):
                    return
            if type:
                type_ext_map = {
                    "py": ".py", "ts": ".ts", "tsx": ".tsx", "js": ".js",
                    "java": ".java", "kt": ".kt", "xml": ".xml",
                    "html": ".html", "css": ".css", "json": ".json",
                    "md": ".md", "yaml": ".yaml", "yml": ".yml",
                    "ets": ".ets",
                }
                ext = type_ext_map.get(type, "." + type)
                if not file_path.name.endswith(ext):
                    return
            try:
                text = file_path.read_text(encoding="utf-8", errors="replace")
                for i, line in enumerate(text.splitlines(), 1):
                    if regex.search(line):
                        if output_mode == "files_with_matches":
                            file_matches.append(_rel(file_path))
                            return
                        if output_mode == "count":
                            rel = _rel(file_path)
                            file_counts[rel] = file_counts.get(rel, 0) + 1
                        else:
                            results.append((_rel(file_path), i, line.strip()))
            except Exception:
                pass

        def _walk_dir(d: Path):
            for entry in sorted(d.iterdir()):
                if entry.is_file():
                    _search_file(entry)
                    if output_mode == "files_with_matches" and len(file_matches) >= max_results:
                        return
                elif entry.is_dir() and entry.name not in EXCLUDE_DIRS and not is_runs_tree(entry):
                    _walk_dir(entry)

        if root.is_file():
            _search_file(root)
        else:
            _walk_dir(root)

        if output_mode == "files_with_matches":
            unique = list(dict.fromkeys(file_matches))
            if not unique:
                return f"No files matched pattern '{pattern}'"
            header = f"Files with matches ({len(unique)}):"
            if len(unique) >= max_results:
                return f"{header}\n(Showing first {max_results} results)\n" + "\n".join(unique[:max_results])
            return header + "\n" + "\n".join(unique)
        if output_mode == "count":
            if not file_counts:
                return f"No matches for pattern '{pattern}'"
            lines = [f"{name}:{n}" for name, n in file_counts.items()]
            if len(lines) >= max_results:
                return f"(Showing first {max_results} results)\n" + "\n".join(lines[:max_results])
            return "\n".join(lines)
        if not results:
            return f"No matches for pattern '{pattern}'"
        return "\n".join(f"{f}:{i}: {line}" for f, i, line in results[:max_results])
    except Exception as e:
        return f"Error in grep: {e}"


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read",
            "description": (
                "Purpose: Read a local text or image file. Images are returned as multimodal "
                "content for visual analysis. When to use: inspect Android sources, specs, "
                "HarmonyOS code, or Android screenshots. Caveats: default 500 lines per text "
                "file — use offset/limit for large files. `file_paths` batches multiple files. "
                "Do not read `_runs/` (experiment logs). "
                "Do not use this to screenshot the emulator; use `deveco_ui` instead."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Single file path, relative to work_dir or absolute."},
                    "file_paths": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Batch of file paths.",
                    },
                    "offset": {"type": "integer", "description": "Start line (0-based, default 0). Ignored for images."},
                    "limit": {"type": "integer", "description": "Max lines per file (default 500). Ignored for images."},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write",
            "description": (
                "Purpose: Write a text file, creating parent directories. "
                "When to use: create specs or HarmonyOS source files. "
                "Caveats: writing inside `*_Android/` or `_runs/` is rejected. Prefer `edit` for small patches."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["file_path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "glob",
            "description": (
                "Purpose: Find files by glob pattern. When to use: explore project layout. "
                "Caveats: skips build/dependency dirs and always skips `_runs/`. "
                "Results are breadth-first and may collapse crowded directories."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Glob pattern, e.g. '**/*.kt'."},
                    "path": {"type": "string", "description": "Search root relative to work_dir (default '.')."},
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "grep",
            "description": (
                "Purpose: Regex search in files. When to use: find symbols, strings, or markers "
                "such as '(unread)'. Caveats: skips build/dependency dirs and `_runs/`. "
                "output_mode: content | files_with_matches | count."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string"},
                    "path": {"type": "string"},
                    "glob": {"type": "string"},
                    "type": {"type": "string"},
                    "output_mode": {
                        "type": "string",
                        "enum": ["content", "files_with_matches", "count"],
                        "description": (
                            "content: matching lines (default). "
                            "files_with_matches: file paths only. "
                            "count: per-file totals as path:N (not line numbers)."
                        ),
                    },
                    "case_sensitive": {"type": "boolean"},
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit",
            "description": (
                "Purpose: Exact string replacement in a file. When to use: small targeted edits. "
                "Caveats: fails if old_string is missing or not unique unless replace_all=true. "
                "Editing `*_Android/` is rejected."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {"type": "string"},
                    "old_string": {"type": "string"},
                    "new_string": {"type": "string"},
                    "replace_all": {"type": "boolean"},
                },
                "required": ["file_path", "old_string", "new_string"],
            },
        },
    },
]
