from typing import Optional
import subprocess
from pathlib import Path
import base64
import re


def _resolve(path: str, work_dir: str) -> Path:
    """Resolve a file path relative to work_dir."""
    p = Path(path)
    if p.is_absolute():
        return p
    return (Path(work_dir) / p).resolve()


def _update_list_md(read_files: list[str], work_dir: str):
    """Remove the "（未阅读）" marker from list.md for each successfully read file.

    Uses suffix matching: a read path like
      "Landing/Landing_Android/app/src/main/java/com/example/Foo.kt"
    matches a list.md entry like
      "- app/src/main/java/com/example/Foo.kt（未阅读）"
    because the list.md path is a suffix of the full read path.
    """
    list_md_path = _resolve("list.md", work_dir)
    if not list_md_path.exists():
        return
    try:
        content = list_md_path.read_text(encoding="utf-8")
        # Parse list.md lines once — modifications accumulate across all read files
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
                # Extract path from "- xxx（未阅读）" format
                item = stripped[2:].strip()
                if not item.endswith("（未阅读）"):
                    continue
                list_path = item.replace("（未阅读）", "").strip()
                list_path_norm = list_path.replace("\\", "/")

                # Suffix match: read path ends with the list.md path
                # print("fp_norm:", fp_norm)
                # print("list_path_norm:", list_path_norm)
                if fp_norm == list_path_norm or fp_norm.endswith("/" + list_path_norm):
                    lines[i] = line.replace("（未阅读）", "")
                    updated = True
                    break

        if updated:
            list_md_path.write_text("\n".join(lines), encoding="utf-8")
    except Exception:
        pass


def _tool_read(file_path: str = "", offset: int = 0, limit: int = 500, file_paths=None, work_dir: str = ".") -> str:
    """Read one or more files from the local filesystem.

    Use `file_paths` (list) to read multiple files at once,
    or `file_path` (string) for a single file.

    Automatically updates list.md by removing "(未阅读)" marker
    for each successfully read file.
    """
    # Normalize file_paths: handle cases where LLM sends it as a string or single item
    normalized_paths: list[str] = []
    if file_paths is not None:
        if isinstance(file_paths, str):
            # LLM may send array as JSON string
            import json as _json
            try:
                parsed = _json.loads(file_paths)
                if isinstance(parsed, list):
                    normalized_paths.extend(str(p) for p in parsed)
                else:
                    normalized_paths.append(str(parsed))
            except (_json.JSONDecodeError, ValueError):
                # Treat as a single path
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
    # Collect successfully read files for list.md update
    read_files: list[str] = []

    for fp in normalized_paths:
        fp = fp.strip()
        if not fp:
            continue
        p = _resolve(fp, work_dir)
        if not p.exists():
            results.append(f"--- {fp} ---\nError: File not found: {fp}")
            continue
        if not p.is_file():
            results.append(f"--- {fp} ---\nError: Not a file: {fp}")
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
            lines = text.splitlines()
            if offset < 0:
                offset = 0
            if limit <= 0:
                limit = len(lines)
            slice_lines = lines[offset: offset + limit]
            numbered = "\n".join(f"{i + offset + 1}\t{l}" for i, l in enumerate(slice_lines))
            if len(normalized_paths) > 1:
                results.append(f"--- {fp} ---\n{numbered}")
            else:
                results.append(numbered)
            read_files.append(fp)
        except Exception as e:
            results.append(f"--- {fp} ---\nError reading file: {e}")

    # Auto-update list.md: remove "(未阅读)" marker for each successfully read file
    # print("read_files:", read_files)
    if read_files:
        _update_list_md(read_files, work_dir)

    if not results:
        return "Error: No valid files found in the provided paths."
    return "\n\n".join(results)


def _tool_write(file_path: str, content: str, work_dir: str = ".") -> str:
    """Write a file to the local filesystem. Matches my built-in Write tool."""
    try:
        p = _resolve(file_path, work_dir)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return f"Successfully wrote {len(content)} bytes to {p}"
    except Exception as e:
        return f"Error writing file: {e}"


def _tool_glob(pattern: str, path: str = ".", work_dir: str = ".", max_results: int = 500, collapse_threshold: int = 10) -> str:
    """Fast file pattern matching. Matches my built-in Glob tool.

    Args:
        pattern: Glob pattern (e.g. '**/*.java', 'src/**/*.ts')
        path: Root directory to search from (default '.')
        work_dir: Working directory for resolving relative paths
        max_results: Maximum number of results to return (default 500)
        collapse_threshold: When a dir has more files of the same extension, collapse them (default 10)
    """
    from pathlib import Path
    try:
        root = _resolve(path, work_dir)
        if not root.exists():
            return f"Error: Directory not found: {path}"

        # Skip common build/dependency directories
        exclude_dirs = {
            ".git", ".svn", "node_modules", "build", "dist",
            ".gradle", "gradle", ".idea", "captures",
            "oh_modules", ".ohpm", ".hvigor", ".preview", ".cxx",
        }

        # Check if pattern explicitly includes any excluded directory
        pattern_parts = set(pattern.replace("\\", "/").split("/"))
        effective_exclude = exclude_dirs - pattern_parts

        # If searching for build artifacts (e.g., **/*.hap, **/*.apk), don't exclude build directories
        artifact_extensions = {'.hap', '.apk', '.aar', '.jar', '.so', '.dll', '.exe'}
        if pattern.startswith('**/') and any(pattern.endswith(ext) for ext in artifact_extensions):
            effective_exclude = {d for d in effective_exclude if d not in {'build', 'dist', '.gradle', 'gradle'}}

        matches = []
        for p in root.glob(pattern):
            if p.is_file():
                parts = set(p.parts)
                if not parts & effective_exclude:
                    try:
                        rel = p.relative_to(root)
                    except ValueError:
                        rel = p
                    matches.append(str(rel))

        # Sort: shallow first, then alphabetical (breadth-first overview)
        matches.sort(key=lambda x: (x.replace("\\", "/").count("/"), x.lower().replace("\\", "/")))

        if not matches:
            return f"No files matched pattern '{pattern}' in {path}"

        # Skip collapse logic if total match count is small enough
        enable_collapse = len(matches) > 200

        # Group by (directory, extension) to detect crowded groups within the SAME directory
        from collections import defaultdict

        def _split_path(rel_path: str) -> tuple[str, str]:
            """Cross-platform path split: returns (directory, filename)."""
            normalized = rel_path.replace("\\", "/")
            if "/" in normalized:
                dir_part, filename = normalized.rsplit("/", 1)
            else:
                return ("", rel_path)
            return (dir_part, filename)

        dir_ext_groups: dict[tuple[str, str], list[str]] = defaultdict(list)

        for rel_path in matches:
            dir_part, filename = _split_path(rel_path)
            if "." in filename:
                ext = filename.rsplit(".", 1)[-1].lower()
            else:
                ext = ""
            key = (dir_part, ext)
            dir_ext_groups[key].append(rel_path)

        # Collapse groups that exceed threshold, keep unique files as-is
        output_lines = []
        seen_collapsed: set[tuple[str, str]] = set()

        for rel_path in matches:
            dir_part, filename = _split_path(rel_path)
            if "." in filename:
                ext = filename.rsplit(".", 1)[-1].lower()
            else:
                ext = ""
            key = (dir_part, ext)
            group = dir_ext_groups[key]

            if enable_collapse and len(group) > collapse_threshold:
                if key not in seen_collapsed:
                    seen_collapsed.add(key)
                    remaining = len(group) - 1
                    if ext:
                        output_lines.append(f"{group[0]}  (+{remaining} more .{ext} files)")
                    else:
                        output_lines.append(f"{group[0]}  (+{remaining} more files)")
            else:
                output_lines.append(rel_path)

        if len(output_lines) >= max_results:
            return f"(Showing first {max_results} results)\n" + "\n".join(output_lines[:max_results])
        return "\n".join(output_lines)
    except Exception as e:
        return f"Error in glob: {e}"


def _tool_grep(
    pattern: str,
    path: str = ".",
    glob: str = "*",
    type: str = "",
    output_mode: str = "files_with_matches",
    case_sensitive: bool = False,
    max_results: int = 100,
    work_dir: str = ".",
) -> str:
    """Search file contents using regex. Matches my built-in Grep tool."""
    import re
    from pathlib import Path
    try:
        root = _resolve(path, work_dir)
        if not root.exists():
            return f"Error: Path not found: {path}"

        flags = 0
        if not case_sensitive:
            flags |= re.IGNORECASE
        regex = re.compile(pattern, flags)

        results = []
        file_matches = []

        def _rel(entry: Path) -> str:
            try:
                return str(entry.relative_to(root)) if root.is_dir() else entry.name
            except ValueError:
                return str(entry)

        def _search_file(file_path: Path):
            """Search a single file for pattern matches."""
            # Apply glob filter
            if glob != "*":
                import fnmatch
                if not fnmatch.fnmatch(file_path.name, glob):
                    return
            # Apply type filter
            if type:
                type_ext_map = {
                    "py": ".py", "ts": ".ts", "tsx": ".tsx", "js": ".js",
                    "java": ".java", "kt": ".kt", "xml": ".xml",
                    "html": ".html", "css": ".css", "json": ".json",
                    "md": ".md", "yaml": ".yaml", "yml": ".yml",
                    "go": ".go", "rs": ".rs", "c": ".c", "h": ".h",
                    "cpp": ".cpp", "hpp": ".hpp", "rb": ".rb",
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
                        elif output_mode == "count":
                            results.append((_rel(file_path), i))
                        else:  # content
                            results.append((_rel(file_path), i, line.strip()))
            except Exception:
                pass

        def _walk_dir(d: Path):
            for entry in sorted(d.iterdir()):
                if entry.is_file():
                    _search_file(entry)
                    if output_mode == "files_with_matches" and len(file_matches) >= max_results:
                        return
                elif entry.is_dir() and entry.name not in (
                    ".git", ".svn", "node_modules", "build", "dist",
                    ".gradle", "gradle", ".idea", "captures",
                    "oh_modules", ".ohpm", ".hvigor", ".preview", ".cxx",
                ):
                    _walk_dir(entry)

        if root.is_file():
            _search_file(root)
        else:
            _walk_dir(root)

        if output_mode == "files_with_matches":
            unique = list(dict.fromkeys(file_matches))
            if not unique:
                return f"No files matched pattern '{pattern}'"
            if len(unique) >= max_results:
                return f"(Showing first {max_results} results)\n" + "\n".join(unique[:max_results])
            return "\n".join(unique)
        elif output_mode == "count":
            if not results:
                return f"No matches for pattern '{pattern}'"
            return "\n".join(f"{f}:{c}" for f, c in results[:max_results])
        else:  # content
            if not results:
                return f"No matches for pattern '{pattern}'"
            return "\n".join(f"{f}:{i}: {line}" for f, i, line in results[:max_results])
    except Exception as e:
        return f"Error in grep: {e}"



def _tool_bash(command: str, timeout: int = 120, max_lines: int = 50, work_dir: str = ".") -> str:
    """Execute a shell command and return stdout/stderr.

    Output is automatically truncated to the first `max_lines` lines
    to avoid overwhelming the model with repetitive build output.
    """
    import sys
    try:
        wd = _resolve(".", work_dir)
        if sys.platform == "win32":
            result = subprocess.run(
                ["powershell", "-Command", command],
                cwd=str(wd),
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        else:
            result = subprocess.run(
                command,
                shell=True,
                cwd=str(wd),
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        out = ""
        if result.stdout:
            out += result.stdout
        if result.stderr:
            if out:
                out += "\n"
            out += result.stderr
        if not out and result.returncode == 0:
            out = "(command succeeded, no output)"
        out = out.strip()

        # Truncate output if it exceeds max_lines
        lines = out.splitlines()
        if len(lines) > max_lines:
            truncated = "\n".join(lines[:max_lines])
            out = f"{truncated}\n\n... (output truncated: showing first {max_lines} of {len(lines)} lines)"

        return out
    except subprocess.TimeoutExpired:
        return f"Error: Command timed out after {timeout}s"
    except Exception as e:
        return f"Error executing command: {e}"


def _tool_edit(file_path: str, old_string: str, new_string: str, work_dir: str = ".", replace_all: bool = False) -> str:
    """Perform exact string replacement in a file."""
    try:
        p = _resolve(file_path, work_dir)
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
                return f"Error: old_string appears {count} times in {file_path}. Use replace_all=true to replace all, or make old_string more specific."
            new_text = text.replace(old_string, new_string, 1)
        p.write_text(new_text, encoding="utf-8")
        return f"Successfully edited {p} ({count if replace_all else 1} occurrence(s) replaced)"
    except Exception as e:
        return f"Error editing file: {e}"


# ── find_component tool ──────────────────────────────────────────────────

def _dump_ui_tree(work_dir: str) -> dict:
    """Dump UI layout from HarmonyOS simulator and return parsed tree."""
    import json
    import re
    import time

    remote_path = "/data/local/tmp/tree.json"
    local_path = _resolve("tree.json", work_dir)

    def _run_cmd(cmd: str):
        import sys
        if sys.platform == "win32":
            result = subprocess.run(
                ["powershell", "-Command", cmd],
                cwd=str(_resolve(".", work_dir)),
                capture_output=True, text=True, timeout=30,
            )
        else:
            result = subprocess.run(
                cmd, shell=True,
                cwd=str(_resolve(".", work_dir)),
                capture_output=True, text=True, timeout=30,
            )
        return result.returncode, result.stdout, result.stderr

    # Dump UI layout
    ret, out, err = _run_cmd(f"hdc shell uitest dumpLayout -p {remote_path}")
    if ret != 0:
        raise RuntimeError(f"dumpLayout failed (ret={ret}): {err}")
    time.sleep(1)

    # Receive tree.json
    ret, out, err = _run_cmd(f'hdc file recv {remote_path} "{local_path}"')
    if ret != 0 or not local_path.exists():
        raise RuntimeError(f"file recv failed (ret={ret}): {err}")

    # Clean up remote file
    _run_cmd(f"hdc shell rm {remote_path}")

    try:
        with open(local_path, "r", encoding="utf-8") as f:
            return json.load(f)
    finally:
        a = 1
        # Clean up local file
        # if local_path.exists():
            # local_path.unlink()


def _parse_bounds(bounds_str: str):
    """Parse bounds string like '[0,0][1320,2856]' into (x1, y1, x2, y2)."""
    import re
    coords = re.findall(r"\d+", bounds_str)
    if len(coords) >= 4:
        return int(coords[0]), int(coords[1]), int(coords[2]), int(coords[3])
    return None


def _get_parent_type(parent_node: dict) -> str:
    """Extract parent node's type."""
    if parent_node is None:
        return ""
    attrs = parent_node.get("attributes", {})
    return attrs.get("type", "")


def _search_tree(node, text: str = None, hint: str = None, results: list = None, parent: dict = None):
    """Recursively search the UI tree for nodes matching text or hint (exact match)."""
    if results is None:
        results = []

    if isinstance(node, dict):
        attrs = node.get("attributes", {})
        node_text = attrs.get("text", "")
        node_hint = attrs.get("hint", "")
        node_type = attrs.get("type", "")
        node_bounds = attrs.get("bounds", "")

        matched = False
        match_field = ""
        match_value = ""

        if text is not None and node_text == text:
            matched = True
            match_field = "text"
            match_value = node_text
        elif hint is not None and node_hint == hint:
            matched = True
            match_field = "hint"
            match_value = node_hint

        if matched and node_bounds:
            parsed = _parse_bounds(node_bounds)
            if parsed:
                x1, y1, x2, y2 = parsed
                cx = (x1 + x2) // 2
                cy = (y1 + y2) // 2
                parent_type = _get_parent_type(parent)
                results.append({
                    "match_field": match_field,
                    "match_value": match_value,
                    "type": node_type,
                    "center_x": cx,
                    "center_y": cy,
                    "parent_type": parent_type,
                })

        # Recurse into children
        children = node.get("children", [])
        if isinstance(children, list):
            for child in children:
                _search_tree(child, text, hint, results, node)
        elif isinstance(children, dict):
            _search_tree(children, text, hint, results, node)

    elif isinstance(node, list):
        for item in node:
            _search_tree(item, text, hint, results, parent)

    return results


def _collect_interactive(node, results: list = None, parent: dict = None):
    """Recursively collect all interactive components (clickable/longClickable/checkable/scrollable)."""
    if results is None:
        results = []

    if isinstance(node, dict):
        attrs = node.get("attributes", {})
        node_type = attrs.get("type", "")
        node_text = attrs.get("text", "")
        node_hint = attrs.get("hint", "")
        node_bounds = attrs.get("bounds", "")
        clickable = attrs.get("clickable", "false") == "true"
        long_clickable = attrs.get("longClickable", "false") == "true"
        checkable = attrs.get("checkable", "false") == "true"
        scrollable = attrs.get("scrollable", "false") == "true"

        is_interactive = clickable or long_clickable or checkable or scrollable

        if is_interactive and node_bounds:
            parsed = _parse_bounds(node_bounds)
            if parsed:
                x1, y1, x2, y2 = parsed
                cx = (x1 + x2) // 2
                cy = (y1 + y2) // 2

                # Determine interactive type
                interactive_types = []
                if clickable:
                    interactive_types.append("clickable")
                if long_clickable:
                    interactive_types.append("longClickable")
                if checkable:
                    interactive_types.append("checkable")
                if scrollable:
                    interactive_types.append("scrollable")

                # Determine display text
                display = node_text if node_text else node_hint

                results.append({
                    "text": display,
                    "type": node_type,
                    "center_x": cx,
                    "center_y": cy,
                    "interactive_types": interactive_types,
                })

        # Recurse into children
        children = node.get("children", [])
        if isinstance(children, list):
            for child in children:
                _collect_interactive(child, results, node)
        elif isinstance(children, dict):
            _collect_interactive(children, results, node)

    elif isinstance(node, list):
        for item in node:
            _collect_interactive(item, results, parent)

    return results


def _tool_find_component(text: str = "", hint: str = "", action: str = "search", work_dir: str = ".") -> str:
    """Search for UI components in the HarmonyOS simulator."""
    try:
        tree = _dump_ui_tree(work_dir)
    except Exception as e:
        return f"Error: Failed to dump UI tree: {e}"

    if action == "list_interactive":
        results = _collect_interactive(tree)
        if not results:
            return "No interactive components found."

        lines = ["Interactive components:", ""]
        for i, r in enumerate(results):
            display = f'text="{r["text"]}"' if r["text"] else 'text=""'
            types_str = ", ".join(r["interactive_types"])
            lines.append(
                f'  [{i}] {display} | type="{r["type"]}" | center=({r["center_x"]}, {r["center_y"]}) | {types_str}'
            )
        lines.append(f"\n(Total: {len(results)} interactive components)")
        return "\n".join(lines)

    else:  # search
        if not text and not hint:
            return "Error: Must provide either 'text' or 'hint' for search action."

        results = _search_tree(tree, text=text if text else None, hint=hint if hint else None)

        if not results:
            search_desc = f'text="{text}"' if text else f'hint="{hint}"'
            return (
                f"Not found: No component with {search_desc}\n\n"
                f"Suggestions:\n"
                f'- Try searching by hint (for input placeholders)\n'
                f'- Use action="list_interactive" to see all interactive components'
            )

        search_desc = f'text="{text}"' if text else f'hint="{hint}"'
        match_field = results[0]["match_field"]

        lines = [f"Found {len(results)} component(s) matching {search_desc}:", ""]
        for i, r in enumerate(results):
            prefix = f"  [{i}] " if len(results) > 1 else "  "
            field_str = f'{r["match_field"]}="{r["match_value"]}"'
            lines.append(
                f'{prefix}{field_str} | type="{r["type"]}" | center=({r["center_x"]}, {r["center_y"]})'
            )
            if len(results) > 1:
                lines.append(
                    f'      parent: type="{r["parent_type"]}"'
                )
            else:
                lines.append(
                    f'  parent: type="{r["parent_type"]}"'
                )

        return "\n".join(lines)


def _tool_read_image(file_path: str, work_dir: str = ".") -> dict:
    """Read an image file and return it in multimodal format for visual analysis."""
    try:
        p = _resolve(file_path, work_dir)
        if not p.exists():
            return {"type": "error", "content": f"Error: File not found: {file_path}"}
        if not p.is_file():
            return {"type": "error", "content": f"Error: Not a file: {file_path}"}

        # Determine MIME type
        suffix = p.suffix.lower()
        mime_map = {
            '.png': 'image/png',
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg',
            '.gif': 'image/gif',
            '.webp': 'image/webp',
        }
        mime_type = mime_map.get(suffix)
        if not mime_type:
            return {"type": "error", "content": f"Error: Unsupported image format: {suffix}"}

        # Read and encode
        with open(p, 'rb') as f:
            image_data = f.read()
        base64_data = base64.b64encode(image_data).decode('utf-8')

        return {
            "type": "image",
            "mime": mime_type,
            "data": base64_data,
            "path": str(p)
        }
    except Exception as e:
        return {"type": "error", "content": f"Error reading image: {e}"}


# ── build_check tool (codelinter + hvigorw assembleHap) ─────────────────

_ANSI_RE = re.compile(r'\x1b\[[0-9;]*m')
_PROGRESS_RE = re.compile(r'Working\.\.\.\[')


def _run_shell(command: str, cwd: str, timeout: int = 300) -> str:
    """Run a shell command via PowerShell (Windows) or sh (Unix), return combined output."""
    import sys
    try:
        if sys.platform == "win32":
            result = subprocess.run(
                ["powershell", "-Command", command],
                cwd=cwd, capture_output=True, text=True, timeout=timeout,
            )
        else:
            result = subprocess.run(
                command, shell=True,
                cwd=cwd, capture_output=True, text=True, timeout=timeout,
            )
        out = result.stdout or ""
        if result.stderr:
            out += ("\n" if out else "") + result.stderr
        return out
    except subprocess.TimeoutExpired:
        return f"[TIMEOUT] Command timed out after {timeout}s"
    except Exception as e:
        return f"[ERROR] {e}"


def _strip_ansi(s: str) -> str:
    return _ANSI_RE.sub('', s)


def _tool_build_check(project_path: str, skip_lint: bool = False, skip_build: bool = False, work_dir: str = ".") -> str:
    """Run syntax check (codelinter) and build check (hvigorw assembleHap) for a HarmonyOS project.

    Automatically filters out progress bars, ANSI color codes, UP-TO-DATE task lines,
    and other noise. Only errors, warnings, and summary info are returned.

    Args:
        project_path: HarmonyOS project directory name (e.g. 'Landing_Harmony'), resolved relative to work_dir.
        skip_lint: Skip codelinter syntax check (default false).
        skip_build: Skip hvigorw build check (default false).
    """
    project_dir = _resolve(project_path, work_dir)
    if not project_dir.exists():
        return f"Error: Project directory not found: {project_path}"

    sections = []
    lint_passed = None
    build_passed = None

    # ── Step 1: codelint ──
    if not skip_lint:
        sections.append("=" * 10 + " 语法检查 (codelinter) " + "=" * 10)
        raw = _run_shell(f'codelinter "{project_dir}"', cwd=str(project_dir), timeout=120)
        clean_lines = [_strip_ansi(l) for l in raw.splitlines()]

        defects = []
        current_file = ""
        in_defects = False

        for line in clean_lines:
            s = line.strip()
            if not s:
                continue
            # Skip progress bars, config notices
            if _PROGRESS_RE.search(s):
                continue
            if 'The configuration file' in s and 'in use' in s:
                continue
            if s.startswith('Finished...'):
                continue

            # Defect summary line
            if s.startswith('-Defects:'):
                in_defects = False
                sections.append(s)
                continue

            # Start of defect section
            if s == 'CodeLinter found some defects in your code.':
                in_defects = True
                continue

            # File header: absolute_path(N)
            if in_defects and re.match(r'^[A-Za-z]:\\', s) and s.endswith(')'):
                fp = re.sub(r'\(\d+\)$', '', s)
                try:
                    current_file = str(Path(fp).relative_to(project_dir))
                except ValueError:
                    current_file = Path(fp).name
                continue

            # Defect line: "7:15        warn        message    rule_id"
            if in_defects and current_file:
                m = re.match(r'^(\d+):(\d+)\s+(error|warn|info)\s+(.+)$', s)
                if m:
                    ln, col, level, rest = m.group(1), m.group(2), m.group(3), m.group(4)
                    parts = rest.rsplit(None, 1)
                    msg = parts[0].strip()
                    rule = parts[1] if len(parts) > 1 else ""
                    defects.append({
                        "file": current_file, "line": ln, "col": col,
                        "level": level, "message": msg, "rule": rule,
                    })
                    continue

        if defects:
            err_count = sum(1 for d in defects if d["level"] == "error")
            warn_count = sum(1 for d in defects if d["level"] == "warn")
            for d in defects:
                tag = "ERROR" if d["level"] == "error" else "WARN"
                sections.append(
                    f'[{tag}] {d["file"]}:{d["line"]}:{d["col"]} - {d["message"]}'
                    + (f'  ({d["rule"]})' if d["rule"] else "")
                )
            sections.append(f"语法检查统计: Errors: {err_count}, Warns: {warn_count}")
            lint_passed = err_count == 0
        else:
            sections.append("语法检查通过，未发现问题。")
            lint_passed = True

    # ── Step 2: hvigorw assembleHap ──
    if not skip_build:
        sections.append("")
        sections.append("=" * 10 + " 编译检查 (hvigorw assembleHap) " + "=" * 10)
        raw = _run_shell("hvigorw assembleHap 2>&1", cwd=str(project_dir), timeout=600)
        clean_lines = [_strip_ansi(l) for l in raw.splitlines()]

        filtered = []
        compile_result = ""
        prev_was_issue = False

        for line in clean_lines:
            s = line.strip()
            if not s:
                continue
            # Skip progress bars
            if _PROGRESS_RE.search(s):
                continue
            # Skip UP-TO-DATE / Finished task lines
            if re.search(r'UP-TO-DATE\s+:', s):
                continue
            if re.search(r'Finished\s+:', s):
                continue
            # Skip PowerShell stderr wrapping
            if any(x in s for x in ['CategoryInfo', 'FullyQualifiedErrorId', 'NativeCommandError', 'RemoteException']):
                continue
            # Skip the PowerShell command echo line
            if s.startswith('+ hvigorw') or s.startswith('+ ~'):
                continue
            # Keep COMPILE RESULT
            if 'COMPILE RESULT:' in s:
                compile_result = s
                prev_was_issue = False
                continue
            # Keep BUILD FAILED / BUILD SUCCESSFUL
            if 'BUILD FAILED' in s or 'BUILD SUCCESSFUL' in s:
                filtered.append(s)
                prev_was_issue = False
                continue
            # Keep Error Message lines (contain specific error details)
            if s.startswith('Error Message:'):
                filtered.append(s)
                prev_was_issue = False
                continue
            # Keep WARN / ERROR lines (from hvigor or compiler)
            if re.search(r'\bWARN\b', s) or re.search(r'\bERROR\b', s):
                filtered.append(s)
                prev_was_issue = True
                continue
            # Keep continuation lines (start with space, follow a WARN/ERROR)
            if prev_was_issue and line.startswith(' ') and s:
                filtered.append(s)
                prev_was_issue = False
                continue
            prev_was_issue = False

        # Count errors and warnings from COMPILE RESULT line
        err_count = 0
        warn_count = 0
        if compile_result:
            err_match = re.search(r'ERROR:(\d+)', compile_result)
            warn_match = re.search(r'WARN:(\d+)', compile_result)
            if err_match:
                err_count = int(err_match.group(1))
            if warn_match:
                warn_count = int(warn_match.group(1))

        if compile_result:
            filtered.append(compile_result)
        if not compile_result and not err_count:
            build_passed = True

        if filtered:
            sections.extend(filtered)
            sections.append(f"编译检查统计: Errors: {err_count}, Warns: {warn_count}")
        else:
            sections.append("编译检查通过，无警告和错误。")

        build_passed = err_count == 0 if (compile_result or err_count) else build_passed

    # ── Summary ──
    sections.append("")
    sections.append("=" * 10 + " 检查结果汇总 " + "=" * 10)
    if lint_passed is not None:
        sections.append(f"语法检查: {'PASS' if lint_passed else 'FAIL'}")
    if build_passed is not None:
        sections.append(f"编译检查: {'PASS' if build_passed else 'FAIL'}")

    return "\n".join(sections)


# ── tool definitions for OpenAI API ──────────────────────────────────────

def get_tool_definitions() -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": "read",
                "description": "Read one or more files from the local filesystem. Use `file_paths` (list) to read multiple files at once, or `file_path` for a single file.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "file_path": {"type": "string", "description": "Absolute or relative path to a single file"},
                        "file_paths": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "List of absolute or relative file paths to read in batch",
                        },
                        "offset": {"type": "integer", "description": "Starting line number (0-based, default 0)"},
                        "limit": {"type": "integer", "description": "Max lines to read per file (default 500)"},
                    },
                    "required": [],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "write",
                "description": "Write a file to the local filesystem. Creates parent directories if needed.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "file_path": {"type": "string", "description": "Absolute or relative path to the file"},
                        "content": {"type": "string", "description": "Content to write"},
                    },
                    "required": ["file_path", "content"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "glob",
                "description": "Fast file pattern matching tool. Results capped at 100, returned as relative paths sorted by depth (shallow first). Skips build/dependency directories automatically.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "pattern": {"type": "string", "description": "Glob pattern (e.g. '**/*.java', 'src/**/*.ts')"},
                        "path": {"type": "string", "description": "Root directory to search from (default '.')"},
                    },
                    "required": ["pattern"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "grep",
                "description": "Powerful search tool built on regex. Use it for searching symbols, strings, or patterns in files.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "pattern": {"type": "string", "description": "Regular expression pattern to search for"},
                        "path": {"type": "string", "description": "File or directory to search in (default '.')"},
                        "glob": {"type": "string", "description": "Glob pattern to filter files (e.g. '*.ts', '*.{ts,tsx}')"},
                        "type": {"type": "string", "description": "File type to search (e.g. py, ts, java, xml)"},
                        "output_mode": {
                            "type": "string",
                            "enum": ["content", "files_with_matches", "count"],
                            "description": "Output mode (default 'files_with_matches')",
                        },
                        "case_sensitive": {"type": "boolean", "description": "Case insensitive search (default false)"},
                    },
                    "required": ["pattern"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "edit",
                "description": "Perform exact string replacements in files. Fails if old_string is not unique unless replace_all is true.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "file_path": {"type": "string", "description": "Absolute or relative path to the file"},
                        "old_string": {"type": "string", "description": "The text to replace (must match exactly)"},
                        "new_string": {"type": "string", "description": "The text to replace it with"},
                        "replace_all": {"type": "boolean", "description": "Replace all occurrences (default false)"},
                    },
                    "required": ["file_path", "old_string", "new_string"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "bash",
                "description": "Execute a shell command and return its output. Output is automatically truncated to the first 50 lines to avoid overwhelming output.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "command": {"type": "string", "description": "The shell command to execute"},
                        "timeout": {"type": "integer", "description": "Max execution time in seconds (default 120, max 600)"},
                        "max_lines": {"type": "integer", "description": "Max lines of output to return (default 50)"},
                    },
                    "required": ["command"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "find_component",
                "description": "Search for UI components in the HarmonyOS simulator by exact text/hint match, or list all interactive components.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string", "description": "Exact text to match (component's text field). E.g. '确认', 'Submit'"},
                        "hint": {"type": "string", "description": "Exact hint/placeholder text to match (for TextInput). E.g. '请输入用户名'"},
                        "action": {"type": "string", "enum": ["search", "list_interactive"], "description": "Action mode: 'search' (default) = search by text/hint; 'list_interactive' = list all interactive components"},
                    },
                    "required": [],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "read_image",
                "description": "Read an image file (PNG, JPG, JPEG, GIF, WEBP) and return it for visual analysis. Use this to view screenshots and UI images.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "file_path": {"type": "string", "description": "Path to the image file"},
                    },
                    "required": ["file_path"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "build_check",
                "description": "Run HarmonyOS project syntax check (codelinter) and build check (hvigorw assembleHap). Automatically filters out progress bars, ANSI colors, UP-TO-DATE task lines, and other noise. Returns only errors, warnings, and summary info.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "project_path": {
                            "type": "string",
                            "description": "HarmonyOS project directory name (e.g. 'Landing_Harmony'), resolved relative to work_dir.",
                        },
                        "skip_lint": {
                            "type": "boolean",
                            "description": "Skip codelinter syntax check (default false).",
                        },
                        "skip_build": {
                            "type": "boolean",
                            "description": "Skip hvigorw build check (default false).",
                        },
                    },
                    "required": ["project_path"],
                },
            },
        },
    ]


def execute_tool(tool_name: str, args: dict, work_dir: str = "."):
    dispatch = {
        "read": _tool_read,
        "write": _tool_write,
        "glob": _tool_glob,
        "grep": _tool_grep,
        "edit": _tool_edit,
        "bash": _tool_bash,
        "find_component": _tool_find_component,
        "read_image": _tool_read_image,
        "build_check": _tool_build_check,
    }
    fn = dispatch.get(tool_name)
    if fn is None:
        return f"Error: Unknown tool '{tool_name}'. Available: {list(dispatch.keys())}"
    sig_keys = set(fn.__code__.co_varnames[:fn.__code__.co_argcount])
    filtered = {k: v for k, v in args.items() if k in sig_keys}
    filtered["work_dir"] = str(Path(work_dir).resolve())
    try:
        return fn(**filtered)
    except Exception as e:
        return f"Error executing tool: {e}"
