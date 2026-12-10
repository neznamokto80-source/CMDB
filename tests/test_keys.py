"""Тесты автоматической нумерации записей (бизнес-ключей)."""
from __future__ import annotations

import pytest


@pytest.mark.parametrize(
    "entity, prefix",
    [
        ("workplaces", "РМ-"),
        ("users", "user-"),
        ("computers", "PC-"),
        ("laptops", "LT-"),
        ("printers", "PRN-"),
        ("monitors", "MON-"),
        ("phones", "PH-"),
    ],
)
def test_generated_key_is_unique_and_valid(services, entity, prefix):
    """Номер создаётся сам, проходит проверку и не повторяется."""
    service = getattr(services, entity)
    first = service.repo.next_key()
    assert first.startswith(prefix)

    service.create({service.repo.key_field: first}, "tester")
    second = service.repo.next_key()
    assert second != first
    assert second.startswith(prefix)


def test_next_key_skips_used_number(services):
    """Занятый номер не выдаётся второй раз."""
    first = services.computers.repo.next_key()
    services.computers.create(
        {"inventory_no": first, "model": "Первый"}, "tester"
    )
    assert services.computers.repo.next_key() != first
    assert services.computers.get_current(first) is not None


def test_next_key_does_not_repeat_deleted_record(services):
    """Номер удалённой записи не выдаётся заново."""
    key = services.computers.repo.next_key()
    services.computers.create({"inventory_no": key, "model": "Временный"}, "tester")
    services.computers.soft_delete(key, "tester")
    assert services.computers.repo.next_key() != key
