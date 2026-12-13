"""
Наклейки с инвентарными номерами.

Печать идёт через браузер: приложение пишет HTML-файл и открывает его.
Наклейки идут по три в ряд, крупным номером. Если установлена библиотека
qrcode, рядом печатается QR-код с номером; без неё остаётся текст.
"""
from __future__ import annotations

import base64
import html
from pathlib import Path
from urllib.parse import quote


def label_url(public_url: str, number: str) -> str:
    """Адрес отметки для QR: http://сервер:8000/i/номер.

    Пустой public_url — пустая строка: в QR останется только номер.
    """
    base = str(public_url or "").strip().rstrip("/")
    if not base or not str(number or "").strip():
        return ""
    return f"{base}/i/{quote(str(number).strip(), safe='')}"


def _qr_data_uri(text: str) -> str:
    """QR-код картинкой base64; пустая строка, если библиотеки нет."""
    try:
        import qrcode  # type: ignore
        from io import BytesIO
    except ImportError:
        return ""
    image = qrcode.make(text)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def render_labels(rows: list[dict], title: str = "Наклейки") -> str:
    """HTML-страница наклеек. rows: number, title, serial."""
    cards = []
    for row in rows:
        number = str(row.get("number") or "")
        name = html.escape(str(row.get("title") or ""))
        serial = html.escape(str(row.get("serial") or ""))
        qr = _qr_data_uri(str(row.get("url") or number))
        qr_html = f'<img class="qr" src="{qr}" alt="">' if qr else ""
        cards.append(
            '<div class="label">'
            f'<div class="number">{html.escape(number)}</div>'
            f'<div class="name">{name}</div>'
            f'<div class="serial">{serial}</div>'
            f"{qr_html}"
            "</div>"
        )
    body = "\n".join(cards) or "<p>Нет строк для печати.</p>"
    return f"""<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8">
<title>{html.escape(title)}</title>
<style>
  body {{ font-family: Arial, sans-serif; margin: 12px; }}
  .grid {{ display: flex; flex-wrap: wrap; gap: 8px; }}
  .label {{ width: 32%; border: 1px dashed #999; padding: 10px;
            box-sizing: border-box; page-break-inside: avoid; }}
  .number {{ font-size: 22px; font-weight: bold; }}
  .name {{ font-size: 12px; margin-top: 4px; }}
  .serial {{ font-size: 12px; color: #444; }}
  .qr {{ width: 80px; height: 80px; margin-top: 6px; }}
  @media print {{ .label {{ border-color: #ccc; }} }}
</style></head>
<body><h3>{html.escape(title)}</h3><div class="grid">
{body}
</div></body></html>
"""


def write_labels(path: Path, rows: list[dict], title: str = "Наклейки") -> Path:
    """Пишет файл наклеек и возвращает путь."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_labels(rows, title), encoding="utf-8")
    return path


__all__ = ["label_url", "render_labels", "write_labels"]
