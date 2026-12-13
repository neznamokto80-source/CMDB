"""Тесты фильтров: список со вводом сужается по части текста."""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QCompleter

from ui.widgets.filter_panel import FilterPanel
from utils.fields import Field

FIELDS = (
    Field("status", "Статус", kind="combo"),
    Field("os", "Операционная система"),
    Field("ram_gb", "ОЗУ, ГБ", kind="int"),
)

OPTIONS = {
    "status": [("active", "Активен"), ("repair", "В ремонте"),
               ("storage", "На складе")],
    "os": [("Windows 10", "Windows 10"), ("Windows 11", "Windows 11"),
           ("Astra Linux", "Astra Linux")],
    "ram_gb": [("8", "8"), ("16", "16"), ("32", "32")],
}


def _panel(qapp) -> FilterPanel:
    """Панель фильтров с известными значениями."""
    return FilterPanel(FIELDS, lambda field, others: OPTIONS[field.name])


def test_every_field_has_editable_list(qapp):
    """У всех полей есть ввод и список значений."""
    panel = _panel(qapp)
    assert set(panel.combos) == {"status", "os", "ram_gb"}
    for combo in panel.combos.values():
        assert combo.isEditable(), "можно напечатать своё значение"
        assert combo.count() > 0, "список заполнен"
        assert combo.completer().filterMode() == Qt.MatchContains


def test_list_narrows_by_part_of_text(qapp):
    """Набранный текст сужает список, как фильтр в Excel."""
    panel = _panel(qapp)
    combo = panel.combos["os"]
    completer = combo.completer()
    completer.setCompletionPrefix("win")
    assert completer.completionModel().rowCount() == 2
    completer.setCompletionPrefix("linux")
    assert completer.completionModel().rowCount() == 1
    completer.setCompletionPrefix("zzz")
    assert completer.completionModel().rowCount() == 0


def test_typed_label_means_status_code(qapp):
    """«Активен» в поле — это статус active для поиска."""
    panel = _panel(qapp)
    panel.combos["status"].setEditText("Актив")
    assert panel.values() == {"status": "active"}


def test_typing_narrows_and_reset_clears(qapp):
    """Ввод в любом поле становится условием поиска."""
    panel = _panel(qapp)
    panel.combos["os"].setEditText("astra")
    panel.combos["ram_gb"].setEditText("16")
    # Часть подписи с единственным совпадением — уже готовое значение.
    assert panel.values() == {"os": "Astra Linux", "ram_gb": "16"}
    panel.reset()
    assert panel.values() == {}
