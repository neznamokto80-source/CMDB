"""
Дизайн-система CMDB для PyQt5.

Пакет даёт централизованные токены (цвета, отступы, радиусы, шрифты),
генератор QSS из одного шаблона, менеджер темы с сигналом смены и
минимальный набор общих виджетов. Старые модули ui.themes и ui.style
остаются обёртками совместимости.
"""
from __future__ import annotations

from ui.design import tokens, qss, theme, widgets, icons

__all__ = ["icons", "qss", "theme", "tokens", "widgets"]
