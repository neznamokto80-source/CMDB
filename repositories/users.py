"""Репозиторий справочника пользователей."""
from __future__ import annotations

from repositories.base import VersionedRepository


class UserRepository(VersionedRepository):
    """Версионная таблица users с бизнес-ключом login (нижний регистр)."""

    entity = "users"
    table = "users"
    write_table = "users_data"
    entity_id_column = "user_id"
    key_field = "login"
    label = "Пользователь"
    key_prefix = "user"
    key_upper = False

    # --- карточка -----------------------------------------------------
    def devices(self, login: str) -> list[dict]:
        """Техника, выданная пользователю (активные связи)."""
        rows = self.db.query(
            "SELECT row_id, equipment_type, equipment_no, relation, comment, valid_from"
            " FROM user_equipment WHERE user_login = ? AND valid_to IS NULL"
            " ORDER BY equipment_type, equipment_no",
            (self.normalize_key(login),),
        )
        return [dict(row) for row in rows]

    def workplaces(self, login: str) -> list[dict]:
        """Рабочие места, где этот пользователь — ответственный."""
        rows = self.db.query(
            "SELECT code, location, status, valid_from FROM workplaces"
            " WHERE user_login = ? AND valid_to IS NULL ORDER BY code",
            (self.normalize_key(login),),
        )
        return [dict(row) for row in rows]

    def choices(self) -> list[tuple[str, str]]:
        """Пары (логин, подпись) для выпадающих списков."""
        rows = self.db.query(
            "SELECT login, fio, department FROM users WHERE valid_to IS NULL"
            " ORDER BY login"
        )
        result = []
        for row in rows:
            label = f"{row['login']}"
            if row["fio"]:
                label += f" — {row['fio']}"
            result.append((str(row["login"]), label))
        return result
