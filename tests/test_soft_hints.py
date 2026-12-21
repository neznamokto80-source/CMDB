"""Тесты мягкой подсказки существующего значения."""
from __future__ import annotations

import pytest

from utils.soft_hints import (
    find_suggestion,
    hint_text,
    normalize_value,
)


def test_normalization_ignores_case_spaces_and_yo():
    """Сравнение без регистра, лишних пробелов и с ё = е."""
    assert normalize_value("  Aquarius  ") == "aquarius"
    assert normalize_value("Windows   11") == "windows 11"
    assert normalize_value("Ёжедневник") == normalize_value("ежедневник")


def test_exact_match_returns_existing_value():
    """Введённое значение с другим регистром даёт существующее написание."""
    hint = find_suggestion("  aQuarius ", ["Aquarius", "Astra Linux"], "model")
    assert hint is not None
    assert hint.value == "Aquarius"
    assert hint.kind == "exact"
    assert not hint.already_exists


def test_exact_match_ignores_yo():
    """Слово с е находит существующее значение с ё."""
    hint = find_suggestion("ежедневник", ["Ёжедневник"], "model")
    assert hint is not None
    assert hint.value == "Ёжедневник"
    assert hint.kind == "exact"


def test_similar_word_one_or_two_letters():
    """Слова от 4 букв с отличием в 1–2 буквы подсказываются."""
    hint = find_suggestion("aquaris", ["Aquarius", "Astra Linux"], "model")
    assert hint is not None
    assert hint.value == "Aquarius"
    assert hint.kind == "similar"

    hint = find_suggestion("привтет", ["привет"], "comment")
    assert hint is not None
    assert hint.value == "привет"
    assert hint.kind == "similar"


def test_short_word_not_compared_by_similarity():
    """Слова короче 4 букв не сравниваются на похожесть."""
    assert find_suggestion("мод", ["мода"], "model") is None


def test_different_phrase_not_similar():
    """Слова с общей основой, но разные по смыслу, не подсказываются."""
    assert find_suggestion("принтер", ["принтер лазерный"], "model") is None
    assert find_suggestion("принтер лазерный", ["принтер"], "model") is None


def test_numbers_ip_and_mac_only_exact_match():
    """Числа, IP и MAC не сравниваются на похожесть."""
    assert find_suggestion("1234", ["1235"], "ke") is None
    assert find_suggestion("192.168.0.10", ["192.168.0.11"], "ip") is None
    assert find_suggestion("AA:BB:CC:DD:EE:FF",
                           ["AA:BB:CC:DD:EE:FE"], "mac") is None
    assert find_suggestion("16", ["18"], "ram_gb", "int") is None


def test_serial_number_only_exact_match():
    """Серийный номер сравнивается только на полное совпадение."""
    assert find_suggestion("SN-0001", ["SN-0002"], "serial_no") is None
    assert find_suggestion("ABCDEF", ["ABCDEG"], "serial_no") is None
    hint = find_suggestion("sn-0001", ["SN-0001"], "serial_no")
    assert hint is not None
    assert hint.value == "SN-0001"
    assert hint.already_exists


def test_login_marks_already_exists():
    """Существующий логин показывается с пометкой «уже есть»."""
    hint = find_suggestion("Ivanov", ["ivanov", "petrov"], "login")
    assert hint is not None
    assert hint.value == "ivanov"
    assert hint.already_exists
    assert "уже есть" in hint_text(hint).lower()


def test_gui_dialog_soft_hint_and_click(qapp, services):
    """Форма показывает подсказку и подставляет значение по клику."""
    pytest.importorskip("PyQt5")

    from ui.dialogs.computer_dialog import ComputerDialog
    from ui.dialogs.user_dialog import UserDialog

    services.users.create({"login": "ivanov", "fio": "Иванов Иван"})
    services.computers.create({
        "inventory_no": "INV-1", "model": "Aquarius", "serial_no": "SN-ABC",
    })

    dialog = ComputerDialog(services, None)
    dialog._fill_values()
    model = dialog.widgets["model"]
    model.setEditText("aquaris")
    dialog._update_soft_hint("model", "aquaris")
    hint = dialog.hints["model"]
    assert not hint.isHidden()
    assert "Aquarius" in hint.text()
    dialog._apply_soft_hint("model")
    assert model.currentText() == "Aquarius"
    assert hint.isHidden()

    serial = dialog.widgets["serial_no"]
    serial.setEditText("sn-abc")
    dialog._update_soft_hint("serial_no", "sn-abc")
    serial_hint = dialog.hints["serial_no"]
    assert not serial_hint.isHidden()
    assert "уже есть" in serial_hint.text().lower()
    dialog._apply_soft_hint("serial_no")
    assert serial.currentText() == "SN-ABC"

    users = UserDialog(services, None)
    users._fill_values()
    login = users.widgets["login"]
    assert not login.lineEdit().isReadOnly()
    login.setEditText("ivanov")
    users._update_soft_hint("login", "ivanov")
    login_hint = users.hints["login"]
    assert not login_hint.isHidden()
    assert "уже есть" in login_hint.text().lower()
    users._apply_soft_hint("login")
    assert login.currentText() == "ivanov"


def test_web_login_form_lists_existing_logins(services):
    """В веб-форме логина есть уже существующие логины для подсказки."""
    from web.forms import form_fields

    services.users.create({"login": "ivanov", "fio": "Иванов Иван"})
    fields = {item.name: item for item in form_fields(services.database, "users")}
    assert ("ivanov", "ivanov") in fields["login"].options


def test_web_form_has_soft_hint_markup():
    """Веб-форма содержит место для подсказки и пометку уникальных полей."""
    from web.forms import Choice, form_html
    from web.ui import FILTER_SCRIPT

    page = form_html("/entity/users", [
        Choice("login", "Логин", options=[("ivanov", "ivanov")]),
        Choice("model", "Модель", options=[("Aquarius", "Aquarius")]),
    ])
    assert "data-soft-hint" in page
    assert "class='soft-hint'" in page
    assert "data-unique='1'" in page
    assert "showSoftHint" in FILTER_SCRIPT
    assert "Уже есть" in FILTER_SCRIPT
