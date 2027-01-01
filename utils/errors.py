"""
Исключения приложения.

Все ошибки предметной области наследуются от CmdbError, чтобы слой UI мог
отличить ожидаемую проблему (показать текст пользователю) от неожиданной
(показать «внутренняя ошибка» и записать трассировку в лог).
"""
from __future__ import annotations


class CmdbError(Exception):
    """Базовое исключение приложения."""

    def __init__(self, message: str = ""):
        super().__init__(message)
        self.message = message or self.__class__.__name__

    def __str__(self) -> str:  # pragma: no cover - тривиально
        return self.message


class ValidationError(CmdbError):
    """Ошибка валидации одного поля.

    field — имя поля (или имя проверяемого бизнес-правила), чтобы UI мог
    подсветить конкретный виджет красной рамкой.
    """

    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field
        self.message = message

    def __str__(self) -> str:
        return f"{self.field}: {self.message}" if self.field else self.message


class RoleRetiredError(CmdbError):
    """Роль перенесена в отдельный продукт (например, ITSM)."""


class AccessDeniedError(CmdbError):
    """Недостаточно прав для действия."""


class NotFoundError(CmdbError):
    """Запись не найдена (нет активной версии по бизнес-ключу)."""


class ConflictError(CmdbError):
    """Нарушено бизнес-правило уникальности или связности."""


class StaleVersionError(ConflictError):
    """Запись изменили после того, как её открыл пользователь.

    Сохранение отменяется: иначе правка второго пользователя молча затрёт
    правку первого. Форма предлагает перечитать текущую версию.
    """

    def __init__(self, message: str = "", expected: str = "", actual: str = ""):
        super().__init__(
            message
            or "Запись изменил другой пользователь. Перечитайте её и повторите правку."
        )
        self.expected = expected
        self.actual = actual


class DatabaseError(CmdbError):
    """Проблема с файлом БД, драйвером или схемой."""
