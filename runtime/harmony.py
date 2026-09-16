"""Archive previous Harmony project and create a fresh empty one via DevEco CLI."""

from pathlib import Path
import shutil


def archive_existing_harmony(work_dir: str, project_name: str, dest: Path) -> bool:
    src = Path(work_dir) / f"{project_name}_Harmony"
    if not src.exists():
        return False
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dest))
    return True


def create_harmony_project(
    work_dir: str,
    project_name: str,
    bundle_name: str = "",
    api_level: int = 24,
    timeout: int = 180,
) -> dict:
    from core.tools.bash import run_git_bash

    bundle = bundle_name or f"com.example.{project_name.lower()}"
    dest = (Path(work_dir).resolve() / f"{project_name}_Harmony")
    dest_posix = dest.as_posix()
    cmd = (
        f'devecocli create --app-name {project_name} '
        f'--project-path "{dest_posix}" '
        f"--bundle-name {bundle} --api-level {api_level}"
    )
    result = run_git_bash(cmd, cwd=Path(work_dir).resolve(), timeout=timeout, max_bytes=65536)
    result["bundle_name"] = bundle
    result["project_path"] = str(dest)
    return result


def guess_bundle_name(work_dir: str, project_name: str) -> str:
    """Prefer applicationId from FuncSpec/overview.md when present."""
    overview = Path(work_dir) / "FuncSpec" / "overview.md"
    default = f"com.example.{project_name.lower()}"
    if not overview.exists():
        return default
    text = overview.read_text(encoding="utf-8", errors="replace")
    for key in ("applicationId", "bundleName", "包名"):
        for line in text.splitlines():
            if key in line:
                for token in line.replace("`", " ").replace("*", " ").split():
                    if token.count(".") >= 2 and all(p.isidentifier() or p.isdigit() for p in token.split(".")):
                        return token.strip(".,;:()[]")
    return default
