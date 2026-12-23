"""Репозиторий рабочих мест."""
from __future__ import annotations

from repositories.base import VersionedRepository
from utils import validators


class WorkplaceRepository(VersionedRepository):
    """Версионная таблица workplaces с бизнес-ключом code."""

    entity = "workplaces"
    table = "workplaces"
    write_table = "workplaces_data"
    entity_id_column = "workplace_id"
    key_field = "code"
    label = "Рабочее место"
    key_prefix = "РМ"

    # --- чтение -------------------------------------------------------
    def list_current(self, search: str = "", status: str = "",
                     limit: int | None = None,
                     filters: dict | None = None) -> list[dict]:
        """Актуальные РМ с ФИО ответственного и перечнем техники."""
        rows = super().list_current(search, status, limit, filters)
        if not rows:
            return rows

        codes = [str(row["code"]) for row in rows]
        devices = self._labeled_devices(codes)

        logins = sorted({str(row["user_login"]) for row in rows if row.get("user_login")})
        fio_by_login: dict[str, str] = {}
        if logins:
            marks = ", ".join("?" for _ in logins)
            for user_row in self.db.query(
                f"SELECT login, fio FROM users WHERE valid_to IS NULL AND login IN ({marks})",
                logins,
            ):
                fio_by_login[str(user_row["login"])] = str(user_row["fio"] or "")

        users_by_code: dict[str, list[dict]] = {}
        if codes:
            for row in self.db.query(
                "SELECT wu.workplace_code, u.user_id, u.login, u.fio,"
                " u.department, u.position"
                " FROM workplace_users wu"
                " JOIN users u ON u.user_id = wu.user_id AND u.valid_to IS NULL"
                " WHERE wu.workplace_code IN ("
                + ", ".join("?" for _ in codes) + ")",
                codes,
            ):
                users_by_code.setdefault(str(row["workplace_code"]), []).append(
                    dict(row)
                )
        for row in rows:
            login = str(row.get("user_login") or "")
            row["user_fio"] = fio_by_login.get(login, login)
            row["devices"] = devices.get(str(row["code"]), "")
            row["users"] = users_by_code.get(str(row["code"]), [])
        return rows

    def _labeled_devices(self, codes: list[str]) -> dict[str, str]:
        """Техника на РМ одной строкой: вид и номер для всех типов.

        Показываются ПК, ноутбуки, мониторы, телефоны и принтеры — вид
        подписан, чтобы в колонке «Техника» было видно, что это за устройство.
        """
        if not codes:
            return {}
        placeholders = ", ".join("?" for _ in codes)
        links = self.db.query(
            "SELECT workplace_code, equipment_type, equipment_no"
            " FROM workplace_equipment"
            f" WHERE valid_to IS NULL AND workplace_code IN ({placeholders})"
            " ORDER BY equipment_type, equipment_no",
            codes,
        )
        grouped: dict[str, list[str]] = {}
        for link in links:
            kind = str(link["equipment_type"] or "")
            label = validators.EQUIPMENT_LABELS.get(kind, kind)
            number = str(link["equipment_no"] or "")
            text = f"{label} {number}".strip()
            grouped.setdefault(str(link["workplace_code"]), []).append(text)
        return {
            code: ", ".join(items) for code, items in grouped.items()
        }

    # --- карточка -----------------------------------------------------
    def _workplace_users(self, code: str) -> list[dict]:
        code = self.normalize_key(code)
        rows = self.db.query(
            "SELECT u.user_id, u.login, u.fio, u.department, u.position"
            " FROM workplace_users wu"
            " JOIN users u ON u.user_id = wu.user_id AND u.valid_to IS NULL"
            " WHERE wu.workplace_code = ?"
            " ORDER BY u.fio, u.login",
            (code,),
        )
        return [dict(row) for row in rows]

    def devices(self, code: str) -> list[dict]:
        """Вся техника, размещённая на РМ (активные связи), с моделью.

        Модель нужна, чтобы в списке было видно, что именно за устройство:
        одного инвентарного номера недостаточно.
        """
        rows = [
            dict(row)
            for row in self.db.query(
                "SELECT row_id, equipment_type, equipment_no, comment, valid_from"
                " FROM workplace_equipment"
                " WHERE workplace_code = ? AND valid_to IS NULL"
                " ORDER BY equipment_type, equipment_no",
                (self.normalize_key(code),),
            )
        ]
        if not rows:
            return rows

        numbers: dict[str, list[str]] = {}
        for row in rows:
            numbers.setdefault(str(row["equipment_type"]), []).append(
                str(row["equipment_no"])
            )
        models: dict[tuple[str, str], str] = {}
        for equipment_type, codes in numbers.items():
            table = validators.EQUIPMENT_TABLES.get(equipment_type)
            if not table:
                continue
            marks = ", ".join("?" for _ in codes)
            for item in self.db.query(
                f"SELECT inventory_no, model FROM {table}"
                f" WHERE valid_to IS NULL AND inventory_no IN ({marks})",
                codes,
            ):
                models[(equipment_type, str(item["inventory_no"]))] = str(
                    item["model"] or ""
                )
        for row in rows:
            row["model"] = models.get(
                (str(row["equipment_type"]), str(row["equipment_no"])), ""
            )
        return rows

    def card(self, code: str) -> dict | None:
        """Карточка РМ: реквизиты, ответственный и список техники."""
        current = self.get_current(code)
        if current is None:
            return None
        card = dict(current)
        card["user"] = None
        if current.get("user_login"):
            row = self.db.query_one(
                "SELECT login, fio, department, position FROM users"
                " WHERE login = ? AND valid_to IS NULL",
                (str(current["user_login"]),),
            )
            card["user"] = dict(row) if row else None
        card["users"] = self._workplace_users(code)
        card["devices"] = self.devices(code)
        return card

    def with_equipment(self, limit: int = 500, search: str = "") -> list[dict]:
        """Список РМ с перечнем техники одной строкой (для обзора)."""
        sql = (
            "SELECT w.code, w.location, w.user_login, w.status,"
            " u.fio AS user_fio,"
            " (SELECT GROUP_CONCAT(e.equipment_no, ', ')"
            "   FROM workplace_equipment e"
            "   WHERE e.workplace_code = w.code AND e.valid_to IS NULL) AS devices"
            " FROM workplaces w"
            " LEFT JOIN users u ON u.login = w.user_login AND u.valid_to IS NULL"
            " WHERE w.valid_to IS NULL"
        )
        params: list = []
        text = (search or "").strip()
        if text:
            like = f"%{text}%"
            sql += (
                " AND (w.code LIKE ? OR w.location LIKE ? OR w.user_login LIKE ?"
                " OR u.fio LIKE ? OR devices LIKE ?)"
            )
            params.extend([like] * 5)
        sql += " ORDER BY w.code LIMIT ?"
        params.append(int(limit))
        rows = [dict(row) for row in self.db.query(sql, params)]
        labeled = self._labeled_devices([str(row["code"]) for row in rows])
        for row in rows:
            row["devices"] = labeled.get(str(row["code"]), "")
        return rows
