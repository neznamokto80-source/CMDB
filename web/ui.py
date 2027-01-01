"""
Оформление веб-версии: та же дизайн-система, что у программы.

Цвета — из палитры DARK/LIGHT (ui/themes.py). Тема переключается ссылкой
/theme и хранится в cookie cmdb_theme. Разметка и стили — здесь, данные —
в web/main.py.
"""
from __future__ import annotations

import html
from dataclasses import dataclass, field as dc_field
from datetime import datetime
from urllib.parse import quote

from db.attrs import DICT_MENU_CODES, DICT_TITLES

try:
    from utils.config import load_config
except Exception:  # noqa: BLE001
    load_config = None


def _portal_enabled() -> bool:
    import os
    env = os.environ.get("CMDB_PORTAL_ENABLED")
    if env is not None and str(env).strip() != "":
        return str(env).strip().lower() not in (
            "0", "false", "no", "off", "disabled"
        )
    if load_config is not None:
        try:
            cfg = load_config()
            section = cfg.section("portal") if hasattr(cfg, "section") else {}
            if isinstance(section, dict) and "enabled" in section:
                return bool(section.get("enabled"))
        except Exception:  # noqa: BLE001
            pass
    return True

#: Тёмная тема (Modern Enterprise Desktop UI).
DARK = {
    "bg": "#111827",
    "sidebar": "#0B1220",
    "surface": "#1B2636",
    "surface2": "#243247",
    "text": "#F1F5F9",
    "muted": "#94A3B8",
    "accent": "#06B6D4",
    "ok": "#10B981",
    "warn": "#F59E0B",
    "error": "#EF4444",
    "border": "#243247",
    "hover": "#243247",
    "input": "#111827",
    "header": "#0B1220",
    "alt": "#16202E",
    "selection": "#1E3A4A",
    "accent-text": "#0B1220",
}

#: Светлая тема.
LIGHT = {
    "bg": "#F5F7FA",
    "sidebar": "#FFFFFF",
    "surface": "#FFFFFF",
    "surface2": "#EDF2F7",
    "text": "#172033",
    "muted": "#64748B",
    "accent": "#0891B2",
    "ok": "#059669",
    "warn": "#D97706",
    "error": "#DC2626",
    "border": "#DCE3EC",
    "hover": "#EDF2F7",
    "input": "#FFFFFF",
    "header": "#FFFFFF",
    "alt": "#F8FAFC",
    "selection": "#E0F2F7",
    "accent-text": "#FFFFFF",
}

#: Совместимость: цвета тёмной темы.
BG = DARK["bg"]
BG_DEEP = DARK["sidebar"]
SURFACE = DARK["surface"]
BORDER = DARK["border"]
TEXT = DARK["text"]
MUTED = DARK["muted"]
HINT = DARK["muted"]
ACCENT = DARK["accent"]
WARN = DARK["warn"]
DANGER = DARK["error"]
OK = DARK["ok"]


def _vars(tokens: dict) -> str:
    """CSS-переменные из словаря токенов."""
    return "\n".join(f"  --{name}: {value};" for name, value in tokens.items())


CSS = f"""
:root {{
{_vars(DARK)}
}}
html[data-theme='light'] {{
{_vars(LIGHT)}
}}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; }}
body {{ background: var(--bg); color: var(--text);
  font-family: "Segoe UI", "Segoe UI Variable", system-ui, Arial, sans-serif;
  font-size: 13px; }}
a {{ color: var(--accent); text-decoration: none; }}
a:hover {{ text-decoration: underline; }}
.shell {{ display: flex; min-height: 100vh; }}
.sidebar {{ width: 232px; flex: 0 0 232px; background: var(--sidebar);
  border-right: 1px solid var(--border); padding: 10px 8px;
  position: sticky; top: 0; height: 100vh; overflow-y: auto;
  display: flex; flex-direction: column; }}
.conn-card {{ margin-top: auto; padding: 10px; display: flex;
  flex-direction: column; gap: 10px; background: var(--surface);
  border: 1px solid var(--border); border-radius: 10px; }}
.conn-row {{ display: flex; gap: 8px; align-items: flex-start; }}
.conn-dot {{ width: 10px; height: 10px; border-radius: 50%;
  background: var(--ok); flex: 0 0 10px; margin-top: 3px; }}
.conn-sync {{ width: 16px; height: 16px; flex: 0 0 16px; color: var(--muted);
  display: inline-flex; }}
.conn-cap {{ display: block; color: var(--muted); font-size: 11px; line-height: 1.3; }}
.conn-val {{ display: block; color: var(--text); font-size: 12px;
  font-weight: 600; line-height: 1.3; }}
.side-brand {{ display: flex; align-items: center; gap: 8px; padding: 4px 8px 12px;
  font-size: 16px; font-weight: 700; color: var(--text); }}
.side-brand svg {{ color: var(--muted); }}
.sidebar a {{ display: flex; align-items: center; gap: 9px; color: var(--text);
  padding: 8px 10px; border-radius: 6px; margin: 1px 0; font-size: 13px; }}
.sidebar a svg {{ flex: 0 0 16px; opacity: .8; }}
.sidebar a:hover {{ background: var(--hover); text-decoration: none; }}
.sidebar a.active {{ background: var(--selection); color: var(--accent);
  font-weight: 600; }}
.sidebar a.active svg {{ opacity: 1; }}
.nav-group {{ margin: 2px 0; }}
.nav-group > summary {{ list-style: none; display: flex; align-items: center;
  gap: 9px; cursor: pointer; color: var(--muted); font-size: 12px;
  padding: 8px 10px 4px; }}
.nav-group > summary::-webkit-details-marker {{ display: none; }}
.nav-group > summary::before {{ content: '▸'; width: 10px; }}
.nav-group[open] > summary::before {{ content: '▾'; }}
.nav-group > summary:hover {{ color: var(--accent); }}
.side-foot {{ margin-top: 14px; padding: 10px; border-top: 1px solid var(--border);
  color: var(--muted); font-size: 11px; }}
.side-foot b {{ color: var(--ok); }}
.content {{ flex: 1; padding: 0 18px 24px; min-width: 0; }}
.topbar {{ display: flex; align-items: center; gap: 10px; padding: 10px 0 12px;
  margin-bottom: 4px; border-bottom: 1px solid var(--border); }}
.top-search {{ flex: 1; max-width: 420px; position: relative; }}
.top-search input {{ padding-left: 30px; background: var(--surface); }}
.top-search::before {{ content: '⌕'; position: absolute; left: 10px; top: 6px;
  color: var(--muted); }}
.topbar .spacer {{ flex: 1; }}
.icon-btn {{ display: inline-flex; align-items: center; justify-content: center;
  width: 32px; height: 32px; border-radius: 6px; border: 1px solid transparent;
  color: var(--muted); background: transparent; cursor: pointer; }}
.icon-btn:hover {{ background: var(--surface2); border-color: var(--border);
  color: var(--text); text-decoration: none; }}
.who {{ display: flex; flex-direction: column; line-height: 1.2; }}
.who b {{ font-size: 12px; color: var(--text); }}
.who span {{ font-size: 11px; color: var(--muted); }}
h1 {{ font-size: 22px; font-weight: 700; margin: 14px 0 2px; }}
h2 {{ font-size: 15px; font-weight: 600; color: var(--text); margin: 16px 0 8px; }}
.subtitle {{ color: var(--muted); font-size: 12px; margin: 0 0 12px; }}
.panel {{ background: var(--surface); border: 1px solid var(--border);
  border-radius: 8px; padding: 12px 14px; margin: 0 0 10px; }}
.panel .title {{ color: var(--text); font-weight: 600; font-size: 15px;
  margin-bottom: 10px; }}
details.panel > summary {{ list-style: none; display: flex; align-items: center;
  cursor: pointer; margin-bottom: 10px; }}
details.panel > summary::-webkit-details-marker {{ display: none; }}
details.panel > summary .title {{ margin-bottom: 0; }}
details.panel > summary .toggle-hint {{ margin-left: auto; color: var(--muted);
  font-size: 11px; }}
details.panel > summary:hover .toggle-hint {{ color: var(--accent); }}
details.panel[open] > summary {{ margin-bottom: 10px; }}
details.panel:not([open]) {{ padding-bottom: 6px; }}
.filters {{ display: grid; gap: 10px 12px;
  grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); align-items: end; }}
.filters > div {{ display: flex; flex-direction: column; min-width: 0; }}
/* Подпись занимает одинаковую высоту: поля стоят на одном уровне. */
.filters label {{ display: flex; align-items: flex-end; min-height: 30px;
  color: var(--muted); font-size: 11px; line-height: 14px; margin-bottom: 4px; }}
.filter-line {{ display: flex; align-items: center; gap: 6px; }}
.filter-line select {{ width: auto; flex: 0 0 auto; padding: 7px 10px;
  min-width: 88px; }}
.filter-line .combo {{ flex: 1; min-width: 0; }}
.filter-line .combo input {{ width: 100%; }}
.actions {{ display: flex; flex-wrap: wrap; gap: 8px; margin: 10px 0; }}
input, select, textarea {{ background: var(--input); color: var(--text);
  border: 1px solid var(--border); border-radius: 6px; padding: 7px 10px;
  font-size: 13px; font-family: inherit; width: 100%; }}
input:focus, select:focus, textarea:focus {{ border-color: var(--accent);
  outline: none; }}
input[type=checkbox] {{ width: auto; }}
.w-220 {{ max-width: 220px; }}
.w-320 {{ max-width: 320px; }}
.w-340 {{ max-width: 340px; }}
.btn-block {{ width: 100%; }}
.hint-line {{ font-size: 11px; margin-top: 2px; color: var(--muted); }}
.soft-hint {{ font-size: 12px; margin-top: 4px; }}
.soft-hint a {{ color: var(--accent); cursor: pointer; }}
.combo {{ position: relative; }}
.combo input {{ padding-right: 34px; }}
.combo-arrow {{ position: absolute; right: 1px; top: 1px; bottom: 1px;
  width: 30px; padding: 0; border: 0; border-left: 1px solid var(--border);
  border-radius: 0 6px 6px 0; background: var(--surface2); color: var(--muted);
  cursor: pointer; font-size: 11px; }}
.combo-arrow:hover {{ color: var(--accent); }}
.combo-list {{ position: absolute; z-index: 30; left: 0; right: 0;
  top: calc(100% + 2px); max-height: 250px; overflow-y: auto;
  background: var(--surface); border: 1px solid var(--border);
  border-radius: 6px; box-shadow: 0 8px 18px rgba(0,0,0,.35); }}
.combo-item {{ padding: 7px 10px; cursor: pointer; color: var(--text);
  font-size: 13px; }}
.combo-item:hover, .combo-item.active {{ background: var(--selection);
  color: var(--accent); }}
.combo-empty {{ padding: 7px 10px; color: var(--muted); font-size: 12px; }}
.btn {{ display: inline-flex; align-items: center; gap: 6px;
  border: 1px solid var(--border); border-radius: 6px; padding: 7px 14px;
  font-size: 13px; font-family: inherit; background: var(--surface2);
  color: var(--text); cursor: pointer; text-decoration: none; }}
.btn:hover {{ border-color: var(--accent); text-decoration: none; }}
.btn-primary {{ background: var(--accent); color: var(--accent-text);
  border-color: var(--accent); font-weight: 600; }}
.btn-primary:hover {{ filter: brightness(1.08); }}
.btn-danger {{ background: transparent; color: var(--error);
  border-color: var(--error); font-weight: 600; }}
.btn-danger:hover {{ background: var(--error); color: #FFFFFF; }}
.btn-ghost {{ background: transparent; }}
.table-wrap {{ width: 100%; overflow-x: auto; overflow-y: auto;
  border-radius: 8px; scrollbar-gutter: stable; }}
.row-actions {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }}
.row-actions form, td form {{ margin: 0; }}
.row-actions .btn {{ padding: 5px 10px; font-size: 12px; white-space: nowrap; }}
table {{ border-collapse: collapse; width: 100%; min-width: 0;
  table-layout: auto;
  background: var(--surface);
  border: 1px solid var(--border); border-radius: 8px; overflow: hidden; }}
th {{ background: var(--header); color: var(--muted); font-weight: 600;
  font-size: 11px; text-align: left; padding: 9px 12px;
  border-bottom: 1px solid var(--border); white-space: normal;
  overflow-wrap: anywhere; word-break: break-word; }}
td {{ padding: 7px 12px; border-bottom: 1px solid var(--border);
  white-space: normal; overflow-wrap: break-word; vertical-align: top; }}
.table-wrap td:first-child {{ white-space: normal; overflow-wrap: anywhere; }}
tbody tr:nth-child(even) td {{ background: var(--alt); }}
tr:hover td {{ background: var(--hover); }}
td.number, th.number {{ text-align: right; }}
.foot {{ color: var(--muted); font-size: 11px; margin-top: 8px; }}
.card {{ background: var(--surface); border: 1px solid var(--border);
  border-radius: 8px; padding: 14px 16px; margin-bottom: 12px; }}
.card .title {{ color: var(--text); font-weight: 600; font-size: 15px;
  margin-bottom: 10px; }}
.grid {{ display: grid; gap: 10px 14px;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); align-items: end; }}
.grid > div {{ display: flex; flex-direction: column; min-width: 0; }}
.grid label {{ display: flex; align-items: flex-end; min-height: 30px;
  color: var(--muted); font-size: 11px; line-height: 14px; margin-bottom: 4px; }}
/* Вспомогательные классы вместо атрибута style: CSP запрещает встроенные стили. */
.span-all {{ grid-column: 1 / -1; }}
.inline-form {{ display: inline; }}
.inline-actions {{ display: inline-flex; flex-wrap: nowrap; align-items: center;
  gap: 8px; margin: 0; max-width: 100%; }}
.inline-actions input {{ width: 180px; flex: 0 1 180px; min-width: 120px; }}
.inline-field {{ display: flex; align-items: center; gap: 8px; margin: 0; }}
.check-label {{ display: flex; align-items: center; gap: 6px; margin: 0;
  color: inherit; }}
.check-inline {{ display: inline-flex; align-items: center; gap: 4px;
  margin-right: 10px; }}
.mt-12 {{ margin-top: 12px; }}
.pre-wrap {{ white-space: pre-wrap; }}
/* Плитки шаблонов портала: ссылки-карточки в сетке, не налезают друг на друга. */
.tile-grid {{ display: grid; gap: 10px;
  grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); }}
.tile {{ display: block; background: var(--surface2); border: 1px solid var(--border);
  border-radius: 8px; padding: 12px 14px; color: var(--text);
  text-decoration: none; }}
.tile:hover {{ border-color: var(--accent); text-decoration: none; }}
.tile b {{ display: block; font-size: 14px; margin-bottom: 4px; color: var(--text); }}
.tile span {{ display: block; color: var(--muted); font-size: 12px; line-height: 1.4; }}
/* Мультивыбор техники в формах и портале. */
.checkbox-list {{ display: flex; flex-direction: column; gap: 4px;
  max-height: 190px; overflow-y: auto; padding: 6px 8px;
  border: 1px solid var(--border); border-radius: 6px; background: var(--input);
  margin-top: 4px; }}
.checkbox-list label.checkbox, label.checkbox {{ display: flex; align-items: center;
  gap: 8px; flex: 0 0 auto; min-height: 24px; margin: 0; padding: 3px 2px;
  color: var(--text); font-size: 13px; line-height: 1.3; cursor: pointer; }}
label.checkbox input {{ margin: 0; flex: 0 0 auto; }}
.checkbox-empty {{ margin: 4px 0 0; color: var(--muted); font-size: 12px; }}
.other-ke {{ margin-top: 8px; }}
.other-ke > summary {{ list-style: none; display: inline-flex; cursor: pointer; }}
.other-ke > summary::-webkit-details-marker {{ display: none; }}
.other-ke .checkbox-list {{ max-height: 230px; }}
.help h1 {{ font-size: 20px; margin: 4px 0 8px; }}
.help h2 {{ font-size: 15px; margin: 14px 0 6px; }}
.help p, .help li {{ line-height: 1.5; }}
.help pre {{ background: var(--input); border: 1px solid var(--border);
  border-radius: 6px; padding: 8px 10px; overflow-x: auto; white-space: pre-wrap; }}
.help code {{ background: var(--surface2); border-radius: 4px; padding: 1px 4px; }}
.chip {{ display: inline-block; border-radius: 10px; padding: 2px 9px;
  font-size: 11px; font-weight: 600; background: var(--surface2);
  color: var(--muted); border: 1px solid var(--border); }}
.chip.ok {{ color: var(--text); border-color: var(--ok);
  background: rgba(16, 185, 129, .18);
  background: color-mix(in srgb, var(--ok) 18%, var(--surface)); }}
.chip.info {{ color: var(--text); border-color: var(--accent);
  background: rgba(6, 182, 212, .18);
  background: color-mix(in srgb, var(--accent) 18%, var(--surface)); }}
.chip.warn {{ color: var(--text); border-color: var(--warn);
  background: rgba(245, 158, 11, .18);
  background: color-mix(in srgb, var(--warn) 18%, var(--surface)); }}
.chip.danger {{ color: var(--text); border-color: var(--error);
  background: rgba(239, 68, 68, .18);
  background: color-mix(in srgb, var(--error) 18%, var(--surface)); }}
.chip.muted {{ color: var(--text); border-color: var(--border);
  background: var(--surface2); }}
.error {{ background: var(--surface2); border: 1px solid var(--error);
  color: var(--error); border-radius: 6px; padding: 8px 12px; margin: 0 0 10px;
  font-weight: 600; }}
.login {{ max-width: 380px; margin: 12vh auto; background: var(--surface);
  border: 1px solid var(--border); border-radius: 10px; padding: 24px; }}
.login h1 {{ text-align: center; font-size: 20px; }}
.login .hint {{ color: var(--muted); font-size: 12px; margin-top: 12px; }}
.muted {{ color: var(--muted); }}
/* Обзор: карточки, распределения, списки. */
.stats {{ display: grid; gap: 10px;
  grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); margin: 0 0 12px; }}
.stat {{ background: var(--surface); border: 1px solid var(--border);
  border-radius: 8px; padding: 12px 14px; }}
.stat .t {{ color: var(--muted); font-size: 12px; }}
.stat .v {{ color: var(--text); font-size: 24px; font-weight: 700; margin: 2px 0; }}
.stat .n {{ color: var(--muted); font-size: 11px; }}
.two-col {{ display: grid; gap: 12px;
  grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); margin-bottom: 12px; }}
.bar-row {{ display: grid; grid-template-columns: 130px 1fr 80px; gap: 8px;
  align-items: center; padding: 4px 0; }}
.bar-row .bar {{ height: 6px; background: var(--surface2); border-radius: 3px;
  overflow: hidden; }}
.bar-row .bar i {{ display: block; height: 100%; background: var(--accent);
  border-radius: 3px; }}
.bar-row .num {{ text-align: right; color: var(--muted); font-size: 11px; }}
.list-row {{ display: flex; gap: 8px; align-items: baseline; padding: 5px 0;
  border-bottom: 1px solid var(--border); }}
.list-row:last-child {{ border-bottom: none; }}
.list-row .grow {{ flex: 1; min-width: 0; }}
.list-row .meta {{ color: var(--muted); font-size: 11px; white-space: nowrap; }}
.quick {{ display: grid; gap: 6px; }}
.quick .btn {{ justify-content: center; }}
/* Обзор инфраструктуры: заголовок, карточки, таблица, диаграмма. */
.page-head {{ display: flex; align-items: flex-start; gap: 12px; }}
.page-head .page-actions {{ margin-left: auto; display: flex; align-items: center;
  gap: 10px; padding-top: 12px; }}
.theme-pill {{ display: inline-flex; gap: 2px; padding: 3px;
  background: var(--surface); border: 1px solid var(--border); border-radius: 18px; }}
.theme-pill a {{ display: inline-flex; align-items: center; justify-content: center;
  width: 30px; height: 26px; border-radius: 14px; color: var(--muted); }}
.theme-pill a:hover {{ background: var(--hover); text-decoration: none; }}
.theme-pill a.active {{ background: var(--accent); color: var(--accent-text); }}
.ov-cards {{ display: grid; grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 12px; margin: 0 0 12px; }}
.ov-status-row {{ display: flex; align-items: center; gap: 10px;
  padding: 6px 0; border-bottom: 1px solid var(--border); }}
.ov-status-row:last-child {{ border-bottom: none; }}
.ov-status-row .name {{ flex: 1; font-size: 13px; }}
.ov-status-row .num {{ min-width: 54px; text-align: right; font-weight: 600; }}
.ov-status-row .pct {{ min-width: 44px; text-align: right; color: var(--muted);
  font-size: 12px; }}
.ov-quick {{ display: flex; flex-wrap: wrap; gap: 8px; }}
.ov-quick .btn {{ padding: 9px 14px; }}
.ov-card {{ display: flex; justify-content: space-between; gap: 10px;
  background: var(--surface); border: 1px solid var(--border);
  border-radius: 10px; padding: 14px; }}
.ov-card .t {{ color: var(--muted); font-size: 12px; font-weight: 600; }}
.ov-card .v {{ color: var(--text); font-size: 26px; font-weight: 700;
  margin: 4px 0 2px; line-height: 1.15; }}
.ov-card .n {{ font-size: 11px; font-weight: 600; color: var(--muted); }}
.ov-card .n.ok {{ color: var(--ok); }}
.ov-card .n.warn {{ color: var(--warn); }}
.badge {{ width: 42px; height: 42px; border-radius: 10px; flex: 0 0 42px;
  display: inline-flex; align-items: center; justify-content: center; }}
.badge.blue {{ background: rgba(6, 182, 212, .16); color: var(--accent); }}
.badge.green {{ background: rgba(16, 185, 129, .16); color: var(--ok); }}
.badge.orange {{ background: rgba(245, 158, 11, .16); color: var(--warn); }}
.badge.violet {{ background: rgba(139, 92, 246, .16); color: #8B5CF6; }}
.ov-panel-head {{ display: flex; align-items: center; gap: 8px; margin-bottom: 10px; }}
.ov-panel-head .title {{ margin: 0; }}
.ov-panel-head .tools {{ margin-left: auto; display: flex; align-items: center; gap: 8px; }}
.ov-panel-head .tools .btn {{ padding: 6px 12px; font-size: 12px; }}
.ov-menu {{ position: relative; }}
.ov-menu > summary {{ list-style: none; cursor: pointer; }}
.ov-menu > summary::-webkit-details-marker {{ display: none; }}
.ov-menu-body {{ position: absolute; right: 0; top: calc(100% + 4px); z-index: 20;
  min-width: 200px; display: flex; flex-direction: column; padding: 4px;
  background: var(--surface); border: 1px solid var(--border); border-radius: 8px;
  box-shadow: 0 8px 20px rgba(0, 0, 0, .35); }}
.ov-menu-body a {{ padding: 7px 10px; border-radius: 6px; color: var(--text);
  font-size: 12px; }}
.ov-menu-body a:hover {{ background: var(--hover); text-decoration: none; }}
.ov-menu-body a.active {{ color: var(--accent); font-weight: 600; }}
.ov-table {{ border: none; background: transparent; width: 100%; }}
.ov-table th {{ background: transparent; border-top: 1px solid var(--border);
  border-bottom: 1px solid var(--border); padding: 8px 10px; }}
.ov-table td {{ padding: 8px 10px; }}
.ov-table tbody tr:nth-child(even) td {{ background: transparent; }}
.ov-table th a {{ color: var(--muted); }}
.ov-table th.sorted a {{ color: var(--accent); }}
.ov-table td {{ vertical-align: middle; padding-top: 8px; padding-bottom: 8px; }}
.ov-table .dev {{ display: inline-flex; align-items: center; gap: 8px; }}
.ov-table .dev svg {{ color: var(--muted); flex: 0 0 16px; }}
.ov-table .dim {{ color: var(--muted); }}
.ov-pager {{ display: flex; align-items: center; gap: 6px; margin-top: 10px; }}
.ov-pager .grow {{ flex: 1; color: var(--muted); font-size: 12px; }}
.ov-pager a, .ov-pager span.pg {{ display: inline-flex; align-items: center;
  justify-content: center; min-width: 28px; height: 28px; padding: 0 6px;
  border: 1px solid var(--border); border-radius: 6px; color: var(--text);
  font-size: 12px; }}
.ov-pager a:hover {{ border-color: var(--accent); text-decoration: none; }}
.ov-pager a.cur {{ background: var(--accent); border-color: var(--accent);
  color: var(--accent-text); font-weight: 700; }}
.ov-pager a.disabled {{ opacity: .35; pointer-events: none; }}
.ov-bottom {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px; align-items: start; }}
.ov-chart {{ display: flex; align-items: center; gap: 16px; }}
.ov-chart svg {{ flex: 0 0 150px; }}
.ov-legend {{ flex: 1; display: flex; flex-direction: column; gap: 7px; min-width: 0; }}
.ov-legend .row {{ display: flex; align-items: center; gap: 8px; font-size: 13px; }}
.ov-legend .dot {{ width: 10px; height: 10px; border-radius: 50%; flex: 0 0 10px; }}
.ov-legend .dot.c0 {{ background: var(--accent); }}
.ov-legend .dot.c1 {{ background: #3B82F6; }}
.ov-legend .dot.c2 {{ background: var(--warn); }}
.ov-legend .dot.c3 {{ background: #8B5CF6; }}
.ov-legend .dot.c4 {{ background: #64748B; }}
.ov-legend .val {{ margin-left: auto; color: var(--muted); font-size: 12px;
  white-space: nowrap; }}
.ov-legend .name {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.ov-all {{ margin-top: 12px; }}
.ov-all .btn {{ width: 100%; justify-content: center; }}
.ov-changes .change {{ display: flex; align-items: center; gap: 10px;
  padding: 7px 0; border-bottom: 1px solid var(--border); }}
.ov-changes .change:last-child {{ border-bottom: none; }}
.change .badge {{ width: 30px; height: 30px; border-radius: 8px; flex: 0 0 30px; }}
.change .txt {{ flex: 1; min-width: 0; }}
.change .txt b {{ display: block; font-size: 12px; font-weight: 600;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.change .txt span {{ color: var(--muted); font-size: 11px; }}
.change .when {{ color: var(--muted); font-size: 11px; white-space: nowrap; }}
@media (max-width: 900px) {{
  .sidebar {{ width: 190px; flex-basis: 190px; }}
  .content {{ padding: 0 12px 20px; }}
  .ov-cards {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
}}
@media (max-width: 760px) {{
  .shell {{ display: block; }}
  .sidebar {{ width: auto; height: auto; position: static; border-right: none;
    border-bottom: 1px solid var(--border); }}
  .sidebar a {{ display: inline-flex; padding: 9px 10px; }}
  .side-foot {{ display: none; }}
  .topbar {{ flex-wrap: wrap; }}
  .top-search {{ order: 5; max-width: none; flex-basis: 100%; }}
  .filters, .grid {{ grid-template-columns: 1fr; }}
  .page-head {{ flex-wrap: wrap; }}
  .page-head .page-actions {{ margin-left: 0; padding-top: 0; }}
  .ov-cards {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  .ov-bottom {{ grid-template-columns: 1fr; }}
  .ov-chart {{ flex-wrap: wrap; justify-content: center; }}
  .btn {{ padding: 10px 14px; }}
  input, select {{ padding: 10px 12px; font-size: 16px; }}
  h1 {{ font-size: 19px; }}
}}
.scanner {{ display: none; margin: 8px 0; }}
.scanner video {{ width: 100%; max-width: 480px; border-radius: 8px;
  border: 1px solid var(--border); background: #000; }}
.mark-big {{ display: flex; gap: 10px; flex-wrap: wrap; }}
.mark-big .btn {{ flex: 1; min-width: 140px; padding: 16px; font-size: 16px; }}
.queue-note {{ color: var(--warn); font-weight: 600; }}
progress.bar {{ width: 100%; height: 6px; appearance: none; -webkit-appearance: none;
  border: none; background: var(--surface2); border-radius: 3px; overflow: hidden; }}
progress.bar::-webkit-progress-bar {{ background: var(--surface2); border-radius: 3px; }}
progress.bar::-webkit-progress-value {{ background: var(--accent); border-radius: 3px; }}
progress.bar::-moz-progress-bar {{ background: var(--accent); border-radius: 3px; }}
:focus-visible {{ outline: 2px solid var(--accent); outline-offset: 2px; }}
.skip-link {{ position: absolute; left: -9999px; top: 0; z-index: 100;
  background: var(--surface); color: var(--text); padding: 8px 12px; }}
.skip-link:focus {{ left: 8px; top: 8px; }}
.empty-state {{ padding: 28px 12px; text-align: center; color: var(--muted); }}
@media (max-width: 760px) {{
  .table-wrap table, .table-wrap thead, .table-wrap tbody,
  .table-wrap th, .table-wrap td, .table-wrap tr {{ display: block; width: 100%; }}
  .table-wrap thead {{ display: none; }}
  .table-wrap tr {{ border: 1px solid var(--border); border-radius: 8px;
    margin-bottom: 10px; padding: 6px 8px; background: var(--surface); }}
  .table-wrap td {{ border: none; padding: 5px 0; text-align: left; }}
  .table-wrap td::before {{ content: attr(data-label); display: block;
    font-size: 11px; color: var(--muted); }}
  .table-wrap td.number {{ text-align: left; }}
}}
@media (prefers-reduced-motion: reduce) {{
  *, *::before, *::after {{ transition: none !important; animation: none !important; }}
}}
"""

#: Свёрнутые фильтры остаются свёрнутыми при переходах: состояние в браузере.
FILTER_SCRIPT = """
<script>
(function () {
  document.querySelectorAll('details.panel[data-key]').forEach(function (box) {
    var key = 'cmdb_filters_' + box.dataset.key;
    var hint = box.querySelector('.toggle-hint');
    function label() {
      if (hint) hint.textContent = box.open ? 'Свернуть' : 'Развернуть';
    }
    // По умолчанию фильтры скрыты; открытыми их оставил сам пользователь.
    try {
      box.open = window.localStorage.getItem(key) === 'open';
    } catch (error) {
      box.open = false;
    }
    label();
    box.addEventListener('toggle', function () {
      label();
      try {
        window.localStorage.setItem(key, box.open ? 'open' : 'closed');
      } catch (error) {}
    });
  });

  // Поле со списком: набрали часть текста — в списке остались подходящие.
  document.querySelectorAll('.combo').forEach(function (wrap) {
    var input = wrap.querySelector('input');
    var arrow = wrap.querySelector('.combo-arrow');
    var list = wrap.querySelector('.combo-list');
    if (!input || !arrow || !list) return;
    var items = Array.prototype.slice.call(list.querySelectorAll('.combo-item'));
    var empty = list.querySelector('.combo-empty');

    function visibleItems() {
      return items.filter(function (item) { return !item.hidden; });
    }

    function applyFilter() {
      var query = input.value.trim().toLowerCase();
      var shown = 0;
      items.forEach(function (item) {
        var text = (item.dataset.label || item.textContent).toLowerCase();
        var match = !query || text.indexOf(query) >= 0;
        item.hidden = !match;
        if (match) shown += 1;
      });
      if (empty) empty.hidden = shown > 0;
    }

    function open() {
      document.querySelectorAll('.combo-list').forEach(function (other) {
        if (other !== list) other.hidden = true;
      });
      applyFilter();
      list.hidden = false;
    }

    function close() {
      list.hidden = true;
      items.forEach(function (item) { item.classList.remove('active'); });
    }

    arrow.addEventListener('click', function (event) {
      event.preventDefault();
      if (list.hidden) { open(); } else { close(); }
      input.focus();
    });

    input.addEventListener('input', function () { open(); });
    input.addEventListener('focus', function () { open(); });
    input.addEventListener('keydown', function (event) {
      if (event.key === 'Escape') { close(); return; }
      if (event.key === 'ArrowDown') {
        event.preventDefault(); open();
        var first = visibleItems()[0];
        if (first) first.classList.add('active');
      }
    });

    items.forEach(function (item) {
      item.addEventListener('mousedown', function (event) {
        event.preventDefault();
        input.value = item.dataset.value || item.textContent.trim();
        close();
        input.dispatchEvent(new Event('change', { bubbles: true }));
      });
    });

    document.addEventListener('click', function (event) {
      if (!wrap.contains(event.target)) close();
    });
  });

  // Мягкая подсказка существующего значения: клик подставляет его в поле.
  function normalizeHint(value) {
    return String(value || '').replace(/ё/g, 'е').replace(/Ё/g, 'Е')
      .trim().replace(/\s+/g, ' ').toLowerCase();
  }
  function isHintWord(text) {
    return text.length >= 4 && /^[a-zа-я]+$/.test(text);
  }
  function hintDistance(a, b) {
    if (Math.abs(a.length - b.length) > 2) return 3;
    var prev = [], cur, i, j;
    for (j = 0; j <= b.length; j++) prev[j] = j;
    for (i = 1; i <= a.length; i++) {
      cur = [i];
      for (j = 1; j <= b.length; j++) {
        cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1,
          prev[j - 1] + (a.charAt(i - 1) === b.charAt(j - 1) ? 0 : 1));
      }
      prev = cur;
    }
    return prev[b.length];
  }
  function showSoftHint(input) {
    var box = document.getElementById(input.dataset.softHint);
    if (!box) return;
    var query = normalizeHint(input.value);
    if (!query) { box.hidden = true; return; }
    var field = input.dataset.field || '';
    var kind = input.dataset.kind || '';
    var unique = input.dataset.unique === '1';
    var noFuzzy = ['serial_no', 'mac', 'ip', 'phone', 'phone_number',
                   'imei', 'inventory_no', 'code', 'ke'].indexOf(field) >= 0 ||
                  ['int', 'float', 'ip', 'mac'].indexOf(kind) >= 0;
    var options = input.list ? Array.prototype.slice.call(input.list.options) : [];
    var best = null;
    var seen = {};
    options.forEach(function (option) {
      var value = String(option.value || option.textContent || '').trim();
      if (!value || seen[value]) return;
      seen[value] = true;
      var candidate = normalizeHint(value);
      if (!candidate) return;
      if (candidate === query) {
        if (!best || best.kind !== 'exact') best = { value: value, kind: 'exact' };
        return;
      }
      if (noFuzzy || (best && best.kind === 'exact')) return;
      if (!isHintWord(query) || !isHintWord(candidate)) return;
      var dist = hintDistance(query, candidate);
      if (dist >= 1 && dist <= 2 && (!best || dist < best.dist)) {
        best = { value: value, kind: 'similar', dist: dist };
      }
    });
    if (!best) { box.hidden = true; return; }
    if (best.kind === 'exact' && !unique &&
        String(input.value).trim() === best.value) {
      box.hidden = true; return;
    }
    var label = best.kind === 'exact'
      ? (unique ? 'Уже есть: ' : 'Есть значение: ') + best.value
      : 'Похожее значение: ' + best.value;
    box.textContent = '';
    var link = document.createElement('a');
    link.href = '#';
    link.textContent = label;
    link.addEventListener('mousedown', function (event) { event.preventDefault(); });
    link.addEventListener('click', function (event) {
      event.preventDefault();
      input.value = best.value;
      box.hidden = true;
      input.dispatchEvent(new Event('change', { bubbles: true }));
    });
    box.appendChild(link);
    box.hidden = false;
  }
  document.querySelectorAll('input[data-soft-hint]').forEach(function (input) {
    input.addEventListener('input', function () { showSoftHint(input); });
  });

  // Выбор вида техники сразу показывает номера этого вида.
  document.querySelectorAll('select[data-submit]').forEach(function (select) {
    select.addEventListener('change', function () {
      if (select.form) select.form.submit();
    });
  });

  // Подтверждение удаления без встроенных обработчиков: CSP их запрещает.
  document.querySelectorAll('[data-confirm]').forEach(function (form) {
    form.addEventListener('submit', function (event) {
      if (!window.confirm(form.dataset.confirm)) {
        event.preventDefault();
        return false;
      }
      return true;
    });
  });

  // Сохранение условий фильтра: имя спрашиваем и отправляем вместе с формой.
  document.querySelectorAll('[data-save-filter]').forEach(function (button) {
    button.addEventListener('click', function () {
      var form = button.closest('form');
      if (!form) return;
      var name = window.prompt('Название условий:');
      if (!name || !name.trim()) return;
      var input = form.querySelector('#save-filter-name');
      if (input) input.value = name.trim();
      form.submit();
    });
  });

  // Кнопка «Отмена»: назад по истории браузера.
  document.querySelectorAll('[data-back]').forEach(function (button) {
    button.addEventListener('click', function (event) {
      event.preventDefault();
      window.history.back();
    });
  });

  // Клавиатура: «/» — поиск, Escape — закрыть список подсказок.
  document.addEventListener('keydown', function (event) {
    var target = event.target;
    var typing = target && (target.tagName === 'INPUT' ||
      target.tagName === 'TEXTAREA' || target.tagName === 'SELECT' ||
      target.isContentEditable);
    if (event.key === '/' && !typing) {
      var search = document.querySelector('.top-search input');
      if (search) { event.preventDefault(); search.focus(); }
    }
  });
})();
</script>
"""

#: Инвентаризация с телефона: камера и очередь без сети.
INVENTORY_SCRIPT = """
<script>
(function () {
  var queueKey = 'cmdb_inventory_queue';

  function readQueue() {
    try { return JSON.parse(window.localStorage.getItem(queueKey) || '[]'); }
    catch (error) { return []; }
  }
  function saveQueue(items) {
    try { window.localStorage.setItem(queueKey, JSON.stringify(items)); }
    catch (error) {}
  }
  function note(text) {
    var box = document.getElementById('queue-note');
    if (!box) return;
    box.textContent = text;
    box.hidden = !text;
  }
  function send(entry) {
    var body = new FormData();
    Object.keys(entry.data).forEach(function (key) {
      body.append(key, entry.data[key]);
    });
    return fetch(entry.action, { method: 'POST', body: body,
                                 credentials: 'same-origin' });
  }
  function flush() {
    var items = readQueue();
    if (!items.length) return;
    var left = [];
    var chain = Promise.resolve();
    items.forEach(function (entry) {
      chain = chain.then(function () {
        return send(entry).then(function (answer) {
          if (!answer.ok) left.push(entry);
        }).catch(function () { left.push(entry); });
      });
    });
    chain.then(function () {
      saveQueue(left);
      if (left.length) { note('Не отправлено: ' + left.length); return; }
      note('');
      window.location.reload();
    });
  }

  window.addEventListener('online', flush);
  if (navigator.onLine) { flush(); }
  else { note('Нет сети: отметки сохранены в браузере и уйдут позже.'); }

  document.querySelectorAll('form.offline-queue').forEach(function (form) {
    form.addEventListener('submit', function (event) {
      if (navigator.onLine) return;
      event.preventDefault();
      var data = {};
      new FormData(form).forEach(function (value, key) { data[key] = value; });
      var items = readQueue();
      items.push({ action: form.action, data: data });
      saveQueue(items);
      note('Нет сети: отметка сохранена (в очереди ' + items.length + ').');
    });
  });

  var open = document.getElementById('scan-open');
  var box = document.getElementById('scanner');
  var video = document.getElementById('scan-video');
  var status = document.getElementById('scan-status');
  var stopButton = document.getElementById('scan-stop');
  if (!open || !box || !video) return;
  var stream = null;

  function codeFrom(text) {
    var match = String(text || '').match(/\\/i\\/([^\\/?#]+)/);
    return match ? decodeURIComponent(match[1]) : String(text || '').trim();
  }
  function stop() {
    if (stream) {
      stream.getTracks().forEach(function (track) { track.stop(); });
      stream = null;
    }
    box.style.display = 'none';
  }
  function submitCode(code) {
    var input = document.getElementById('scan-code');
    var form = document.getElementById('scan-form');
    if (input) input.value = code;
    if (form) {
      if (form.requestSubmit) form.requestSubmit(); else form.submit();
    }
  }
  open.addEventListener('click', function () {
    if (!('BarcodeDetector' in window)) {
      status.textContent = 'Браузер не читает QR камерой. Наберите номер в поле.';
      return;
    }
    navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } })
      .then(function (media) {
        stream = media;
        video.srcObject = media;
        video.play();
        box.style.display = 'block';
        status.textContent = 'Наведите камеру на QR-код наклейки.';
        var detector = new window.BarcodeDetector(
          { formats: ['qr_code', 'code_128', 'ean_13'] });
        function tick() {
          if (!stream) return;
          detector.detect(video).then(function (codes) {
            if (codes && codes.length) {
              var code = codeFrom(codes[0].rawValue);
              stop(); submitCode(code); return;
            }
            requestAnimationFrame(tick);
          }).catch(function () { requestAnimationFrame(tick); });
        }
        requestAnimationFrame(tick);
      })
      .catch(function (error) {
        status.textContent = 'Камера недоступна: ' + error.message +
          '. Нужен https:// или localhost.';
      });
  });
  if (stopButton) stopButton.addEventListener('click', stop);
})();
</script>
"""

#: Пункты бокового меню: ссылка, подпись, нужна ли роль администратора.
SECTIONS: tuple[tuple[str, str, bool], ...] = (
    ("/overview", "Обзор", False),
    ("/search", "Поиск", False),
    ("/drafts", "Черновики", False),
    ("/entity/workplaces", "Рабочие места", False),
    ("/entity/users", "Пользователи", False),
    ("/tickets", "Заявки и изменения", False),
    ("/org", "Подразделения и локации", False),
    ("/software", "Программы и лицензии", False),
    ("/inventory", "Инвентаризация", False),
    ("/reports", "Отчёты", False),
    ("/audit", "История изменений", False),
)
#: Группа «Компьютеры»: ПК и ноутбуки.
COMPUTER_SECTIONS: tuple[tuple[str, str, bool], ...] = (
    ("/entity/computers", "ПК", False),
    ("/entity/laptops", "Ноутбуки", False),
)
#: Группа «Оборудование»: виды техники и картриджи.
EQUIPMENT_SECTIONS: tuple[tuple[str, str, bool], ...] = (
    ("/entity/printers", "Принтеры", False),
    ("/entity/monitors", "Мониторы", False),
    ("/entity/phones", "Телефоны", False),
    ("/cartridges", "Картриджи", False),
)
#: Раздел «Справочники»: как в программе, скрыт по умолчанию.
REFERENCE_SECTIONS: tuple[tuple[str, str, bool], ...] = ()
#: Последние разделы.
LAST_SECTIONS: tuple[tuple[str, str, bool], ...] = (
    ("/reminders", "Напоминания", False),
    ("/itsm/groups", "Рабочие группы и SLA", True),
    ("/settings", "Настройки", True),
    ("/security", "Моя безопасность", False),
    ("/accounts", "Учётные записи", True),
    ("/server", "Веб-сервер", True),
)

#: Дополнительные разделы от модулей-расширений (например, ITSM).
#: Формат пункта: (ссылка, подпись, только для администратора).
_EXTRA_NAV: dict[str, list[tuple[str, str, bool]]] = {
    "main": [],
    "computers": [],
    "equipment": [],
    "reference": [],
    "last": [],
    "portal": [],
}


def register_sections(*, main=(), computers=(), equipment=(),
                      reference=(), last=(), portal=()) -> None:
    """Подключает разделы меню из внешнего модуля (ядро их не знает).

    portal — пункты для роли заявителя; остальные — для остальных ролей.
    Повторный вызов добавляет пункты к уже зарегистрированным.
    """
    groups = {
        "main": main, "computers": computers, "equipment": equipment,
        "reference": reference, "last": last, "portal": portal,
    }
    for name, items in groups.items():
        for item in items:
            href, label, admin_only = item
            entry = (str(href), str(label), bool(admin_only))
            if entry not in _EXTRA_NAV[name]:
                _EXTRA_NAV[name].append(entry)


def clear_registered_sections() -> None:
    """Очищает дополнительные разделы меню (для тестов и перезапуска)."""
    for items in _EXTRA_NAV.values():
        items.clear()


def _nav_items(group: str, base=()) -> tuple[tuple[str, str, bool], ...]:
    """Базовые пункты меню плюс пункты, подключённые модулями."""
    return tuple(base) + tuple(_EXTRA_NAV[group])

#: Иконки меню: единый линейный стиль (16 px, толщина 1.8).
_ICON_PATHS = {
    "overview": "<rect x='3' y='3' width='7' height='7' rx='1'/>"
                "<rect x='14' y='3' width='7' height='7' rx='1'/>"
                "<rect x='3' y='14' width='7' height='7' rx='1'/>"
                "<rect x='14' y='14' width='7' height='7' rx='1'/>",
    "search": "<circle cx='11' cy='11' r='6'/><path d='M20 20l-4.5-4.5'/>",
    "computer": "<rect x='3' y='4' width='18' height='12' rx='2'/>"
                "<path d='M8 20h8M12 16v4'/>",
    "laptop": "<rect x='4' y='5' width='16' height='10' rx='2'/>"
              "<path d='M2 19h20'/>",
    "boxes": "<path d='M12 3l4 2.2v4.6L12 12 8 9.8V5.2z'/>"
             "<path d='M6 12l4 2.2v4.6L6 21l-4-2.2v-4.6z'/>"
             "<path d='M18 12l4 2.2v4.6L18 21l-4-2.2v-4.6z'/>"
             "<path d='M8 5.2L4 7.4M16 5.2l4 2.2M6 14.2l-4 2.2M18 14.2l4 2.2'/>",
    "device": "<rect x='3' y='5' width='18' height='14' rx='2'/>"
              "<path d='M7 10h10M7 14h6'/>",
    "workplace": "<path d='M3 7h18M5 7v13M19 7v13M5 13h14'/>",
    "user": "<circle cx='12' cy='8' r='4'/>"
            "<path d='M4 21c0-4.5 16-4.5 16 0'/>",
    "software": "<rect x='3' y='4' width='18' height='16' rx='2'/>"
                "<path d='M3 9h18M8 13v3M12 13v3'/>",
    "inventory": "<rect x='4' y='3' width='16' height='18' rx='2'/>"
                 "<path d='M8 8h8M8 12h8M8 16h5'/>",
    "report": "<path d='M4 20h16M7 20v-7M12 20V5M17 20v-9'/>",
    "history": "<circle cx='12' cy='12' r='9'/><path d='M12 7v5l3 2'/>",
    "dictionary": "<rect x='4' y='3' width='16' height='18' rx='2'/>"
                  "<path d='M8 3v18'/>",
    "settings": "<circle cx='12' cy='12' r='3'/>"
                "<circle cx='12' cy='12' r='8'/>",
    "link": "<rect x='3' y='9' width='9' height='6' rx='3'/>"
            "<rect x='12' y='9' width='9' height='6' rx='3'/>",
    "bell": "<path d='M6 17c1.5-2 1.5-4 1.5-6a4.5 4.5 0 019 0c0 2 0 4 1.5 6z'/>"
            "<path d='M10 20h4'/>",
    "sun": "<circle cx='12' cy='12' r='4'/>"
           "<path d='M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5"
           "M17.5 17.5L19 19M19 5l-1.5 1.5M6.5 17.5L5 19'/>",
    "moon": "<path d='M20 14A8 8 0 019 4a8 8 0 1011 10z'/>",
    "menu": "<path d='M4 6h16M4 12h16M4 18h16'/>",
    "plus": "<path d='M12 5v14M5 12h14'/>",
    "check": "<circle cx='12' cy='12' r='9'/><path d='M8 12.5l2.7 2.7L16 9.5'/>",
    "wrench": "<path d='M14.5 6.5a4 4 0 00-5.2 5.2L4 17l3 3 5.3-5.3a4 4 0 005.2-5.2l-2.6 2.6-2.4-2.4z'/>",
    "note": "<path d='M6 3h9l4 4v14H6z'/><path d='M9 12h7M9 16h5'/>",
    "edit": "<path d='M4 20h4l11-11-4-4L4 16z'/><path d='M13.5 6.5l4 4'/>",
    "filter": "<path d='M3 5h18l-7 8v6l-4 2v-8z'/>",
    "download": "<path d='M12 4v11M7.5 11.5L12 16l4.5-4.5M4 20h16'/>",
    "dots": "<circle cx='5' cy='12' r='1.4'/><circle cx='12' cy='12' r='1.4'/><circle cx='19' cy='12' r='1.4'/>",
    "left": "<path d='M15 5l-7 7 7 7'/>",
    "right": "<path d='M9 5l7 7-7 7'/>",
    "sync": "<path d='M20 12a8 8 0 11-2.3-5.6'/><path d='M20 4v5h-5'/>",
}

#: Иконка пункта меню по ссылке.
_LINK_ICONS = {
    "/overview": "overview",
    "/search": "search",
    "/drafts": "note",
    "/entity/computers": "computer",
    "/entity/laptops": "laptop",
    "/entity/printers": "device",
    "/entity/monitors": "computer",
    "/entity/phones": "device",
    "/entity/workplaces": "workplace",
    "/entity/users": "user",
    "/software": "software",
    "/inventory": "inventory",
    "/reports": "report",
    "/audit": "history",
    "/cartridges": "device",
    "/reminders": "bell",
    "/settings": "settings",
    "/accounts": "user",
    "/server": "device",
    "/help": "report",
}


def icon(name: str, size: int = 16) -> str:
    """Встроенная SVG-иконка единого стиля."""
    body = _ICON_PATHS.get(name, _ICON_PATHS["overview"])
    return (
        f"<svg width='{size}' height='{size}' viewBox='0 0 24 24' fill='none' "
        "stroke='currentColor' stroke-width='1.8' stroke-linecap='round' "
        f"stroke-linejoin='round' aria-hidden='true'>{body}</svg>"
    )


def esc(value) -> str:
    """Безопасный текст для HTML."""
    return html.escape("" if value is None else str(value))


def _menu_link(href: str, label: str, active: str) -> str:
    marker = " class='active'" if active == href else ""
    name = _LINK_ICONS.get(href, "dictionary")
    return (
        f"<a href='{esc(href)}'{marker}>{icon(name)}<span>{esc(label)}</span></a>"
    )


def filter_script(nonce: str = "") -> str:
    """Скрипт страницы с номером CSP: встроенные скрипты без номера запрещены."""
    marker = f" nonce='{esc(nonce)}'" if nonce else ""
    return FILTER_SCRIPT.replace("<script>", f"<script{marker}>")


def inventory_script(nonce: str = "") -> str:
    """Скрипт инвентаризации с номером CSP."""
    marker = f" nonce='{esc(nonce)}'" if nonce else ""
    return INVENTORY_SCRIPT.replace("<script>", f"<script{marker}>")


def layout(title: str, account: dict | None, body: str, active: str = "",
           subtitle: str = "", nonce: str = "", theme: str = "dark",
           next_url: str = "", actions: str = "") -> str:
    """Страница с верхней панелью и боковым меню, как в программе."""
    sidebar = ""
    topbar = ""
    if account is not None and str(account.get("role")) == "requester":
        if not _portal_enabled():
            links = [_menu_link("/help", "Справка", active)]
        else:
            links = [
                _menu_link("/portal", "Портал заявителя", active),
                _menu_link("/portal/new", "Подать заявку", active),
                _menu_link("/portal/tickets", "Мои заявки", active),
                _menu_link("/security", "Моя безопасность", active),
                _menu_link("/help", "Справка", active),
            ]
            links += [_menu_link(href, label, active)
                      for href, label, admin_only in _nav_items("portal")
                      if not admin_only]
        sync_time = datetime.now().strftime("%H:%M")
        sidebar = (
            "<div class='sidebar'>"
            f"<div class='side-brand'>{icon('boxes', 20)}<span>CMDB</span></div>"
            f"{''.join(links)}"
            "</div>"
        )
        role_label = "Заявитель"
        topbar = (
            "<div class='topbar'><span class='spacer'></span>"
            f"<div class='who'><b>{esc(account.get('login'))}</b>"
            f"<span>{esc(role_label)}</span></div>"
            "<form method='post' action='/logout'>"
            "<button class='btn btn-ghost'>Выйти</button></form></div>"
        )
    elif account is not None:
        is_admin = str(account.get("role")) == "admin"
        sections = _nav_items("main", SECTIONS)
        if not _portal_enabled():
            sections = tuple(item for item in sections
                            if item[0] not in ("/tickets",))
        links = [_menu_link(href, label, active)
                 for href, label, admin_only in sections
                 if is_admin or not admin_only]
        computer_links = [
            _menu_link(href, label, active)
            for href, label, admin_only in _nav_items("computers", COMPUTER_SECTIONS)
            if is_admin or not admin_only
        ]
        links.append(
            "<details class='nav-group'><summary>Компьютеры</summary>"
            + "".join(computer_links) + "</details>"
        )
        equipment_links = [
            _menu_link(href, label, active)
            for href, label, admin_only in _nav_items("equipment", EQUIPMENT_SECTIONS)
            if is_admin or not admin_only
        ]
        links.append(
            "<details class='nav-group'><summary>Оборудование</summary>"
            + "".join(equipment_links) + "</details>"
        )
        reference_links = []
        for code in DICT_MENU_CODES:
            dict_title = DICT_TITLES.get(code, code)
            reference_links.append(
                _menu_link(f"/dictionary/{code}", dict_title, active)
            )
            if code == "model":
                reference_links.append(_menu_link("/statuses", "Статусы", active))
        links.append(
            "<details class='nav-group'><summary>Справочники</summary>"
            + "".join(reference_links) + "</details>"
        )
        last_sections = _nav_items("last", LAST_SECTIONS)
        if not _portal_enabled():
            last_sections = tuple(item for item in last_sections
                                 if item[0] not in ("/itsm/groups",))
        links += [_menu_link(href, label, active)
                  for href, label, admin_only in last_sections
                  if is_admin or not admin_only]
        links.append(_menu_link("/help", "Справка", active))
        sync_time = datetime.now().strftime("%H:%M")
        sidebar = (
            "<div class='sidebar'>"
            f"<div class='side-brand'>{icon('boxes', 20)}<span>CMDB</span></div>"
            f"{''.join(links)}"
            "<div class='conn-card'>"
            "<div class='conn-row'><span class='conn-dot'></span>"
            "<div><span class='conn-cap'>База данных</span>"
            "<b class='conn-val'>Подключено</b></div></div>"
            f"<div class='conn-row'><span class='conn-sync'>{icon('sync', 16)}</span>"
            "<div><span class='conn-cap'>Синхронизация</span>"
            f"<b class='conn-val'>Сегодня, {sync_time}</b></div></div>"
            "</div></div>"
        )
        scope = f" · {account.get('department')}" if account.get("department") else ""
        role = str(account.get("role") or "")
        role_label = {"admin": "Администратор", "editor": "Редактор",
                      "viewer": "Просмотр",
                      "requester": "Заявитель"}.get(role, role)
        target = next_url or active or "/overview"
        if theme == "light":
            toggle = (
                f"<a class='icon-btn' href='/theme?next={quote(target, safe='/')}'"
                f" title='Тёмная тема'>{icon('moon', 18)}</a>"
            )
        else:
            toggle = (
                f"<a class='icon-btn' href='/theme?next={quote(target, safe='/')}'"
                f" title='Светлая тема'>{icon('sun', 18)}</a>"
            )
        topbar = (
            "<div class='topbar'>"
            "<form class='top-search' method='get' action='/search'>"
            "<input name='q' placeholder='Поиск по CMDB…' aria-label='Поиск'>"
            "</form>"
            "<span class='spacer'></span>"
            f"<a class='icon-btn' href='{esc(target)}' title='Обновить'>"
            f"{icon('sync', 18)}</a>"
            f"{toggle}"
            f"<div class='who'><b>{esc(account.get('login'))}</b>"
            f"<span>{esc(role_label)}{esc(scope)}</span></div>"
            "<form method='post' action='/logout'>"
            "<button class='btn btn-ghost'>Выйти</button></form></div>"
        )
    marker = f" nonce='{esc(nonce)}'" if nonce else ""
    theme_attr = "light" if theme == "light" else "dark"
    return (
        f"<!doctype html><html lang='ru' data-theme='{theme_attr}'><head>"
        "<meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{esc(title)} — CMDB</title>"
        "<link rel='icon' href='/favicon.ico'>"
        f"<style{marker}>{CSS}</style>"
        "</head><body>"
        f"<div class='shell'>{sidebar}<div class='content'>"
        f"{topbar}<div class='page-head'><div><h1>{esc(title)}</h1>"
        + (f"<p class='subtitle'>{subtitle}</p>" if subtitle else "")
        + "</div>"
        + (f"<div class='page-actions'>{actions}</div>" if actions else "")
        + f"</div>{body}</div></div>{filter_script(nonce)}</body></html>"
    )


def login_layout(body: str, nonce: str = "", theme: str = "dark") -> str:
    """Страница входа без меню."""
    marker = f" nonce='{esc(nonce)}'" if nonce else ""
    theme_attr = "light" if theme == "light" else "dark"
    return (
        f"<!doctype html><html lang='ru' data-theme='{theme_attr}'><head>"
        "<meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<title>Вход — CMDB</title>"
        "<link rel='icon' href='/favicon.ico'>"
        f"<style{marker}>{CSS}</style></head><body>{body}</body></html>"
    )


@dataclass
class Table:
    """Готовая таблица: подписи колонок и строки из HTML-ячеек."""

    columns: list[str]
    rows: list[list[str]] = dc_field(default_factory=list)
    numeric: tuple[int, ...] = ()
    foot: str = ""
    empty: str = "Записей нет — измените фильтры."


def render_table(sheet: Table) -> str:
    head = "".join(
        f"<th{' class=number' if index in sheet.numeric else ''}>"
        f"{esc(label)}</th>"
        for index, label in enumerate(sheet.columns)
    )
    body = "".join(
        "<tr>"
        + "".join(
            f"<td data-label='{esc(sheet.columns[index] if index < len(sheet.columns) else '')}'"
            f"{' class=number' if index in sheet.numeric else ''}>{cell}</td>"
            for index, cell in enumerate(row)
        )
        + "</tr>"
        for row in sheet.rows
    )
    if not sheet.rows:
        body = (
            f"<tr><td colspan='{max(1, len(sheet.columns))}' class='muted empty-state'>"
            f"{esc(sheet.empty)}</td></tr>"
        )
    foot = f"<p class='foot'>{esc(sheet.foot)}</p>" if sheet.foot else ""
    return (
        f"<div class='table-wrap'><table><thead><tr>{head}</tr></thead>"
        f"<tbody>{body}</tbody></table></div>{foot}"
    )


def card(title: str, body: str) -> str:
    """Блок с заголовком, как группа формы в программе."""
    return f"<div class='card'><div class='title'>{esc(title)}</div>{body}</div>"


def error_block(text: str) -> str:
    return f"<p class='error'>{esc(text)}</p>" if text else ""


def chip(text: str, tone: str = "") -> str:
    return f"<span class='chip{' ' + tone if tone else ''}'>{esc(text)}</span>"


__all__ = [
    "CSS",
    "DARK",
    "LIGHT",
    "SECTIONS",
    "COMPUTER_SECTIONS",
    "EQUIPMENT_SECTIONS",
    "REFERENCE_SECTIONS",
    "LAST_SECTIONS",
    "register_sections",
    "clear_registered_sections",
    "FILTER_SCRIPT",
    "INVENTORY_SCRIPT",
    "filter_script",
    "inventory_script",
    "icon",
    "Table",
    "card",
    "chip",
    "error_block",
    "esc",
    "layout",
    "login_layout",
    "render_table",
]
