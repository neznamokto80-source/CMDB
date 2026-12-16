"""
Оформление веб-версии.

Веб-версия выглядит как программа: та же тёмная тема Catppuccin Mocha, то же
боковое меню разделов, та же карточка фильтров и таблица. Цвета взяты из
`ui/themes.py`, чтобы две версии не расходились.

Здесь только разметка и стили. Данные и маршруты — в `web/main.py`.
"""
from __future__ import annotations

import html
from dataclasses import dataclass, field as dc_field

from db.attrs import DICT_MENU_CODES, DICT_TITLES

#: Цвета из тёмной темы программы.
BG = "#1e1e2e"
BG_DEEP = "#181825"
SURFACE = "#313244"
BORDER = "#45475a"
TEXT = "#cdd6f4"
MUTED = "#6c7086"
HINT = "#9399b2"
ACCENT = "#89b4fa"
WARN = "#f9e2af"
DANGER = "#f38ba8"
OK = "#a6e3a1"

CSS = f"""
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: {BG}; color: {TEXT};
       font-family: "Segoe UI", system-ui, Arial, sans-serif; font-size: 13px; }}
a {{ color: {ACCENT}; text-decoration: none; }}
a:hover {{ text-decoration: underline; }}
.shell {{ display: flex; min-height: 100vh; }}
.sidebar {{ width: 210px; flex: 0 0 210px; background: {BG_DEEP};
            border: 1px solid {SURFACE}; border-radius: 10px;
            padding: 6px; margin: 8px 0 8px 8px; align-self: flex-start;
            position: sticky; top: 8px; }}
.sidebar .group {{ color: {MUTED}; font-size: 11px; padding: 10px 12px 4px;
                   letter-spacing: 1px; text-transform: uppercase; }}
/* Группа «Справочники»: по умолчанию скрыта, раскрывается по клику. */
.nav-group {{ margin: 2px 0; }}
.nav-group > summary {{ list-style: none; display: flex; align-items: center;
    cursor: pointer; color: {MUTED}; font-size: 11px; padding: 10px 12px 4px;
    letter-spacing: 1px; text-transform: uppercase; }}
.nav-group > summary::-webkit-details-marker {{ display: none; }}
.nav-group > summary::before {{ content: '▸'; display: inline-block;
    width: 16px; color: {HINT}; }}
.nav-group[open] > summary::before {{ content: '▾'; }}
.nav-group > summary:hover {{ color: {ACCENT}; }}
.sidebar a {{ display: block; color: {TEXT}; padding: 9px 12px;
              border-radius: 8px; margin: 1px 0; }}
.sidebar a:hover {{ background: {SURFACE}; text-decoration: none; }}
.sidebar a.active {{ background: {SURFACE}; color: {ACCENT}; font-weight: 600; }}
.content {{ flex: 1; padding: 10px 12px 24px; min-width: 0; }}
.topbar {{ display: flex; align-items: center; gap: 14px; padding: 2px 4px 10px; }}
.topbar .brand {{ font-size: 17px; font-weight: 700; }}
.topbar .who {{ margin-left: auto; color: {HINT}; }}
h1 {{ font-size: 16px; font-weight: 700; margin: 4px 0 2px; }}
h2 {{ font-size: 14px; font-weight: 600; color: {ACCENT}; margin: 18px 0 8px;
      letter-spacing: 1px; text-transform: uppercase; }}
.subtitle {{ color: {MUTED}; font-size: 12px; margin: 0 0 12px; }}
.panel {{ background: {BG_DEEP}; border: 1px solid {SURFACE};
          border-radius: 10px; padding: 12px 14px; margin: 0 0 10px; }}
.panel .title {{ color: {ACCENT}; font-weight: 600; font-size: 12px;
                 letter-spacing: 1px; text-transform: uppercase;
                 margin-bottom: 10px; }}
/* Фильтры сворачиваются, как в программе. */
details.panel > summary {{ list-style: none; display: flex; align-items: center;
    cursor: pointer; margin-bottom: 10px; }}
details.panel > summary::-webkit-details-marker {{ display: none; }}
details.panel > summary .title {{ margin-bottom: 0; }}
details.panel > summary .toggle-hint {{ margin-left: auto; color: {HINT};
    font-size: 11px; }}
details.panel > summary:hover .toggle-hint {{ color: {ACCENT}; }}
details.panel[open] > summary {{ margin-bottom: 10px; }}
details.panel:not([open]) {{ padding-bottom: 6px; }}
.filters {{ display: grid; gap: 8px 12px;
            grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); }}
.filters label {{ display: block; color: {HINT}; font-size: 11px;
                  margin-bottom: 3px; }}
/* Числовой фильтр: условие и поле в одной строке, как в программе. */
.filter-line {{ display: flex; align-items: center; gap: 6px; }}
.filter-line select {{ width: auto; flex: 0 0 auto; padding: 7px 10px;
    min-width: 88px; }}
.filter-line .combo {{ flex: 1; min-width: 0; }}
.filter-line .combo input {{ width: 100%; }}
.actions {{ display: flex; flex-wrap: wrap; gap: 8px; margin: 10px 0; }}
input, select, textarea {{ background: {SURFACE}; color: {TEXT};
    border: 1px solid {BORDER}; border-radius: 6px; padding: 7px 10px;
    font-size: 13px; font-family: inherit; width: 100%; }}
input:focus, select:focus, textarea:focus {{ border-color: {ACCENT};
    outline: none; }}
input[type=checkbox] {{ width: auto; }}
/* Ширина полей и служебные пометки: без встроенных style — их запрещает CSP. */
.w-220 {{ max-width: 220px; }}
.w-320 {{ max-width: 320px; }}
.w-340 {{ max-width: 340px; }}
.btn-block {{ width: 100%; }}
.hint-line {{ font-size: 11px; margin-top: 2px; }}
/* Поле со списком: ввод сужает список, как фильтр в Excel. */
.combo {{ position: relative; }}
.combo input {{ padding-right: 34px; }}
.combo-arrow {{ position: absolute; right: 1px; top: 1px; bottom: 1px;
    width: 30px; padding: 0; border: 0; border-left: 1px solid {BORDER};
    border-radius: 0 6px 6px 0; background: {BG_DEEP};
    color: {HINT}; cursor: pointer; font-size: 11px; }}
.combo-arrow:hover {{ color: {ACCENT}; }}
.combo-list {{ position: absolute; z-index: 30; left: 0; right: 0;
    top: calc(100% + 2px); max-height: 250px; overflow-y: auto;
    background: {BG_DEEP}; border: 1px solid {BORDER}; border-radius: 6px;
    box-shadow: 0 8px 18px rgba(0,0,0,.45); }}
.combo-item {{ padding: 7px 10px; cursor: pointer; color: {TEXT};
    font-size: 13px; }}
.combo-item:hover, .combo-item.active {{ background: {SURFACE};
    color: {ACCENT}; }}
.combo-empty {{ padding: 7px 10px; color: {MUTED}; font-size: 12px; }}
.btn {{ display: inline-block; border: 0; border-radius: 6px;
        padding: 8px 14px; font-size: 13px; font-family: inherit;
        background: {SURFACE}; color: {TEXT}; cursor: pointer;
        text-decoration: none; }}
.btn:hover {{ background: {BORDER}; text-decoration: none; }}
.btn-primary {{ background: {ACCENT}; color: #11111b; font-weight: 600; }}
.btn-danger {{ background: {DANGER}; color: #11111b; font-weight: 600; }}
.btn-ghost {{ background: transparent; border: 1px solid {BORDER}; }}
.table-wrap {{ width: 100%; overflow-x: auto; border-radius: 10px; }}
.row-actions {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }}
.row-actions form, td form {{ margin: 0; }}
.row-actions .btn {{ padding: 6px 10px; font-size: 12px; white-space: nowrap; }}
table {{ border-collapse: collapse; width: 100%; background: {BG_DEEP};
         border: 1px solid {SURFACE}; border-radius: 10px; overflow: hidden; }}
th {{ background: {BG_DEEP}; color: {ACCENT}; font-weight: 700;
      text-align: center; padding: 10px 12px; border-bottom: 1px solid {SURFACE};
      white-space: nowrap; }}
td {{ padding: 7px 12px; border-bottom: 1px solid #2a2a3c; white-space: nowrap; }}
tr:hover td {{ background: #26263a; }}
td.number, th.number {{ text-align: right; }}
.foot {{ color: {MUTED}; font-size: 11px; margin-top: 8px; }}
.card {{ background: {BG_DEEP}; border: 1px solid {SURFACE};
         border-radius: 10px; padding: 14px 16px; margin-bottom: 12px; }}
.card .title {{ color: {ACCENT}; font-weight: 600; letter-spacing: 1px;
                text-transform: uppercase; font-size: 12px; margin-bottom: 10px; }}
.grid {{ display: grid; gap: 10px 14px;
         grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); }}
.grid label {{ display: block; color: {HINT}; font-size: 11px;
               margin-bottom: 3px; }}
.chip {{ display: inline-block; border-radius: 8px; padding: 3px 9px;
         font-size: 11px; font-weight: 600; background: {SURFACE};
         color: {ACCENT}; border: 1px solid {BORDER}; }}
.chip.warn {{ color: {WARN}; border-color: {WARN}; }}
.chip.danger {{ color: {DANGER}; border-color: {DANGER}; }}
.chip.ok {{ color: {OK}; border-color: {OK}; }}
.error {{ background: #3b2632; border: 1px solid {DANGER}; color: {DANGER};
          border-radius: 6px; padding: 8px 12px; margin: 0 0 10px;
          font-weight: 600; }}
.login {{ max-width: 360px; margin: 12vh auto; background: {BG_DEEP};
          border: 1px solid {SURFACE}; border-radius: 12px; padding: 24px; }}
.login h1 {{ text-align: center; }}
.login .hint {{ color: {HINT}; font-size: 12px; margin-top: 12px; }}
.muted {{ color: {MUTED}; }}
/* Телефон: одна колонка, крупные кнопки, меню сверху. */
@media (max-width: 760px) {{
  .shell {{ display: block; }}
  .sidebar {{ width: auto; margin: 8px; position: static; }}
  .sidebar a {{ display: inline-block; padding: 10px 12px; }}
  .sidebar .group {{ display: none; }}
  .content {{ padding: 6px 10px 20px; }}
  .filters, .grid {{ grid-template-columns: 1fr; }}
  .btn {{ padding: 12px 16px; font-size: 15px; }}
  input, select {{ padding: 11px 12px; font-size: 16px; }}
  table {{ display: block; overflow-x: auto; }}
  h1 {{ font-size: 18px; }}
}}
/* Камера телефона: картинка и крупные кнопки отметки. */
.scanner {{ display: none; margin: 8px 0; }}
.scanner video {{ width: 100%; max-width: 480px; border-radius: 10px;
                  border: 1px solid {BORDER}; background: #000; }}
.mark-big {{ display: flex; gap: 10px; flex-wrap: wrap; }}
.mark-big .btn {{ flex: 1; min-width: 140px; padding: 16px;
                  font-size: 16px; }}
.queue-note {{ color: {WARN}; font-weight: 600; }}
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

  // Кнопка «Отмена»: назад по истории браузера.
  document.querySelectorAll('[data-back]').forEach(function (button) {
    button.addEventListener('click', function (event) {
      event.preventDefault();
      window.history.back();
    });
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
    ("/search", "Поиск", False),
    ("/entity/workplaces", "Рабочие места", False),
    ("/inventory", "Инвентаризация", False),
    ("/reports", "Отчёты", False),
    ("/reminders", "Напоминания", False),
)
#: Раздел «Справочники»: как в программе, скрыт по умолчанию.
REFERENCE_SECTIONS: tuple[tuple[str, str, bool], ...] = (
    ("/entity/users", "Пользователи", False),
    ("/cartridges", "Картриджи", False),
    ("/entity/computers", "ПК", False),
    ("/entity/laptops", "Ноутбуки", False),
    ("/entity/printers", "Принтеры", False),
    ("/entity/monitors", "Мониторы", False),
    ("/entity/phones", "Телефоны", False),
)
#: Последние разделы.
LAST_SECTIONS: tuple[tuple[str, str, bool], ...] = (
    ("/software", "Программы и лицензии", False),
    ("/audit", "Журнал изменений", False),
    ("/settings", "Настройки", True),
    ("/accounts", "Учётные записи", True),
    ("/server", "Веб-сервер", True),
)


def esc(value) -> str:
    """Безопасный текст для HTML."""
    return html.escape("" if value is None else str(value))


def _menu_link(href: str, label: str, active: str) -> str:
    marker = " class='active'" if active == href else ""
    return f"<a href='{esc(href)}'{marker}>{esc(label)}</a>"


def filter_script(nonce: str = "") -> str:
    """Скрипт страницы с номером CSP: встроенные скрипты без номера запрещены."""
    marker = f" nonce='{esc(nonce)}'" if nonce else ""
    return FILTER_SCRIPT.replace("<script>", f"<script{marker}>")


def inventory_script(nonce: str = "") -> str:
    """Скрипт инвентаризации с номером CSP."""
    marker = f" nonce='{esc(nonce)}'" if nonce else ""
    return INVENTORY_SCRIPT.replace("<script>", f"<script{marker}>")


def layout(title: str, account: dict | None, body: str, active: str = "",
           subtitle: str = "", nonce: str = "") -> str:
    """Страница с боковым меню, как в программе."""
    sidebar = ""
    topbar = ""
    if account is not None:
        is_admin = str(account.get("role")) == "admin"
        links = [_menu_link(href, label, active)
                 for href, label, admin_only in SECTIONS
                 if is_admin or not admin_only]
        reference_links = [
            _menu_link(href, label, active)
            for href, label, admin_only in REFERENCE_SECTIONS
            if is_admin or not admin_only
        ]
        for code in DICT_MENU_CODES:
            dict_title = DICT_TITLES.get(code, code)
            reference_links.append(
                _menu_link(f"/dictionary/{code}", dict_title, active)
            )
            if code == "model":
                # Статусы — сразу под Моделями, как в программе.
                reference_links.append(_menu_link("/statuses", "Статусы", active))
        links.append(
            "<details class='nav-group'><summary>Справочники</summary>"
            + "".join(reference_links) + "</details>"
        )
        links += [_menu_link(href, label, active)
                  for href, label, admin_only in LAST_SECTIONS
                  if is_admin or not admin_only]
        sidebar = f"<div class='sidebar'>{''.join(links)}</div>"
        scope = f" · {account.get('department')}" if account.get("department") else ""
        topbar = (
            "<div class='topbar'><span class='brand'>CMDB</span>"
            f"<span class='who'>{esc(account.get('login'))} "
            f"({esc(account.get('role'))}{esc(scope)})</span>"
            "<form method='post' action='/logout'>"
            "<button class='btn btn-ghost'>Выйти</button></form></div>"
        )
    marker = f" nonce='{esc(nonce)}'" if nonce else ""
    return (
        "<!doctype html><html lang='ru'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{esc(title)} — CMDB</title><style{marker}>{CSS}</style>"
        "</head><body>"
        f"<div class='shell'>{sidebar}<div class='content'>"
        f"{topbar}<h1>{esc(title)}</h1>"
        + (f"<p class='subtitle'>{subtitle}</p>" if subtitle else "")
        + f"{body}</div></div>{filter_script(nonce)}</body></html>"
    )


def login_layout(body: str, nonce: str = "") -> str:
    """Страница входа без меню."""
    marker = f" nonce='{esc(nonce)}'" if nonce else ""
    return (
        "<!doctype html><html lang='ru'><head><meta charset='utf-8'>"
        "<title>Вход — CMDB</title>"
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
            f"<td{' class=number' if index in sheet.numeric else ''}>{cell}</td>"
            for index, cell in enumerate(row)
        )
        + "</tr>"
        for row in sheet.rows
    )
    if not sheet.rows:
        body = (
            f"<tr><td colspan='{max(1, len(sheet.columns))}' class='muted'>"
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
    "SECTIONS",
    "REFERENCE_SECTIONS",
    "LAST_SECTIONS",
    "FILTER_SCRIPT",
    "INVENTORY_SCRIPT",
    "filter_script",
    "inventory_script",
    "Table",
    "card",
    "chip",
    "error_block",
    "esc",
    "layout",
    "login_layout",
    "render_table",
]
