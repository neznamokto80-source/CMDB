"""Тесты Этапа 2: рендер актов приёма-передачи."""
from __future__ import annotations

import re
from pathlib import Path

from utils.documents import (
    build_act_document,
    create_act_document,
    issue_act,
    return_act,
    transfer_act,
    write_document,
)


def _device(services):
    services.computers.create(
        {"inventory_no": "INV-DOC-001", "name": "ПК <тест>", "model": "Dell",
         "serial_no": "SN/1", "cabinet": "101", "status": "active"},
        services.user,
    )
    current = services.computers.get_current("INV-DOC-001")
    return current


def test_issue_and_return_render(services):
    device = _device(services)
    no = services.acts.next_act_no()
    html_issue = issue_act(device, no, "01.01.2026", "Компьютер",
                          responsible="Иванов И.И.", status="Активен",
                          location="101")
    html_return = return_act(device, no, "01.01.2026", "Компьютер",
                            responsible="", status="Активен", location="101")
    assert "АКТ приёма-передачи оборудования" in html_issue
    assert "на выдачу" in html_issue
    assert "на возврат" in html_return
    assert no in html_issue and no in html_return
    assert "01.01.2026" in html_issue
    assert "г. ________" in html_issue
    assert html_issue.count("г. ________") == 1
    assert "«1» января 2026 г." in html_issue
    assert "Сдал" in html_issue and "Принял" in html_issue
    assert "«__»" in html_issue and "20__ г." in html_issue
    assert "Статус" not in html_issue
    assert "Оборудование передано в исправном состоянии" in html_issue
    assert "Стороны претензий" in html_issue


def test_html_escapes_special_chars(services):
    device = _device(services)
    no = services.acts.next_act_no()
    html_text = issue_act(device, no, "01.01.2026", "Компьютер",
                         responsible="<script>x</script>", location="101")
    assert "<script>" not in html_text
    assert "&lt;script&gt;" in html_text


def test_empty_responsible_renders_empty(services):
    device = _device(services)
    no = services.acts.next_act_no()
    html_text = issue_act(device, no, "01.01.2026", "Компьютер",
                         responsible="", location="101")
    # Пустая строка ответственного присутствует как пустой абзац.
    assert "<p></p>" in html_text


def test_build_act_document(services):
    _device(services)
    no = services.acts.next_act_no()
    name, page = build_act_document(services, "computers", "INV-DOC-001",
                                    "issue", no)
    assert name == "act_issue_INV-DOC-001.html"
    assert no in page
    assert "ПК" in page or "ПК &lt;тест&gt;" in page


def test_no_record_on_file_error(services, tmp_path):
    _device(services)
    # Папка-файл: запись файла должна упасть.
    bad_folder = tmp_path / "not_a_dir"
    bad_folder.write_text("x", encoding="utf-8")
    device_id = services.computers.get_current("INV-DOC-001")["device_id"]
    before = services.acts.last_act(device_id, "issue")
    try:
        create_act_document(services, "computers", "INV-DOC-001", "issue",
                            bad_folder)
    except (OSError, ValueError, RuntimeError):
        pass
    after = services.acts.last_act(device_id, "issue")
    assert before == after is None or before == after


def test_two_acts_different_numbers(services, tmp_path):
    _device(services)
    folder = tmp_path / "docs"
    folder.mkdir()
    p1 = create_act_document(services, "computers", "INV-DOC-001", "issue",
                             folder)
    p2 = create_act_document(services, "computers", "INV-DOC-001", "return",
                             folder)
    assert p1.exists() and p2.exists()
    # Номера в файлах различаются.
    t1 = p1.read_text(encoding="utf-8")
    t2 = p2.read_text(encoding="utf-8")
    m1 = re.search(r"АКТ-\d{4}-\d{2,}", t1)
    m2 = re.search(r"АКТ-\d{4}-\d{2,}", t2)
    assert m1 and m2 and m1.group(0) != m2.group(0)
    # Записи созданы.
    device_id = services.computers.get_current("INV-DOC-001")["device_id"]
    assert services.acts.last_act(device_id, "issue") is not None
    assert services.acts.last_act(device_id, "return") is not None


def test_transfer_act_render(services):
    person = {"fio": "Иванов И.И.", "login": "ivanov", "department": "ИТ",
              "position": "инженер", "cabinet": "101"}
    devices = [{"type_label": "Компьютер", "equipment_no": "INV-1",
                "model": "Dell", "serial_no": "SN/1",
                "workplace_code": "РМ-1"}]
    html_text = transfer_act(person, devices, issuer="Петров П.П.",
                             date_text="01.01.2026")
    assert "Акт приёма-передачи техники" in html_text
    assert "г. ________" in html_text
    assert "«1» января 2026 г." in html_text
    assert "Сдал (ИТ-отдел)" in html_text and "Принял" in html_text
    assert "«__»" in html_text and "20__ г." in html_text
    assert "Оборудование передано в исправном состоянии" in html_text
    assert "Стороны претензий" in html_text