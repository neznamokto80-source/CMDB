"""Тесты формы записи: прокрутка реквизитов и видимые кнопки."""
from __future__ import annotations

from PyQt5.QtWidgets import QScrollArea

from ui.dialogs.entity_dialog import EntityDialog


def _dialog(services, entity: str) -> EntityDialog:
    """Форма сущности без записи."""
    dialog = EntityDialog.__new__(EntityDialog)
    dialog.ENTITY = entity
    EntityDialog.__init__(dialog, services, None, None)
    return dialog


def test_long_form_scrolls_and_keeps_buttons(qapp, services):
    """Реквизиты в прокрутке, кнопки «Сохранить» и «Отмена» — вне её."""
    dialog = _dialog(services, "computers")
    assert isinstance(dialog.scroll, QScrollArea)
    assert dialog.scroll.widget() is dialog.group
    # Кнопки не входят в прокручиваемую часть: они всегда видны.
    assert dialog.buttons.parent() is dialog
    assert dialog.scroll.widget().isAncestorOf(dialog.buttons) is False


def test_form_height_is_limited(qapp, services):
    """Высота формы ограничена, поэтому длинный список не растягивает окно."""
    dialog = _dialog(services, "computers")
    assert dialog.height() <= 700
