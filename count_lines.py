"""
Simple script to count lines of code, file size and token count for Android/Harmony project.
"""

from pathlib import Path

PROJECT_DIR = Path(__file__).parent / "examples" / "Landing" / "Landing_Android"
# PROJECT_DIR = Path(__file__).parent / "examples" / "WeiYue" / "WeiYue_Android"
# PROJECT_DIR = Path(__file__).parent / "examples" / "Landing" / "Landing_Harmony"

# HuggingFace tokenizer model path or model name
TOKENIZER_MODEL = r"D:\LLM\Qwen2.5-Coder-1.5B-Instruct"

EXTENSIONS = {
    ".kt": "Kotlin",
    ".java": "Java",
    ".xml": "XML",
    ".gradle": "Gradle",
    ".gradle.kts": "Gradle (KTS)",
    ".properties": "Properties",
    ".json": "JSON",
}

HARMONY_EXTENSIONS = {
    ".ets": "ETS",
    ".ets.cjs": "ETS (CJS)",
    ".hml": "HML",
    ".css": "CSS",
    ".json": "JSON",
    ".module.json5": "Module JSON5",
    ".config.json5": "Config JSON5",
    ".profile.json5": "Profile JSON5",
}


def count_lines(project_dir: Path):
    stats = {}
    total_lines = 0
    total_files = 0

    for ext, label in EXTENSIONS.items():
        files = list(project_dir.rglob(f"*{ext}"))
        lines = sum(f.read_text(encoding="utf-8", errors="ignore").count("\n") + 1 for f in files)
        stats[label] = {"files": len(files), "lines": lines}
        total_files += len(files)
        total_lines += lines

    print(f"{'Type':<20} {'Files':>8} {'Lines':>10}")
    print("-" * 40)
    for label, data in stats.items():
        if data["files"] > 0:
            print(f"{label:<20} {data['files']:>8} {data['lines']:>10,}")
    print("-" * 40)
    print(f"{'Total':<20} {total_files:>8} {total_lines:>10,}")


def total_size(project_dir: Path):
    size = sum(f.stat().st_size for f in project_dir.rglob("*") if f.is_file())
    print(f"\nProject total size: {size / 1024:.1f} KB")


def count_tokens(project_dir: Path, model: str):
    from transformers import AutoTokenizer

    print(f"\nLoading tokenizer: {model}")
    tokenizer = AutoTokenizer.from_pretrained(model)

    stats = {}
    total_tokens = 0
    total_files = 0

    for ext, label in EXTENSIONS.items():
        files = list(project_dir.rglob(f"*{ext}"))
        file_tokens = 0
        for f in files:
            text = f.read_text(encoding="utf-8", errors="ignore")
            tokens = tokenizer.encode(text)
            file_tokens += len(tokens)
        stats[label] = {"files": len(files), "tokens": file_tokens}
        total_files += len(files)
        total_tokens += file_tokens

    print(f"{'Type':<20} {'Files':>8} {'Tokens':>12}")
    print("-" * 44)
    for label, data in stats.items():
        if data["files"] > 0:
            print(f"{label:<20} {data['files']:>8} {data['tokens']:>12,}")
    print("-" * 44)
    print(f"{'Total':<20} {total_files:>8} {total_tokens:>12,}")


if __name__ == "__main__":
    print(f"Scanning: {PROJECT_DIR}\n")
    count_lines(PROJECT_DIR)
    total_size(PROJECT_DIR)
    count_tokens(PROJECT_DIR, TOKENIZER_MODEL)
