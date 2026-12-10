"""Тесты валидаторов предметной области."""
from __future__ import annotations

import pytest

from utils import validators
from utils.errors import ValidationError


def test_workplace_code_valid_and_normalized():
    assert validators.validate_workplace_code(" рм-0101 ") == "РМ-0101"
    assert validators.validate_workplace_code("A-01") == "A-01"


@pytest.mark.parametrize("bad", ["", "A", "РМ 01", "РМ-0101!", "Х" * 33, "рм_01"])
def test_workplace_code_invalid(bad):
    with pytest.raises(ValidationError):
        validators.validate_workplace_code(bad)


def test_workplace_code_lenient_mode():
    """Мягкий режим разрешает точку и косую черту."""
    assert validators.validate_workplace_code("ОФ.101/А", lenient=True) == "ОФ.101/А"
    with pytest.raises(ValidationError):
        validators.validate_workplace_code("ОФ.101/А", lenient=False)


def test_inventory_no_rules():
    assert validators.validate_inventory_no(" inv-pc-0001 ") == "INV-PC-0001"
    with pytest.raises(ValidationError):
        validators.validate_inventory_no("INV PC")
    with pytest.raises(ValidationError):
        validators.validate_inventory_no("AB")


def test_fio_rules():
    assert validators.validate_fio(" Иванов Иван Иванович ") == "Иванов Иван Иванович"
    assert validators.validate_fio("") is None
    with pytest.raises(ValidationError):
        validators.validate_fio("Иванов 123")


def test_ip_validation():
    assert validators.validate_ip("192.168.0.10") == "192.168.0.10"
    assert validators.validate_ip("") is None
    with pytest.raises(ValidationError):
        validators.validate_ip("300.1.1.1")
    with pytest.raises(ValidationError):
        validators.validate_ip("fe80::1")


def test_mac_validation_normalizes_separators():
    assert validators.validate_mac("aa-bb-cc-dd-ee-ff") == "AA:BB:CC:DD:EE:FF"
    assert validators.validate_mac("") is None
    with pytest.raises(ValidationError):
        validators.validate_mac("AA:BB:CC")


def test_datetime_future_rejected():
    with pytest.raises(ValidationError):
        validators.validate_datetime("2999-01-01T00:00:00.000000Z")
    assert validators.validate_datetime("2026-01-01T00:00:00.000000Z")


def test_validity_interval():
    with pytest.raises(ValidationError):
        validators.validate_validity(
            "2026-02-01T00:00:00.000000Z", "2026-01-01T00:00:00.000000Z"
        )
    assert validators.validate_validity("2026-01-01T00:00:00.000000Z", None) is None


def test_equipment_type():
    assert validators.validate_equipment_type("PC") == "pc"
    with pytest.raises(ValidationError):
        validators.validate_equipment_type("scanner")


def test_positive_numbers():
    assert validators.validate_positive_int("16", "ram_gb", "ОЗУ") == 16
    assert validators.validate_positive_int("  ", "ram_gb", "ОЗУ") is None
    with pytest.raises(ValidationError):
        validators.validate_positive_int("-1", "ram_gb", "ОЗУ")

    assert validators.validate_positive_float("23,8", "diagonal", "Диагональ") == 23.8
    with pytest.raises(ValidationError):
        validators.validate_positive_float("abc", "diagonal", "Диагональ")


def test_status_validation():
    assert validators.validate_status("ACTIVE") == "active"
    with pytest.raises(ValidationError):
        validators.validate_status("broken")
