from __future__ import annotations

import re
from dataclasses import dataclass

JAVA_DECLARATION = re.compile(
    r"\b(class|interface|enum|record)\s+([A-Za-z_$][\w$]*)"
    r"|\b(?!(?:if|for|while|switch|catch|synchronized)\b)"
    r"([A-Za-z_$][\w$]*)\s*\([^;{}]*\)\s*(?:throws\s+[\w., ]+)?\s*\{"
)

_LANGUAGE_BY_EXTENSION = {
    "java": "Java",
    "js": "JavaScript",
    "jsx": "JavaScript",
    "mjs": "JavaScript",
    "cjs": "JavaScript",
    "ts": "TypeScript",
    "tsx": "TypeScript",
    "py": "Python",
    "go": "Go",
    "rs": "Rust",
    "cs": "C#",
    "kt": "Kotlin",
    "kts": "Kotlin",
    "sql": "SQL",
    "yml": "YAML",
    "yaml": "YAML",
    "xml": "XML",
    "md": "Markdown",
}


def language(file_name: str) -> str:
    lower = file_name.lower()
    dot = lower.rfind(".")
    extension = "" if dot < 0 else lower[dot + 1:]
    return _LANGUAGE_BY_EXTENSION.get(extension, "text")


def build(file_path: str, source: str) -> str:
    """Port of CodeEmbeddingText: add file path, language and Java declarations."""
    file_name = file_path[file_path.rfind("/") + 1:]
    lang = language(file_name)
    declarations: list[str] = []
    if lang == "Java":
        for match in JAVA_DECLARATION.finditer(source):
            if len(declarations) >= 12:
                break
            if match.group(2) is not None:
                entry = f"{match.group(1)} {match.group(2)}"
            else:
                entry = f"method {match.group(3)}"
            if entry not in declarations:
                declarations.append(entry)
    declaration_line = f"\nDeclarations: {', '.join(declarations)}" if declarations else ""
    return (
        f"Repository source file: {file_name}\n"
        f"Path: {file_path}\n"
        f"Language: {lang}"
        f"{declaration_line}\n"
        f"Source code:\n{source}"
    )
