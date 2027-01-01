"""Модуль ITSM: тикеты, группы, SLA и портал заявителя.

Подключается к FastAPI-приложению только при включённом портале
(portal_enabled()). Ядро CMDB не импортирует этот модуль на верхнем уровне.
"""
from __future__ import annotations

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pathlib import Path
import tempfile
import os


def register(application, config) -> None:
    """Регистрирует маршруты ITSM и портала заявителя."""
    from services.itsm_service import (
        ACTIVITY_LABELS, ALLOWED_TRANSITIONS, PRIORITY_LABELS,
        STATUS_LABELS, TICKET_TYPES,
    )

    from web.main import (
        _page, _denied, _login_or_none, _login_redirect, _short_time,
        services_for, access, esc,
    )
    from web.ui import (card, Table, render_table, error_block)
    from utils.errors import AccessDeniedError, CmdbError, NotFoundError
    from utils.validators import EQUIPMENT_LABELS
    from services.attachment_service import MAX_FILE_BYTES
    from fastapi.responses import JSONResponse
    from urllib.parse import quote

    async def _payload(request: Request) -> dict:
        """Тело запроса: JSON или поля формы."""
        content_type = str(request.headers.get("content-type") or "").lower()
        if "application/json" in content_type:
            try:
                data = await request.json()
            except Exception:  # noqa: BLE001
                return {}
            return dict(data or {}) if isinstance(data, dict) else {}
        return dict(await request.form())

    def _api_error(exc: CmdbError) -> JSONResponse:
        status = 400
        if exc.__class__.__name__ == "NotFoundError":
            status = 404
        elif exc.__class__.__name__ == "ConflictError":
            status = 409
        elif exc.__class__.__name__ == "AccessDeniedError":
            status = 403
        return JSONResponse({"detail": str(exc)}, status_code=status)

    def _portal_ready(request: Request):
        account = _login_or_none(request)
        if account is None:
            return None, JSONResponse({"detail": "Вход не выполнен"},
                                      status_code=401)
        if access.role_of(account) not in ("requester", "admin", "editor"):
            return None, JSONResponse({"detail": "Нет прав"}, status_code=403)
        return account, None

    def _portal_html(request: Request):
        """Вход и роль для HTML-маршрутов портала: viewer — 403."""
        account = _login_or_none(request)
        if account is None:
            return None, _login_redirect()
        if not access.allowed(account, "portal"):
            return None, _denied(account)
        return account, None

    @application.get("/api/tickets")
    def api_tickets(request: Request, type: str = "", status: str = "",
                    mine: int = 0, mygroups: int = 0, overdue: int = 0,
                    device: str = "", group: int = 0, q: str = ""):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        login = str(account["login"])
        items = services_for(request, account).itsm.list_tickets(
            ticket_type=type, status=status,
            group_id=int(group) if group else None,
            mine_login=login if mine else "",
            my_groups_unassigned_login=login if mygroups else "",
            overdue=bool(overdue), device=device, search=q,
        )
        for item in items:
            item["overdue"] = services_for(request, account).itsm.is_overdue(item)
        return JSONResponse({"items": items, "count": len(items)})

    @application.post("/api/tickets")
    async def api_ticket_create(request: Request):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        if not access.can_write(account):
            return JSONResponse({"detail": "Нет прав"}, status_code=403)
        data = await _payload(request)
        devices = data.get("devices") or []
        if isinstance(devices, str):
            devices = [item.strip() for item in devices.split(",") if item.strip()]
        try:
            created = services_for(request, account).itsm.create_ticket(
                str(data.get("ticket_type") or "interaction"),
                str(data.get("title") or ""),
                str(data.get("description") or ""),
                requester=data.get("requester") or None,
                assignment_group_id=int(data["assignment_group_id"])
                if data.get("assignment_group_id") else None,
                priority=str(data.get("priority") or "medium"),
                assignee_login=str(data.get("assignee_login") or ""),
                parent_ticket_id=int(data["parent_ticket_id"])
                if str(data.get("parent_ticket_id") or "").isdigit() else None,
                change_risk=str(data.get("change_risk") or ""),
                rollback_plan=str(data.get("rollback_plan") or ""),
                devices=devices,
            )
        except CmdbError as exc:
            return _api_error(exc)
        return JSONResponse(created, status_code=201)

    @application.get("/api/tickets/{number}")
    def api_ticket_get(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        itsm = services_for(request, account).itsm
        ticket = itsm.get_ticket(number)
        if ticket is None:
            return JSONResponse({"detail": "Тикет не найден"}, status_code=404)
        ticket["overdue"] = itsm.is_overdue(ticket)
        ticket["devices"] = itsm.list_devices(number)
        ticket["activities"] = itsm.list_activities(
            number, public_only=not access.can_write(account)
        )
        ticket["chain"] = itsm.chain(number)
        return JSONResponse(ticket)

    @application.post("/api/tickets/{number}/status")
    async def api_ticket_status(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        if not access.can_write(account):
            return JSONResponse({"detail": "Нет прав"}, status_code=403)
        data = await _payload(request)
        try:
            ticket = services_for(request, account).itsm.change_status(
                number, str(data.get("status") or ""),
                message=str(data.get("message") or ""),
            )
        except CmdbError as exc:
            return _api_error(exc)
        return JSONResponse(ticket)

    @application.post("/api/tickets/{number}/return")
    async def api_ticket_return(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        data = await _payload(request)
        try:
            ticket = services_for(request, account).itsm.return_to_work(
                number, user=str(account["login"]),
                role=access.role_of(account),
                message=str(data.get("message") or ""),
            )
        except CmdbError as exc:
            return _api_error(exc)
        return JSONResponse(ticket)

    @application.post("/api/tickets/{number}/edit")
    async def api_ticket_edit(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        if not access.can_write(account):
            return JSONResponse({"detail": "Нет прав"}, status_code=403)
        data = await _payload(request)
        changes = {
            key: data[key]
            for key in ("title", "description", "priority")
            if key in data
        }
        try:
            ticket = services_for(request, account).itsm.update_ticket(
                number, changes, user=str(account["login"]),
                role=access.role_of(account),
            )
        except CmdbError as exc:
            return _api_error(exc)
        return JSONResponse(ticket)

    @application.post("/api/tickets/{number}/take")
    async def api_ticket_take(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        if not access.can_write(account):
            return JSONResponse({"detail": "Нет прав"}, status_code=403)
        try:
            ticket = services_for(request, account).itsm.take(
                number, str(account["login"])
            )
        except CmdbError as exc:
            return _api_error(exc)
        return JSONResponse(ticket)

    @application.post("/api/tickets/{number}/escalate")
    async def api_ticket_escalate(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        if not access.can_write(account):
            return JSONResponse({"detail": "Нет прав"}, status_code=403)
        data = await _payload(request)
        try:
            created = services_for(request, account).itsm.escalate_to_incident(
                number, title=str(data.get("title") or ""),
                description=str(data.get("description") or ""),
                priority=str(data.get("priority") or ""),
            )
        except CmdbError as exc:
            return _api_error(exc)
        return JSONResponse(created, status_code=201)

    @application.post("/api/tickets/{number}/change")
    async def api_ticket_change(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        if not access.can_write(account):
            return JSONResponse({"detail": "Нет прав"}, status_code=403)
        data = await _payload(request)
        try:
            created = services_for(request, account).itsm.create_change(
                number, title=str(data.get("title") or ""),
                description=str(data.get("description") or ""),
                rollback_plan=str(data.get("rollback_plan") or ""),
                change_risk=str(data.get("change_risk") or ""),
                priority=str(data.get("priority") or ""),
            )
        except CmdbError as exc:
            return _api_error(exc)
        return JSONResponse(created, status_code=201)

    @application.post("/api/tickets/{number}/comments")
    async def api_ticket_comment(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return JSONResponse({"detail": "Вход не выполнен"}, status_code=401)
        if not access.can_write(account):
            return JSONResponse({"detail": "Нет прав"}, status_code=403)
        data = await _payload(request)
        try:
            ident = services_for(request, account).itsm.add_activity(
                number, str(data.get("message") or ""),
                activity_type=str(data.get("activity_type") or "comment"),
                is_public=bool(data.get("is_public")),
            )
        except CmdbError as exc:
            return _api_error(exc)
        return JSONResponse({"activity_id": ident}, status_code=201)
    # --- Страницы ITSM --------------------------------------------------
    @application.get("/tickets", response_class=HTMLResponse)
    def tickets_page(request: Request, type: str = "", status: str = "",
                     mine: int = 0, mygroups: int = 0, overdue: int = 0,
                     device: str = "", group: int = 0, q: str = ""):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        login = str(account["login"])
        itsm = services_for(request, account).itsm
        items = itsm.list_tickets(
            ticket_type=type, status=status,
            group_id=int(group) if group else None,
            mine_login=login if mine else "",
            my_groups_unassigned_login=login if mygroups else "",
            overdue=bool(overdue), device=device, search=q,
        )
        rows = []
        for item in items:
            number = str(item["ticket_number"])
            overdue_mark = "просрочен" if itsm.is_overdue(item) else ""
            rows.append([
                f"<a href='/tickets/{esc(number)}'>{esc(number)}</a>",
                esc(TICKET_TYPES.get(str(item["ticket_type"]), ("", "", ""))[0]),
                f"<a href='/tickets/{esc(number)}'>{esc(item.get('title'))}</a>",
                esc(STATUS_LABELS.get(str(item.get("status")), item.get("status"))),
                esc(PRIORITY_LABELS.get(str(item.get("priority")), item.get("priority"))),
                esc(item.get("assignment_group_name") or ""),
                esc(item.get("assignee_login") or ""),
                esc(_short_time(item.get("sla_due_at"))),
                esc(overdue_mark),
            ])
        filters = (
            "<p class='actions'>"
            "<a class='btn btn-ghost' href='/tickets?mine=1'>Мои тикеты</a>"
            "<a class='btn btn-ghost' href='/tickets?mygroups=1'>"
            "Тикеты моих групп (неназначенные)</a>"
            "<a class='btn btn-ghost' href='/tickets?overdue=1'>Просроченные SLA</a>"
            "<a class='btn btn-ghost' href='/tickets?type=incident'>Инциденты</a>"
            "<a class='btn btn-ghost' href='/tickets?type=change'>Изменения</a>"
            "</p>"
            + "<form method='get' action='/tickets' class='actions'>"
            f"<input name='device' placeholder='КЕ: инв. номер' value='{esc(device)}'>"
            f"<input name='q' placeholder='Поиск' value='{esc(q)}'>"
            "<button class='btn btn-secondary'>Найти</button></form>"
        )
        groups = itsm.list_groups()
        options = "".join(
            f"<option value='{int(g['group_id'])}'>{esc(g['name'])}</option>"
            for g in groups
        )
        # Мультивыбор всей техники: связанная с создателем отмечена заранее.
        device_checks = "".join(
            f"<label class='checkbox'><input type='checkbox' name='devices' "
            f"value='{esc(dev.get('inventory_no') or '')}'"
            f"{' checked' if dev.get('linked') else ''}> "
            f"{esc(dev.get('inventory_no') or '')} {esc(dev.get('name') or '')}"
            "</label>"
            for dev in itsm.ticket_devices(login)
        ) or "<p class='muted checkbox-empty'>Техники в базе нет.</p>"
        create = card(
            "Новый тикет",
            "<form method='post' action='/tickets/create' class='grid'>"
            "<div><label>Тип</label><select name='ticket_type'>"
            + "".join(
                f"<option value='{code}'>{esc(info[0])}</option>"
                for code, info in TICKET_TYPES.items()
            )
            + "</select></div><div><label>Краткое описание</label>"
            "<input name='title' required></div>"
            "<div><label>Приоритет</label><select name='priority'>"
            + "".join(
                f"<option value='{code}'>{esc(label)}</option>"
                for code, label in PRIORITY_LABELS.items()
            )
            + "</select></div><div><label>Группа</label><select name='assignment_group_id'>"
            "<option value=''>—</option>" + options + "</select></div>"
            "<div class='span-all'><label>Описание</label>"
            "<textarea name='description' rows='3'></textarea></div>"
            "<div class='span-all'><label>"
            "КЕ (инвентарные номера, можно выбрать несколько)</label>"
            f"<div class='checkbox-list'>{device_checks}</div></div>"
            "<div><label>Риск изменения (CHG)</label>"
            "<input name='change_risk'></div>"
            "<div><label>План отката (CHG)</label>"
            "<input name='rollback_plan'></div>"
            "<div class='span-all'><button class='btn btn-primary'>"
            "Создать</button></div></form>",
        )
        body = (
            create + filters
            + render_table(Table(
                ["Номер", "Тип", "Название", "Статус", "Приоритет",
                 "Группа", "Исполнитель", "SLA до", ""],
                rows, empty="Тикетов пока нет.",
            ))
        )
        return _page(request, account, "Заявки и изменения", body, "/tickets")

    @application.post("/tickets/create")
    async def tickets_create(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        form = await request.form()
        raw_devices = form.getlist("devices")
        if len(raw_devices) == 1 and "," in str(raw_devices[0]):
            devices = [
                item.strip() for item in str(raw_devices[0]).split(",")
                if item.strip()
            ]
        else:
            devices = [
                str(item).strip() for item in raw_devices if str(item).strip()
            ]
        try:
            created = services_for(request, account).itsm.create_ticket(
                str(form.get("ticket_type") or "interaction"),
                str(form.get("title") or ""),
                str(form.get("description") or ""),
                assignment_group_id=int(form["assignment_group_id"])
                if str(form.get("assignment_group_id") or "").isdigit() else None,
                priority=str(form.get("priority") or "medium"),
                change_risk=str(form.get("change_risk") or ""),
                rollback_plan=str(form.get("rollback_plan") or ""),
                devices=devices,
            )
        except CmdbError as exc:
            return RedirectResponse("/tickets?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse(f"/tickets/{created['ticket_number']}", status_code=303)

    @application.get("/tickets/{number}", response_class=HTMLResponse)
    def ticket_page(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        itsm = services_for(request, account).itsm
        ticket = itsm.get_ticket(number)
        if ticket is None:
            return HTMLResponse("Тикет не найден", status_code=404)
        can_write = access.can_write(account)
        chain = itsm.chain(number)
        crumbs = " → ".join(
            f"<a href='/tickets/{esc(item['ticket_number'])}'>"
            f"{esc(item['ticket_number'])}</a> ({esc(STATUS_LABELS.get(str(item['status']), str(item['status']))) })"
            for item in chain["path"]
        )
        for child in chain["children"]:
            crumbs += ("<br>→ " + f"<a href='/tickets/{esc(child['ticket_number'])}'>"
                       f"{esc(child['ticket_number'])}</a> "
                       f"({esc(STATUS_LABELS.get(str(child['status']), str(child['status']))) })")
        devices = itsm.list_devices(number)
        dev_rows = [
            [esc(item.get("device_type") or ""), esc(item.get("inventory_no") or ""),
             esc(item.get("name") or ""),
             (f"<form method='post' action='/tickets/{esc(number)}/device-remove'>"
              f"<input type='hidden' name='device' value='{esc(item.get('inventory_no') or '')}'>"
              "<button class='btn btn-ghost'>Убрать</button></form>" if can_write else "")]
            for item in devices
        ]
        acts = itsm.list_activities(number, public_only=not can_write)
        act_html = "".join(
            f"<p><b>{esc(_short_time(item['created_at']))}</b> — {esc(item['author_login'])} "
            f"({esc(ACTIVITY_LABELS.get(str(item['activity_type']), str(item['activity_type']))) })"
            f"{'' if not int(item.get('is_public') or 0) else ' [публично]'}<br>"
            f"{esc(item.get('message') or '')}</p>"
            for item in acts
        ) or "<p class='muted'>Записей нет.</p>"
        attachments = services_for(request, account).attachments.list("tickets", number)
        att_html = "".join(
            f"<p><a href='/attachment/{int(item['attachment_id'])}'>{esc(item['file_name'])}</a> "
            f"{esc(item.get('caption') or '')}</p>"
            for item in attachments
        ) or "<p class='muted'>Вложений нет.</p>"
        actions = ""
        if can_write:
            actions += (
                f"<form method='post' action='/tickets/{esc(number)}/take' class='inline-form'>"
                "<button class='btn btn-primary'>Взять в работу</button></form> "
            )
            for target in ALLOWED_TRANSITIONS.get(str(ticket["status"]), ()):
                actions += (
                    f"<form method='post' action='/tickets/{esc(number)}/status' class='inline-form'>"
                    f"<input type='hidden' name='status' value='{esc(target)}'>"
                    f"<button class='btn btn-secondary'>→ {esc(STATUS_LABELS.get(target, target))}</button>"
                    "</form> "
                )
            if ticket["status"] == "resolved":
                actions += (
                    f"<form method='post' action='/tickets/{esc(number)}/return'"
                    " class='inline-actions'>"
                    "<input name='message' placeholder='Причина возврата'>"
                    "<button class='btn btn-danger'>Вернуть в работу</button></form> "
                )
            if ticket["ticket_type"] == "interaction" and ticket["status"] != "escalated":
                actions += (
                    f"<form method='post' action='/tickets/{esc(number)}/escalate' class='inline-form'>"
                    "<button class='btn btn-danger'>Эскалировать в инцидент</button></form> "
                )
            if ticket["ticket_type"] == "incident":
                actions += (
                    f"<form method='post' action='/tickets/{esc(number)}/change' class='inline-form'>"
                    "<button class='btn btn-secondary'>Создать изменение</button></form> "
                )
        groups = itsm.list_groups()
        group_options = "".join(
            f"<option value='{int(g['group_id'])}'"
            f"{' selected' if int(ticket.get('assignment_group_id') or 0) == int(g['group_id']) else ''}>"
            f"{esc(g['name'])}</option>"
            for g in groups
        )
        detail = card(
            f"{ticket['ticket_number']} — {ticket.get('title') or ''}",
            f"<p>Тип: <b>{esc(TICKET_TYPES.get(str(ticket['ticket_type']), ('', '', ''))[0])}</b> · "
            f"Статус: <b>{esc(STATUS_LABELS.get(str(ticket['status']), str(ticket['status'])))}</b> · "
            f"Приоритет: <b>{esc(PRIORITY_LABELS.get(str(ticket['priority']), str(ticket['priority'])))}</b></p>"
            f"<p>Группа: {esc(ticket.get('assignment_group_name') or '—')} · "
            f"Исполнитель: {esc(ticket.get('assignee_login') or '—')} · "
            f"Заявитель: {esc(ticket.get('requester_fio') or ticket.get('requester_login') or '—')}</p>"
            f"<p>SLA до: {esc(_short_time(ticket.get('sla_due_at')) or '—')}"
            + (" · <b>просрочен</b>" if itsm.is_overdue(ticket) else "")
            + ("<br><b>Заявка заморожена, SLA на паузе.</b>"
               if str(ticket["status"]) == "waiting" else "")
            + (f"<br>Риск: {esc(ticket.get('change_risk') or '—')} · "
               f"План отката: {esc(ticket.get('rollback_plan') or '—')}"
               if ticket["ticket_type"] == "change" else "")
            + f"<p>{esc(ticket.get('description') or '')}</p>"
            + (f"<p>Решение: {esc(ticket.get('resolution_summary') or '')}</p>"
               if ticket.get("resolution_summary") else "")
            + (f"<p class='actions'>{actions}</p>" if actions else "")
            + (f"<form method='post' action='/tickets/{esc(number)}/assign' class='actions'>"
               f"<select name='assignment_group_id'><option value=''>— группа —</option>"
               f"{group_options}</select>"
               f"<input name='assignee_login' placeholder='логин исполнителя' "
               f"value='{esc(ticket.get('assignee_login') or '')}'>"
               "<button class='btn btn-secondary'>Назначить</button></form>"
               if can_write else "")
            + f"<p>Цепочка: {crumbs}</p>",
        )
        edit_card = ""
        if can_write:
            prio_options = "".join(
                f"<option value='{esc(code)}'"
                f"{' selected' if code == ticket.get('priority') else ''}>"
                f"{esc(label)}</option>"
                for code, label in PRIORITY_LABELS.items()
            )
            edit_card = card(
                "Редактировать заявку",
                f"<form method='post' action='/tickets/{esc(number)}/edit'"
                " class='grid'>"
                "<div class='span-all'><label>Тема</label>"
                f"<input name='title' value='{esc(ticket.get('title') or '')}'"
                " required></div>"
                "<div class='span-all'><label>Описание</label>"
                f"<textarea name='description' rows='3'>"
                f"{esc(ticket.get('description') or '')}</textarea></div>"
                f"<div><label>Приоритет</label><select name='priority'>"
                f"{prio_options}</select></div>"
                "<div class='actions'><button class='btn btn-primary'>"
                "Сохранить</button></div></form>",
            )
        body = (
            detail
            + edit_card
            + card("Связанные КЕ", render_table(Table(
                ["Тип", "Инв. №", "Название", ""], dev_rows,
                empty="КЕ не связаны.",
            )) + (f"<form method='post' action='/tickets/{esc(number)}/device-add' class='actions'>"
                  "<input name='device' placeholder='инвентарный номер'>"
                  "<button class='btn btn-secondary'>Добавить КЕ</button></form>"
                  if can_write else ""),)
            + card("Ход работ", act_html
                   + (f"<form method='post' action='/tickets/{esc(number)}/comment'>"
                      "<textarea name='message' rows='2'></textarea>"
                      "<label><input type='checkbox' name='is_public' value='1'> Видно заявителю</label> "
                      "<button class='btn btn-primary'>Добавить запись</button></form>"
                      if can_write else ""))
            + card("Вложения", att_html
                   + "<form method='post' action='/tickets/" + esc(number)
                   + "/attach' enctype='multipart/form-data' class='actions'>"
                   "<input type='file' name='file'><input name='caption' placeholder='подпись'>"
                   "<button class='btn btn-secondary'>Приложить</button></form>")
        )
        return _page(request, account, f"Тикет {number}", body, "/tickets")

    @application.post("/tickets/{number}/edit")
    async def ticket_edit_save(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        form = await request.form()
        try:
            services_for(request, account).itsm.update_ticket(
                number,
                {
                    "title": str(form.get("title") or ""),
                    "description": str(form.get("description") or ""),
                    "priority": str(form.get("priority") or ""),
                },
                user=str(account["login"]),
                role=access.role_of(account),
            )
        except CmdbError as exc:
            return RedirectResponse(
                f"/tickets/{number}?error=" + quote(str(exc)), status_code=303
            )
        return RedirectResponse(f"/tickets/{number}", status_code=303)

    @application.post("/tickets/{number}/status")
    async def ticket_status_save(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        form = await request.form()
        try:
            services_for(request, account).itsm.change_status(
                number, str(form.get("status") or ""),
                message=str(form.get("message") or ""),
            )
        except CmdbError as exc:
            return RedirectResponse(f"/tickets/{number}?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse(f"/tickets/{number}", status_code=303)

    @application.post("/tickets/{number}/return")
    async def ticket_return_save(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        form = await request.form()
        try:
            services_for(request, account).itsm.return_to_work(
                number, user=str(account["login"]),
                role=access.role_of(account),
                message=str(form.get("message") or ""),
            )
        except CmdbError as exc:
            return RedirectResponse(
                f"/tickets/{number}?error=" + quote(str(exc)), status_code=303
            )
        return RedirectResponse(f"/tickets/{number}", status_code=303)

    @application.post("/tickets/{number}/take")
    async def ticket_take_save(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        try:
            services_for(request, account).itsm.take(number, str(account["login"]))
        except CmdbError as exc:
            return RedirectResponse(f"/tickets/{number}?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse(f"/tickets/{number}", status_code=303)

    @application.post("/tickets/{number}/assign")
    async def ticket_assign_save(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        form = await request.form()
        try:
            group_text = str(form.get("assignment_group_id") or "").strip()
            services_for(request, account).itsm.assign(
                number,
                group_id=int(group_text) if group_text.isdigit() else None,
                assignee_login=str(form.get("assignee_login") or "").strip(),
            )
        except CmdbError as exc:
            return RedirectResponse(f"/tickets/{number}?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse(f"/tickets/{number}", status_code=303)

    @application.post("/tickets/{number}/comment")
    async def ticket_comment_save(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        form = await request.form()
        try:
            services_for(request, account).itsm.add_activity(
                number, str(form.get("message") or ""),
                is_public=bool(form.get("is_public")),
            )
        except CmdbError as exc:
            return RedirectResponse(f"/tickets/{number}?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse(f"/tickets/{number}", status_code=303)

    @application.post("/tickets/{number}/escalate")
    async def ticket_escalate_save(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        try:
            created = services_for(request, account).itsm.escalate_to_incident(number)
        except CmdbError as exc:
            return RedirectResponse(f"/tickets/{number}?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse(f"/tickets/{created['ticket_number']}", status_code=303)

    @application.post("/tickets/{number}/change")
    async def ticket_change_save(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        form = await request.form()
        try:
            created = services_for(request, account).itsm.create_change(
                number,
                rollback_plan=str(form.get("rollback_plan") or ""),
                change_risk=str(form.get("change_risk") or ""),
            )
        except CmdbError as exc:
            return RedirectResponse(f"/tickets/{number}?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse(f"/tickets/{created['ticket_number']}", status_code=303)

    @application.post("/tickets/{number}/device-add")
    async def ticket_device_add(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        form = await request.form()
        try:
            services_for(request, account).itsm.add_device(
                number, str(form.get("device") or "")
            )
        except CmdbError as exc:
            return RedirectResponse(f"/tickets/{number}?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse(f"/tickets/{number}", status_code=303)

    @application.post("/tickets/{number}/device-remove")
    async def ticket_device_remove(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        form = await request.form()
        services_for(request, account).itsm.remove_device(
            number, str(form.get("device") or "")
        )
        return RedirectResponse(f"/tickets/{number}", status_code=303)

    async def _ticket_upload(request: Request, account: dict, number: str,
                             entity_key: str) -> None:
        form = await request.form()
        upload = form.get("file")
        caption = str(form.get("caption") or "")
        if upload is None or not getattr(upload, "filename", ""):
            return
        suffix = Path(str(upload.filename)).suffix
        handle, temp_name = tempfile.mkstemp(suffix=suffix)
        os.close(handle)
        try:
            written = 0
            with open(temp_name, "wb") as target:
                while True:
                    chunk = upload.file.read(64 * 1024)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > MAX_FILE_BYTES:
                        raise ValueError("Файл больше предела")
                    target.write(chunk)
            services_for(request, account).attachments.add(
                "tickets", entity_key, temp_name, caption,
                str(account["login"]), file_name=str(upload.filename),
            )
        except (CmdbError, ValueError, OSError):
            pass
        finally:
            try:
                os.unlink(temp_name)
            except OSError:
                pass

    @application.post("/tickets/{number}/attach")
    async def ticket_attach(request: Request, number: str):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.can_write(account):
            return _denied(account)
        await _ticket_upload(request, account, number, number)
        return RedirectResponse(f"/tickets/{number}", status_code=303)
    # --- Рабочие группы и SLA (страница) -------------------------------
    @application.get("/itsm/groups", response_class=HTMLResponse)
    def itsm_groups_page(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        itsm = services_for(request, account).itsm
        if not (access.is_admin(account) or any(
            int(item.get("is_lead") or 0)
            for item in itsm.groups_for_user(str(account.get("login") or ""))
        )):
            return _denied(account)
        users = itsm.available_users()
        groups = itsm.list_groups()
        if not access.is_admin(account):
            lead_ids = {int(item["group_id"]) for item in itsm.groups_for_user(
                str(account.get("login") or "")
            ) if int(item.get("is_lead") or 0)}
            groups = [g for g in groups if int(g["group_id"]) in lead_ids]
        blocks = []
        for group in groups:
            members = itsm.group_members(int(group["group_id"]))
            member_rows = [
                [esc(item.get("full_name") or ""), esc(item["login"]),
                 esc(item.get("department") or "—"),
                 "руководитель" if int(item.get("is_lead") or 0) else "",
                 f"<form method='post' action='/itsm/groups/{int(group['group_id'])}/members/{int(item['app_user_id'])}/remove'>"
                 "<button class='btn btn-ghost'>Убрать</button></form>"]
                for item in members
            ]
            options = "".join(
                f"<option value='{int(item['app_user_id'])}'>{esc(item['login'])}"
                f"{(' — ' + esc(item['full_name'])) if item.get('full_name') else ''}</option>"
                for item in users
            )
            blocks.append(card(
                f"{group['name']} ({group['code']})",
                render_table(Table(["ФИО", "Логин", "Подразделение", "Роль", ""], member_rows,
                                   empty="Участников нет (группа пустая)."))
                + f"<form method='post' action='/itsm/groups/{int(group['group_id'])}/members' class='actions'>"
                f"<select name='app_user_id'>{options}</select>"
                "<label><input type='checkbox' name='is_lead' value='1'> руководитель</label>"
                "<button class='btn btn-primary'>Добавить участника</button></form>"
                + f"<form method='post' action='/itsm/groups/{int(group['group_id'])}/delete'>"
                "<button class='btn btn-danger'>Удалить группу</button></form>",
            ))
        create_group = card(
            "Новая рабочая группа",
            "<form method='post' action='/itsm/groups' class='grid'>"
            "<div><label>Код</label><input name='code' required></div>"
            "<div><label>Название</label><input name='name' required></div>"
            "<div><label>Линия поддержки</label>"
            "<input name='support_line' placeholder='1, 2, ...'></div>"
            "<div><label>SLA по умолчанию</label><select name='default_sla_rule_id'>"
            "<option value=''>—</option>"
            + "".join(
                f"<option value='{int(item['rule_id'])}'>"
                f"{esc(item['ticket_type'])} / {esc(item['priority'])}</option>"
                for item in itsm.list_sla_rules()
            )
            + "</select></div>"
            "<div class='span-all'><label>Описание</label>"
            "<input name='description'></div>"
            "<div><button class='btn btn-primary'>Создать</button></div></form>",
        )
        rules = itsm.list_sla_rules()
        rule_rows = [
            [esc(item["ticket_type"]), esc(item["priority"]),
             esc(item["response_minutes"]), esc(item["resolution_minutes"]),
             "да" if int(item.get("active") or 0) else "нет",
             esc(item.get("description") or "")]
            for item in rules
        ]
        sla_card = card(
            "Правила SLA",
            render_table(Table(
                ["Тип", "Приоритет", "Реакция, мин", "Решение, мин",
                 "Действует", "Описание"],
                rule_rows,
            ))
            + "<form method='post' action='/itsm/sla' class='grid'>"
            "<div><label>Тип</label><select name='ticket_type'>"
            + "".join(f"<option value='{code}'>{code}</option>" for code in TICKET_TYPES)
            + "</select></div><div><label>Приоритет</label><select name='priority'>"
            + "".join(f"<option value='{code}'>{code}</option>"
                      for code in PRIORITY_LABELS)
            + "</select></div><div><label>Реакция, мин</label>"
            "<input name='response_minutes' type='number' value='240'></div>"
            "<div><label>Решение, мин</label>"
            "<input name='resolution_minutes' type='number' value='1440'></div>"
            "<div><label>Описание</label><input name='description'></div>"
            "<div><button class='btn btn-primary'>Сохранить правило</button></div></form>",
        )
        body = create_group + "".join(blocks) + sla_card
        return _page(request, account, "Группы и линии — рабочие группы и SLA",
                     body, "/itsm/groups")

    @application.get("/itsm/user-stats", response_class=HTMLResponse)
    def itsm_user_stats_page(request: Request, department: str = "", period: str = ""):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if access.role_of(account) not in ("admin", "editor"):
            return _denied(account)
        itsm = services_for(request, account).itsm
        departments = sorted({str(r.get("department") or "") for r in itsm.user_stats_list()
                             if r.get("department")})
        rows = itsm.user_stats_list(department=department)
        table_rows = [
            [esc(r.get("fio") or r.get("login") or ""),
             esc(r.get("department") or "—"),
             str(r.get("active_tickets") or 0),
             str(r.get("total_tickets") or 0),
             str(r.get("past_tickets") or 0),
             esc(r.get("last_ticket_number") or "—"),
             esc(r.get("last_ticket_at") or "—")]
            for r in rows
        ]
        dept_options = "<option value=''>Все</option>" + "".join(
            "<option value='" + esc(d) + "'" + (" selected" if d == department else "") + ">" + esc(d) + "</option>"
            for d in departments
        )
        period_rows = itsm.period_stats()
        period_html = render_table(
            Table(["Период", "Создано", "Закрыто", "Активно"],
                  [[esc(p.get("period")), str(p.get("created_count") or 0),
                    str(p.get("closed_count") or 0), str(p.get("active_count") or 0)]
                   for p in period_rows],
                  empty="Нет данных."),
        )
        body = (
            "<form method='get' action='/itsm/user-stats' class='actions'>"
            "<select name='department'>" + dept_options + "</select>"
            "<select name='period'>"
            "<option value=''>Все периоды</option>"
            "<option value='day'>День</option>"
            "<option value='week'>Неделя</option>"
            "<option value='month'>Месяц</option>"
            "</select>"
            "<button class='btn btn-primary'>Применить</button></form>"
            + card("Заявки по пользователям",
                   render_table(Table(["Человек", "Подразделение", "Активные", "Всего",
                                      "Прошлые", "Последняя", "Дата последней"],
                                     table_rows, empty="Нет данных.")))
            + card("Сводка по периодам", period_html)
        )
        return _page(request, account, "Заявки по пользователям", body, "/itsm/user-stats")

    @application.post("/itsm/groups")
    async def itsm_group_create(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.is_admin(account):
            return _denied(account)
        form = await request.form()
        try:
            services_for(request, account).itsm.create_group(
                str(form.get("code") or ""), str(form.get("name") or ""),
                str(form.get("description") or ""),
                support_line=str(form.get("support_line") or ""),
                default_sla_rule_id=str(form.get("default_sla_rule_id") or ""),
            )
        except CmdbError as exc:
            return RedirectResponse("/itsm/groups?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse("/itsm/groups", status_code=303)

    @application.post("/itsm/groups/{group_id}/delete")
    async def itsm_group_delete(request: Request, group_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        itsm = services_for(request, account).itsm
        leads = {int(x["group_id"]) for x in itsm.groups_for_user(str(account.get("login") or "")) if int(x.get("is_lead") or 0)}
        if not (access.is_admin(account) or int(group_id) in leads):
            return _denied(account)
        try:
            itsm.delete_group(group_id)
        except CmdbError as exc:
            return RedirectResponse("/itsm/groups?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse("/itsm/groups", status_code=303)

    @application.post("/itsm/groups/{group_id}/members")
    async def itsm_member_add(request: Request, group_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        itsm = services_for(request, account).itsm
        leads = {int(x["group_id"]) for x in itsm.groups_for_user(str(account.get("login") or "")) if int(x.get("is_lead") or 0)}
        if not (access.is_admin(account) or int(group_id) in leads):
            return _denied(account)
        form = await request.form()
        try:
            itsm.add_member(
                group_id, int(form.get("app_user_id") or 0),
                bool(form.get("is_lead")),
            )
        except (CmdbError, ValueError) as exc:
            return RedirectResponse("/itsm/groups?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse("/itsm/groups", status_code=303)

    @application.post("/itsm/groups/{group_id}/members/{account_id}/remove")
    async def itsm_member_remove(request: Request, group_id: int, account_id: int):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        itsm = services_for(request, account).itsm
        leads = {int(x["group_id"]) for x in itsm.groups_for_user(str(account.get("login") or "")) if int(x.get("is_lead") or 0)}
        if not (access.is_admin(account) or int(group_id) in leads):
            return _denied(account)
        itsm.remove_member(group_id, account_id)
        return RedirectResponse("/itsm/groups", status_code=303)

    @application.post("/itsm/sla")
    async def itsm_sla_save(request: Request):
        account = _login_or_none(request)
        if account is None:
            return _login_redirect()
        if not access.is_admin(account):
            return _denied(account)
        form = await request.form()
        try:
            services_for(request, account).itsm.save_sla_rule(
                str(form.get("ticket_type") or ""),
                str(form.get("priority") or ""),
                int(form.get("response_minutes") or 0),
                int(form.get("resolution_minutes") or 0),
                bool(form.get("active", "1")),
                description=str(form.get("description") or ""),
            )
        except (CmdbError, ValueError) as exc:
            return RedirectResponse("/itsm/groups?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse("/itsm/groups", status_code=303)
    # --- Портал заявителя ----------------------------------------------
    @application.get("/portal", response_class=HTMLResponse)
    def portal_home(request: Request):
        account, denied = _portal_html(request)
        if denied is not None:
            return denied
        itsm = services_for(request, account).itsm
        items = itsm.catalog_items()
        wanted = {"password-reset", "hardware-failure", "cartridge-replacement"}
        cards_items = [item for item in items if str(item.get("code")) in wanted]
        if not cards_items:
            cards_items = items
        tiles = (
            "<div class='tile-grid'>"
            + "".join(
                f"<a class='tile' href='/portal/new?item={int(item['item_id'])}'>"
                f"<b>{esc(item['name'])}</b><span>"
                f"{esc(item.get('category') or '')} — "
                f"{esc(item.get('description') or '')}</span></a>"
                for item in cards_items
            )
            + "</div>"
        ) if cards_items else "<p class='muted'>Активных шаблонов нет.</p>"
        body = (
            card("Подать заявку", tiles)
            + card("Мои заявки",
                   "<p><a class='btn btn-primary' href='/portal/tickets'>"
                   "Открыть мои заявки</a></p>")
        )
        return _page(request, account, "Портал заявителя", body, "/portal")

    @application.get("/portal/new", response_class=HTMLResponse)
    def portal_new(request: Request, item: int = 0, error: str = ""):
        account, denied = _portal_html(request)
        if denied is not None:
            return denied
        services = services_for(request, account)
        itsm = services.itsm
        templates = itsm.catalog_items()
        if not templates:
            return _page(request, account, "Подать заявку",
                         card("Подать заявку", "<p class='muted'>Шаблонов нет.</p>"),
                         "/portal/new")
        wanted = {"password-reset", "hardware-failure", "cartridge-replacement"}
        preferred = [t for t in templates if str(t.get("code")) in wanted]
        if preferred:
            templates = preferred
        if not item:
            item = int(templates[0]["item_id"])
        current = next((t for t in templates if int(t["item_id"]) == int(item or 0)),
                       templates[0])
        login = str(account["login"])
        devices = itsm.requester_devices(login)
        all_devices = itsm.ticket_devices(login)
        is_cartridge = (
            str(current.get("code")) == "cartridge-replacement"
            or "картридж" in str(current.get("name") or "").lower()
        )

        def device_label(dev: dict) -> str:
            """Подпись строки справочника техники."""
            kind = EQUIPMENT_LABELS.get(
                str(dev.get("device_type") or ""),
                str(dev.get("device_type") or ""),
            )
            parts = [str(dev.get("inventory_no") or ""),
                     str(dev.get("name") or ""), kind]
            return " ".join(part for part in parts if part).strip()

        linked_checks = "".join(
            f"<label class='checkbox'><input type='checkbox' name='devices' "
            f"value='{esc(dev.get('inventory_no') or '')}' checked> "
            f"{esc(dev.get('inventory_no') or '')} {esc(dev.get('name') or '')} "
            f"({esc(dev.get('source') or '')})</label>"
            for dev in devices
        ) or "<p class='muted checkbox-empty'>Закреплённой техники нет.</p>"
        other_devices = [dev for dev in all_devices if not dev.get("linked")]
        all_checks = "".join(
            f"<label class='checkbox'><input type='checkbox' name='devices' "
            f"value='{esc(dev.get('inventory_no') or '')}'> "
            f"{esc(device_label(dev))}</label>"
            for dev in other_devices
        ) or "<p class='muted checkbox-empty'>Техники в базе нет.</p>"
        template_options = "".join(
            f"<option value='{int(t['item_id'])}'"
            f"{' selected' if int(t['item_id']) == int(current['item_id']) else ''}>"
            f"{esc(t['name'])}</option>"
            for t in templates
        )
        # Принтеры для замены картриджа: любой принтер из справочника.
        printer_options = "<option value=''>— выберите принтер —</option>" + "".join(
            f"<option value='{int(dev['device_id'])}'>"
            f"{esc(device_label(dev))}</option>"
            for dev in all_devices
            if str(dev.get("device_type") or "") == "printer"
        )
        cartridge_options = "<option value=''>— автоподстановка —</option>"
        for cartridge in services.maintenance.cartridges():
            cartridge_options += (
                f"<option value='{int(cartridge['cartridge_id'])}'>"
                f"{esc(cartridge['model'])}</option>"
            )
        extra = ""
        if is_cartridge:
            extra = (
                "<div><label>Принтер</label>"
                f"<select name='printer_device'>{printer_options}</select></div>"
                "<div><label>Картридж</label>"
                f"<select name='cartridge_id'>{cartridge_options}</select></div>"
                "<p class='hint-line muted span-all'>"
                "Если для принтера подходит один картридж, "
                "он подставится автоматически.</p>"
            )
        body = card(
            "Подать заявку",
            "<form method='get' action='/portal/new' class='actions'>"
            "<label class='inline-field'>"
            "Шаблон "
            f"<select name='item' data-submit class='w-340'>"
            f"{template_options}</select></label>"
            "<noscript><button class='btn btn-secondary'>Показать</button>"
            "</noscript></form>"
            + error_block(error)
            + "<form method='post' action='/portal/tickets' "
            "enctype='multipart/form-data' class='grid'>"
            f"<input type='hidden' name='item_id' value='{int(current['item_id'])}'>"
            "<div class='span-all'><label>Тема</label>"
            f"<input name='title' value='{esc(current.get('name') or '')}' "
            "required></div>"
            "<div class='span-all'>"
            "<label>Техника (закреплённая за вами)</label>"
            f"<div class='checkbox-list'>{linked_checks}</div>"
            "<details class='other-ke'>"
            "<summary class='btn btn-secondary'>Другие КЕ</summary>"
            f"<div class='checkbox-list'>{all_checks}</div></details></div>"
            + extra +
            "<div class='span-all'><label>Что случилось</label>"
            f"<textarea name='description' rows='4' required>"
            f"{esc(current.get('description') or '')}</textarea></div>"
            "<div><label>Вложение</label><input type='file' name='file'></div>"
            "<div class='actions span-all'>"
            "<button class='btn btn-primary'>Отправить</button>"
            "<a class='btn btn-ghost' href='/portal'>Отмена</a></div>"
            "</form>",
        )
        return _page(request, account, "Подать заявку", body, "/portal/new")

    @application.post("/portal/tickets")
    async def portal_create(request: Request):
        account, denied = _portal_html(request)
        if denied is not None:
            return denied
        form = await request.form()
        login = str(account["login"])
        item_text = str(form.get("item_id") or "").strip()
        devices = [str(x).strip() for x in form.getlist("devices") if str(x).strip()]
        device_text = str(form.get("device") or "").strip()
        if device_text and device_text not in devices:
            devices.append(device_text)
        printer_text = str(form.get("printer_device") or "").strip()
        if printer_text and printer_text not in devices:
            devices.append(printer_text)
        cartridge_text = str(form.get("cartridge_id") or "").strip()
        cartridge_id = int(cartridge_text) if cartridge_text.isdigit() else None
        # Автоподстановка картриджа для принтера.
        if cartridge_id is None and printer_text:
            maintenance = services_for(request, account).maintenance
            devices_map = {
                str(d["device_id"]): d
                for d in services_for(request, account).itsm.ticket_devices(login)
            }
            printer_no = str(devices_map.get(printer_text, {}).get("inventory_no") or "").strip()
            if printer_no:
                models = maintenance.cartridge_models("printer", printer_no)
                if len(models) == 1:
                    for cartridge in maintenance.cartridges():
                        if str(cartridge.get("model")) == str(models[0]):
                            cartridge_id = int(cartridge["cartridge_id"])
                            break
        upload = form.get("file")
        try:
            created = services_for(request, account).itsm.create_from_catalog(
                int(item_text) if item_text.isdigit() else item_text,
                login,
                description=str(form.get("description") or ""),
                title=str(form.get("title") or ""),
                devices=devices,
                cartridge_id=cartridge_id,
            )
        except CmdbError as exc:
            back = f"/portal/new?error={quote(str(exc))}"
            if item_text.isdigit():
                back = f"/portal/new?item={item_text}&error={quote(str(exc))}"
            return RedirectResponse(back, status_code=303)
        number = str(created["interaction"]["ticket_number"])
        if upload is not None and getattr(upload, "filename", ""):
            # Повторно создаём форму с файлом для общего загрузчика.
            suffix = Path(str(upload.filename)).suffix
            handle, temp_name = tempfile.mkstemp(suffix=suffix)
            os.close(handle)
            try:
                written = 0
                with open(temp_name, "wb") as target:
                    while True:
                        chunk = upload.file.read(64 * 1024)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > MAX_FILE_BYTES:
                            raise ValueError("Файл больше предела")
                        target.write(chunk)
                services_for(request, account).attachments.add(
                    "tickets", number, temp_name, "", login,
                    file_name=str(upload.filename),
                )
            except (CmdbError, ValueError, OSError):
                pass
            finally:
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass
        return RedirectResponse(f"/portal/tickets/{number}", status_code=303)

    @application.get("/portal/tickets", response_class=HTMLResponse)
    def portal_tickets(request: Request):
        account, denied = _portal_html(request)
        if denied is not None:
            return denied
        itsm = services_for(request, account).itsm
        tickets = itsm.portal_my_tickets(str(account["login"]))
        rows = [
            [f"<a href='/portal/tickets/{esc(t['ticket_number'])}'>"
             f"{esc(t['ticket_number'])}</a>",
             f"<a href='/portal/tickets/{esc(t['ticket_number'])}'>"
             f"{esc(t.get('title'))}</a>",
             esc(STATUS_LABELS.get(str(t.get("status")), t.get("status"))),
             esc(_short_time(t.get("sla_due_at")))]
            for t in tickets
        ]
        body = (
            "<p class='actions'><a class='btn btn-primary' href='/portal/new'>"
            "Подать заявку</a></p>"
            + render_table(Table(
                ["Номер", "Тема", "Статус", "SLA до"], rows,
                empty="Заявок пока нет.",
            ))
        )
        return _page(request, account, "Мои заявки", body, "/portal/tickets")

    @application.get("/portal/tickets/{number}", response_class=HTMLResponse)
    def portal_ticket_page(request: Request, number: str, error: str = ""):
        account, denied = _portal_html(request)
        if denied is not None:
            return denied
        ticket = services_for(request, account).itsm.portal_ticket(
            number, str(account["login"])
        )
        if ticket is None:
            return HTMLResponse("Заявка не найдена", status_code=404)
        acts = "".join(
            f"<p><b>{esc(_short_time(item['created_at']))}</b> — "
            f"{'Вы' if item['author_login'] == account['login'] else esc(item['author_login'])}"
            f"<br>{esc(item.get('message') or '')}</p>"
            for item in ticket.get("activities") or []
        ) or "<p class='muted'>Сообщений нет.</p>"
        attachments = services_for(request, account).attachments.list("tickets", number)
        att_html = "".join(
            f"<p><a href='/attachment/{int(item['attachment_id'])}'>"
            f"{esc(item['file_name'])}</a></p>"
            for item in attachments
        ) or "<p class='muted'>Вложений нет.</p>"
        status = str(ticket.get("status"))
        decision = ""
        if status == "resolved":
            decision = (
                f"<form method='post' action='/portal/tickets/{esc(number)}/confirm' class='inline-form'>"
                "<button class='btn btn-primary'>Подтвердить решение</button></form> "
                f"<form method='post' action='/portal/tickets/{esc(number)}/return' class='inline-actions'>"
                "<input name='message' placeholder='Что не так'>"
                "<button class='btn btn-danger'>Вернуть в работу</button></form>"
            )
        edit_form = ""
        if status == "new":
            prio_options = "".join(
                f"<option value='{esc(code)}'"
                f"{' selected' if code == ticket.get('priority') else ''}>"
                f"{esc(label)}</option>"
                for code, label in PRIORITY_LABELS.items()
            )
            edit_form = card(
                "Изменить заявку",
                f"<form method='post' action='/portal/tickets/{esc(number)}/edit'"
                " class='grid'>"
                "<div class='span-all'><label>Тема</label>"
                f"<input name='title' value='{esc(ticket.get('title') or '')}'"
                " required></div>"
                "<div class='span-all'><label>Описание</label>"
                f"<textarea name='description' rows='3' required>"
                f"{esc(ticket.get('description') or '')}</textarea></div>"
                f"<div><label>Приоритет</label><select name='priority'>"
                f"{prio_options}</select></div>"
                "<div class='actions'><button class='btn btn-primary'>"
                "Сохранить</button></div></form>",
            )
        body = (
            error_block(error)
            + card(
                f"{ticket['ticket_number']} — {ticket.get('title') or ''}",
                f"<p>Статус: <b>{esc(STATUS_LABELS.get(status, status))}</b></p>"
                + ("<p class='muted'>Заявка заморожена: срок SLA на паузе.</p>"
                   if status == "waiting" else "")
                + f"<p>{esc(ticket.get('description') or '')}</p>"
                + (f"<p>Решение: {esc(ticket.get('resolution_summary') or '')}</p>"
                   if ticket.get("resolution_summary") else "")
                + (f"<div class='actions'>{decision}</div>" if decision else ""),
            )
            + edit_form
            + card("Переписка", acts
                   + f"<form method='post' action='/portal/tickets/{esc(number)}/comment'>"
                   "<textarea name='message' rows='2'></textarea>"
                   "<button class='btn btn-primary'>Отправить</button></form>")
            + card("Вложения", att_html
                   + f"<form method='post' action='/portal/tickets/{esc(number)}/attach' "
                   "enctype='multipart/form-data' class='actions'>"
                   "<input type='file' name='file'>"
                   "<button class='btn btn-secondary'>Приложить</button></form>")
        )
        return _page(request, account, f"Заявка {number}", body, "/portal/tickets")

    @application.post("/portal/tickets/{number}/edit")
    async def portal_edit(request: Request, number: str):
        account, denied = _portal_html(request)
        if denied is not None:
            return denied
        form = await request.form()
        try:
            services_for(request, account).itsm.portal_update_ticket(
                number, str(account["login"]),
                {
                    "title": str(form.get("title") or ""),
                    "description": str(form.get("description") or ""),
                    "priority": str(form.get("priority") or ""),
                },
            )
        except NotFoundError:
            return HTMLResponse("Заявка не найдена", status_code=404)
        except AccessDeniedError as exc:
            return HTMLResponse(esc(str(exc)), status_code=403)
        except CmdbError as exc:
            return RedirectResponse(
                f"/portal/tickets/{number}?error=" + quote(str(exc)),
                status_code=303,
            )
        return RedirectResponse(f"/portal/tickets/{number}", status_code=303)

    @application.post("/portal/tickets/{number}/comment")
    async def portal_comment(request: Request, number: str):
        account, denied = _portal_html(request)
        if denied is not None:
            return denied
        form = await request.form()
        try:
            services_for(request, account).itsm.portal_add_comment(
                number, str(account["login"]), str(form.get("message") or "")
            )
        except NotFoundError:
            return HTMLResponse("Заявка не найдена", status_code=404)
        except CmdbError as exc:
            return RedirectResponse(f"/portal/tickets/{number}?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse(f"/portal/tickets/{number}", status_code=303)

    @application.post("/portal/tickets/{number}/attach")
    async def portal_attach(request: Request, number: str):
        account, denied = _portal_html(request)
        if denied is not None:
            return denied
        if services_for(request, account).itsm.portal_ticket(
            number, str(account["login"])
        ) is None:
            return HTMLResponse("Заявка не найдена", status_code=404)
        await _ticket_upload(request, account, number, number)
        return RedirectResponse(f"/portal/tickets/{number}", status_code=303)

    @application.post("/portal/tickets/{number}/confirm")
    async def portal_confirm(request: Request, number: str):
        account, denied = _portal_html(request)
        if denied is not None:
            return denied
        try:
            services_for(request, account).itsm.portal_confirm(
                number, str(account["login"])
            )
        except NotFoundError:
            return HTMLResponse("Заявка не найдена", status_code=404)
        except CmdbError as exc:
            return RedirectResponse(f"/portal/tickets/{number}?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse(f"/portal/tickets/{number}", status_code=303)

    @application.post("/portal/tickets/{number}/return")
    async def portal_return(request: Request, number: str):
        account, denied = _portal_html(request)
        if denied is not None:
            return denied
        form = await request.form()
        try:
            services_for(request, account).itsm.portal_return_to_work(
                number, str(account["login"]), str(form.get("message") or "")
            )
        except NotFoundError:
            return HTMLResponse("Заявка не найдена", status_code=404)
        except CmdbError as exc:
            return RedirectResponse(f"/portal/tickets/{number}?error=" + quote(str(exc)), status_code=303)
        return RedirectResponse(f"/portal/tickets/{number}", status_code=303)

    # --- REST API портала ----------------------------------------------
    @application.get("/api/portal/catalog")
    def api_portal_catalog(request: Request):
        account, error = _portal_ready(request)
        if error is not None:
            return error
        items = services_for(request, account).itsm.catalog_items()
        return JSONResponse({"items": items})

    @application.post("/api/portal/requests")
    async def api_portal_create(request: Request):
        account, error = _portal_ready(request)
        if error is not None:
            return error
        data = await _payload(request)
        devices = data.get("devices") or []
        if isinstance(devices, str):
            devices = [item.strip() for item in devices.split(",") if item.strip()]
        if not devices and data.get("device"):
            devices = [str(data["device"])]
        printer_text = str(data.get("printer_device") or data.get("printer") or "").strip()
        if printer_text and printer_text not in devices:
            devices.append(printer_text)
        cartridge_text = str(data.get("cartridge_id") or data.get("cartridge") or "").strip()
        cartridge_id = int(cartridge_text) if cartridge_text.isdigit() else None
        if cartridge_id is None and printer_text:
            maintenance = services_for(request, account).maintenance
            dev_map = {
                str(d["device_id"]): d
                for d in services_for(request, account).itsm.ticket_devices(
                    str(account["login"])
                )
            }
            printer_no = str(dev_map.get(printer_text, {}).get("inventory_no") or "").strip()
            if printer_no:
                models = maintenance.cartridge_models("printer", printer_no)
                if len(models) == 1:
                    for cartridge in maintenance.cartridges():
                        if str(cartridge.get("model")) == str(models[0]):
                            cartridge_id = int(cartridge["cartridge_id"])
                            break
        try:
            created = services_for(request, account).itsm.create_from_catalog(
                data.get("item_id") or data.get("item") or data.get("template") or "request",
                str(account["login"]),
                description=str(data.get("description") or ""),
                title=str(data.get("title") or ""),
                devices=devices,
                cartridge_id=cartridge_id,
            )
        except CmdbError as exc:
            return _api_error(exc)
        return JSONResponse(created, status_code=201)

    @application.get("/api/portal/tickets")
    def api_portal_tickets(request: Request):
        account, error = _portal_ready(request)
        if error is not None:
            return error
        items = services_for(request, account).itsm.portal_my_tickets(
            str(account["login"])
        )
        return JSONResponse({"items": items, "count": len(items)})

    @application.get("/api/portal/tickets/{number}")
    def api_portal_ticket(request: Request, number: str):
        account, error = _portal_ready(request)
        if error is not None:
            return error
        ticket = services_for(request, account).itsm.portal_ticket(
            number, str(account["login"])
        )
        if ticket is None:
            return JSONResponse({"detail": "Заявка не найдена"}, status_code=404)
        return JSONResponse(ticket)

    @application.post("/api/portal/tickets/{number}/comments")
    async def api_portal_comment(request: Request, number: str):
        account, error = _portal_ready(request)
        if error is not None:
            return error
        data = await _payload(request)
        try:
            ident = services_for(request, account).itsm.portal_add_comment(
                number, str(account["login"]), str(data.get("message") or "")
            )
        except CmdbError as exc:
            return _api_error(exc)
        return JSONResponse({"activity_id": ident}, status_code=201)

    @application.post("/api/portal/tickets/{number}/edit")
    async def api_portal_edit(request: Request, number: str):
        account, error = _portal_ready(request)
        if error is not None:
            return error
        data = await _payload(request)
        changes = {
            key: data[key]
            for key in ("title", "description", "priority")
            if key in data
        }
        try:
            ticket = services_for(request, account).itsm.portal_update_ticket(
                number, str(account["login"]), changes
            )
        except CmdbError as exc:
            return _api_error(exc)
        return JSONResponse(ticket)

    @application.post("/api/portal/tickets/{number}/confirm")
    async def api_portal_confirm(request: Request, number: str):
        account, error = _portal_ready(request)
        if error is not None:
            return error
        try:
            ticket = services_for(request, account).itsm.portal_confirm(
                number, str(account["login"])
            )
        except CmdbError as exc:
            return _api_error(exc)
        return JSONResponse(ticket)

    @application.post("/api/portal/tickets/{number}/return")
    async def api_portal_return(request: Request, number: str):
        account, error = _portal_ready(request)
        if error is not None:
            return error
        data = await _payload(request)
        try:
            ticket = services_for(request, account).itsm.portal_return_to_work(
                number, str(account["login"]),
                str(data.get("message") or ""),
            )
        except CmdbError as exc:
            return _api_error(exc)
        return JSONResponse(ticket)
