"""Мягкая подсказка уже введённого значения.

Подсказка не запрещает сохранение и не заменяет проверки уникальности.
Она только показывает существующее значение, на которое можно нажать.

Правила сравнения:
  * без учёта регистра, лишних пробелов и с заменой ё на е;
  * похожими считаются однословные значения из букв от 4 букв,
    отличающиеся на 1–2 буквы (например, aquaris и aquarius);
  * числа, IP, MAC и серийные номера сравниваются только на полное
    совпадение: по значению или по имени поля.
"""
from __future__ import annotations

from dataclasses import dataclass

#: Поля с уникальным значением: совпадение помечается «уже есть».
UNIQUE_FIELDS = frozenset({"login", "serial_no", "inventory_no", "code"})

#: Поля, для которых похожесть не сравнивается: только полное совпадение.
NO_FUZZY_FIELDS = frozenset({
    "serial_no", "inventory_no", "code", "mac", "ip", "ke",
    "phone", "phone_number", "imei",
})

#: Виды полей без сравнения на похожесть.
NO_FUZZY_KINDS = frozenset({"int", "float", "ip", "mac", "date", "month"})

#: Минимальная длина слова для сравнения на похожесть.
MIN_WORD_LENGTH = 4

#: Допустимое число отличий букв.
MAX_DISTANCE = 2


@dataclass(frozen=True)
class SoftHint:
    """Найденное существующее значение."""

    value: str
    kind: str = "exact"  # exact — совпало после нормализации; similar — похоже
    unique: bool = False

    @property
    def already_exists(self) -> bool:
        """Совпадение с уникальным значением: логин, серийный номер и т. п."""
        return self.unique and self.kind == "exact"


def normalize_value(value) -> str:
    """Значение для сравнения: без регистра, лишних пробелов и ё = е."""
    text = str(value or "").replace("ё", "е").replace("Ё", "Е")
    return " ".join(text.split()).lower()


def is_word(value: str) -> bool:
    """Одно слово из букв достаточно длины для сравнения на похожесть."""
    text = normalize_value(value)
    return len(text) >= MIN_WORD_LENGTH and text.isalpha()


def _edit_distance(left: str, right: str, limit: int = MAX_DISTANCE + 1) -> int:
    """Расстояние Левенштейна; значения больше limit не важны."""
    if abs(len(left) - len(right)) > limit:
        return limit
    previous = list(range(len(right) + 1))
    for i, char_left in enumerate(left, 1):
        current = [i]
        for j, char_right in enumerate(right, 1):
            current.append(min(
                previous[j] + 1,
                current[j - 1] + 1,
                previous[j - 1] + (char_left != char_right),
            ))
        previous = current
    return previous[-1]


def fuzzy_allowed(field_name: str = "", field_kind: str = "") -> bool:
    """Разрешено ли для поля сравнение на похожесть."""
    if field_name in NO_FUZZY_FIELDS:
        return False
    if field_kind in NO_FUZZY_KINDS:
        return False
    return True


def find_suggestion(
    typed,
    candidates,
    field_name: str = "",
    field_kind: str = "",
) -> SoftHint | None:
    """Находит существующее значение для введённого текста.

    Сначала ищет полное совпадение после нормализации. Если его нет и
    поле допускает похожесть, ищет однословное значение из букв от 4 букв
    с отличием в 1–2 буквы. Возвращает None, если подходящего значения нет.
    """
    query = normalize_value(typed)
    if not query:
        return None
    unique = field_name in UNIQUE_FIELDS
    values: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        value = str(candidate or "").strip()
        if not value or value in seen:
            continue
        seen.add(value)
        values.append(value)

    for value in values:
        if normalize_value(value) == query:
            return SoftHint(value=value, kind="exact", unique=unique)

    if not fuzzy_allowed(field_name, field_kind) or not is_word(query):
        return None

    best: tuple[int, str] | None = None
    for value in values:
        if not is_word(value):
            continue
        distance = _edit_distance(query, normalize_value(value))
        if 1 <= distance <= MAX_DISTANCE:
            if best is None or distance < best[0]:
                best = (distance, value)
    if best is None:
        return None
    return SoftHint(value=best[1], kind="similar", unique=unique)


def hint_text(hint: SoftHint) -> str:
    """Короткая подпись подсказки для человека."""
    if hint.already_exists:
        return f"Уже есть: {hint.value}"
    if hint.kind == "exact":
        return f"Есть значение: {hint.value}"
    return f"Похожее значение: {hint.value}"


__all__ = [
    "MAX_DISTANCE",
    "MIN_WORD_LENGTH",
    "NO_FUZZY_FIELDS",
    "NO_FUZZY_KINDS",
    "SoftHint",
    "UNIQUE_FIELDS",
    "find_suggestion",
    "fuzzy_allowed",
    "hint_text",
    "is_word",
    "normalize_value",
]
