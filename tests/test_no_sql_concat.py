"""Статическая проверка: SQL не собирается из данных через f-строку.

Тест ищет в коде f-строки с SQL и проверяет каждую подстановку. Имена
таблиц, колонок и наборы меток `?` разрешены: они берутся из констант.
Значения (логин, текст, пароль и подобное) подставлять в SQL нельзя — только
параметром `?`.

Если подстановка законная, но не входит в список, поставьте в строке
комментарий `# sql-safe:` и объясните причину.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {
    ".git", ".venv", "venv", ".pytest_cache", "__pycache__", "build", "dist",
    ".mypy_cache", ".ruff_cache", "docs", "tests",
    "assets", "data", "logs", "exports", ".cloud-attachments", ".freebuff",
}
#: Настоящий SQL, а не слово «select» в разметке или стилях.
SQL_WORDS = re.compile(
    r"(\bSELECT\b[^;]{0,400}?\bFROM\b"
    r"|\bINSERT\s+INTO\b"
    r"|\bUPDATE\s+\w+\s+SET\b"
    r"|\bDELETE\s+FROM\b"
    r"|\bPRAGMA\s+\w+)",
    re.I | re.S,
)
FSTRING = re.compile(r"f(\"\"\"|'''|\"|')(.*?)\1", re.S)
PLACEHOLDER = re.compile(r"\{([^{}]+)\}")
#: Подстановки, которые не являются данными: имена и наборы меток.
SAFE = re.compile(
    r"^(self\.\w+"
    r"|table|table_name|view|column|field|name|key|key_expr|key_column"
    r"|marks|names|values|conditions|extra|where|entity|base|old_table"
    r"|new_table|main_table|data_table|entity_id_column|journal_mode"
    r"|attr_table\(.+\)|forms\.view_name\(.+\)|int\(.+\)"
    r"|.+\.join\(.+\))$"
)


def _sources() -> list[Path]:
    result = []
    for path in ROOT.rglob("*.py"):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        result.append(path)
    return sorted(result)


def _line_of(text: str, position: int) -> int:
    return text.count("\n", 0, position) + 1


def test_sql_is_not_built_from_data():
    problems: list[str] = []
    for path in _sources():
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in FSTRING.finditer(text):
            body = match.group(2)
            if not SQL_WORDS.search(body):
                continue
            line = _line_of(text, match.start())
            source_line = text.splitlines()[line - 1] if text.splitlines() else ""
            if "sql-safe" in source_line:
                continue
            for placeholder in PLACEHOLDER.findall(body):
                expression = placeholder.strip()
                if SAFE.match(expression):
                    continue
                problems.append(
                    f"{path.relative_to(ROOT)}:{line}: подстановка "
                    f"{{{expression}}} в SQL"
                )
    assert not problems, "SQL собран из данных:\n" + "\n".join(problems)
