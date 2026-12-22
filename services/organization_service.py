"""
Иерархия подразделений и локаций (DEPTM1 / LOCATIONM1).

Записи справочников не версионные: важна текущая иерархия. Удаление —
мягкое (deleted = 1). При смене родителя проверяется, что новый родитель не
является потомком узла: иначе получился бы цикл. Дочерние узлы выбираются
рекурсивно (WITH RECURSIVE) для фильтра «включая подотделы».
"""
from __future__ import annotations

import logging
import sqlite3

from db.connection import Database
from repositories.audit import AuditRepository
from utils.errors import ConflictError, NotFoundError, ValidationError
from utils.timeutil import now_utc

logger = logging.getLogger(__name__)


class OrganizationService:
    """Подразделения и локации: дерево, изменение, фильтры."""

    def __init__(self, database: Database, user: str = ""):
        self.db = database
        self.user = user or "system"

    # ------------------------------------------------------------------ #
    #  Общие части
    # ------------------------------------------------------------------ #
    @staticmethod
    def _table(kind: str) -> tuple[str, str, str]:
        """(таблица, колонка id, колонка названия) по виду справочника."""
        if kind == "departments":
            return "departments", "department_id", "name"
        if kind == "locations":
            return "locations", "location_id", "name"
        raise ValidationError("kind", "Неизвестный вид справочника")

    def descendants(self, kind: str, ident: int) -> list[int]:
        """Узел и все его потомки (рекурсивно)."""
        table, id_col, _name = self._table(kind)
        rows = self.db.query(
            f"WITH RECURSIVE sub(id) AS ("
            f"  SELECT {id_col} FROM {table} WHERE {id_col} = ?"  # sql-safe
            f"  UNION"
            f"  SELECT child.{id_col} FROM {table} child"  # sql-safe
            f"   JOIN sub ON child.parent_id = sub.id"
            f"   WHERE child.deleted = 0"
            f") SELECT id FROM sub",
            (int(ident),),
        )
        return [int(row["id"]) for row in rows]

    def _is_descendant(self, conn: sqlite3.Connection, table: str,
                       id_col: str, node: int, candidate: int) -> bool:
        """Является ли candidate потомком node (или равен node)."""
        if int(node) == int(candidate):
            return True
        row = conn.execute(
            f"WITH RECURSIVE sub(id) AS ("
            f"  SELECT {id_col} FROM {table} WHERE parent_id = ? AND deleted = 0"  # sql-safe
            f"  UNION"
            f"  SELECT child.{id_col} FROM {table} child"  # sql-safe
            f"   JOIN sub ON child.parent_id = sub.id"
            f"   WHERE child.deleted = 0"
            f") SELECT 1 FROM sub WHERE id = ? LIMIT 1",
            (int(node), int(candidate)),
        ).fetchone()
        return row is not None

    def _tree(self, table: str, id_col: str, extra: str = "") -> list[dict]:
        """Дерево узлов: корни и вложенные children."""
        cols = f"{id_col}, parent_id, name, deleted"
        if extra:
            cols += f", {extra}"
        rows = [
            dict(row) for row in self.db.query(
                f"SELECT {cols} FROM {table} WHERE deleted = 0 ORDER BY name"  # sql-safe
            )
        ]
        by_id = {int(row[id_col]): row for row in rows}
        for row in rows:
            row.setdefault("children", [])
        roots: list[dict] = []
        for row in rows:
            parent = row.get("parent_id")
            if parent is not None and int(parent) in by_id:
                by_id[int(parent)]["children"].append(row)
            else:
                roots.append(row)
        return roots

    # ------------------------------------------------------------------ #
    #  Подразделения
    # ------------------------------------------------------------------ #
    def list_departments(self) -> list[dict]:
        rows = self.db.query(
            "SELECT * FROM departments WHERE deleted = 0 ORDER BY name"
        )
        return [dict(row) for row in rows]

    def department_tree(self) -> list[dict]:
        return self._tree("departments", "department_id", "code")

    def get_department(self, ident: int) -> dict:
        row = self.db.query_one(
            "SELECT * FROM departments WHERE department_id = ? AND deleted = 0",
            (int(ident),),
        )
        if row is None:
            raise NotFoundError("Подразделение не найдено")
        return dict(row)

    def create_department(self, name: str, code: str = "",
                          parent_id: int | None = None) -> int:
        title = str(name or "").strip()
        if not title:
            raise ValidationError("name", "Укажите название подразделения")
        with self.db.transaction() as conn:
            if parent_id is not None:
                self._require_parent(conn, "departments", "department_id",
                                     parent_id)
            duplicate = None
            for row in conn.execute("SELECT name FROM departments WHERE deleted = 0").fetchall():
                if str(row["name"] or "").strip().casefold() == title.casefold():
                    duplicate = row
                    break
            if duplicate is not None:
                raise ValidationError("name", "Подразделение с таким названием уже есть")
            ident = int(
                conn.execute(
                    "SELECT COALESCE(MAX(department_id), 0) + 1 FROM departments"
                ).fetchone()[0]
            )
            text_code = str(code or "").strip() or f"DEP-{ident:04d}"
            conn.execute(
                "INSERT INTO departments(department_id, parent_id, code, name,"
                " deleted) VALUES (?,?,?,?,0)",
                (ident, parent_id, text_code, title),
            )
            AuditRepository.write(
                conn, "departments", str(ident), "CREATE", now_utc(),
                self.user, {"name": title, "parent_id": [None, parent_id]},
            )
        return ident

    def update_department(self, ident: int, name: str | None = None,
                          code: str | None = None,
                          parent_id: int | None | str = "keep") -> None:
        table, id_col, _name = self._table("departments")
        with self.db.transaction() as conn:
            current = conn.execute(
                f"SELECT * FROM {table} WHERE {id_col} = ? AND deleted = 0",  # sql-safe
                (int(ident),),
            ).fetchone()
            if current is None:
                raise NotFoundError("Подразделение не найдено")
            new_parent = current["parent_id"] if parent_id == "keep" else parent_id
            if new_parent == "":
                new_parent = None
            if new_parent is not None:
                new_parent = int(new_parent)
                self._require_parent(conn, table, id_col, new_parent)
                if self._is_descendant(conn, table, id_col, ident, new_parent):
                    raise ConflictError(
                        "Нельзя выбрать родителем подчинённое подразделение"
                    )
            new_name = str(current["name"] if name is None else name).strip()
            if not new_name:
                raise ValidationError("name", "Укажите название подразделения")
            duplicate = None
            for row in conn.execute(
                "SELECT department_id, name FROM departments WHERE deleted = 0"
            ).fetchall():
                if int(row["department_id"]) == int(ident):
                    continue
                if str(row["name"] or "").strip().casefold() == new_name.casefold():
                    duplicate = row
                    break
            if duplicate is not None:
                raise ValidationError("name", "Подразделение с таким названием уже есть")
            new_code = str(current["code"] if code is None else code).strip()
            conn.execute(
                f"UPDATE {table} SET parent_id = ?, code = ?, name = ?"
                f" WHERE {id_col} = ?",
                (new_parent, new_code, new_name, int(ident)),
            )
            AuditRepository.write(
                conn, "departments", str(int(ident)), "UPDATE", now_utc(),
                self.user,
                {"name": [current["name"], new_name],
                 "parent_id": [current["parent_id"], new_parent]},
            )

    def set_department_parent(self, ident: int,
                              parent_id: int | None) -> None:
        self.update_department(ident, parent_id=parent_id)

    def delete_department(self, ident: int) -> None:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM departments WHERE department_id = ?"
                " AND deleted = 0", (int(ident),),
            ).fetchone()
            if row is None:
                raise NotFoundError("Подразделение не найдено")
            child = conn.execute(
                "SELECT 1 FROM departments WHERE parent_id = ? AND deleted = 0",
                (int(ident),),
            ).fetchone()
            if child is not None:
                raise ConflictError(
                    "Сначала перенесите или удалите подчинённые подразделения"
                )
            conn.execute(
                "UPDATE departments SET deleted = 1 WHERE department_id = ?",
                (int(ident),),
            )
            AuditRepository.write(
                conn, "departments", str(int(ident)), "DELETE", now_utc(),
                self.user, {"deleted": [0, 1]},
            )

    def department_names_with_children(self, name: str) -> list[str]:
        """Названия подразделения и всех его потомков (для фильтра)."""
        text = str(name or "").strip()
        if not text:
            return []
        row = self.db.query_one(
            "SELECT department_id FROM departments"
            " WHERE name = ? AND deleted = 0 LIMIT 1",
            (text,),
        )
        if row is None:
            return [text]
        ids = self.descendants("departments", int(row["department_id"]))
        marks = ", ".join("?" for _ in ids)
        names = [
            str(item["name"]) for item in self.db.query(
                f"SELECT name FROM departments WHERE department_id IN ({marks})",
                ids,
            )
        ]
        return sorted(set(names) | {text})

    # ------------------------------------------------------------------ #
    #  Локации
    # ------------------------------------------------------------------ #
    def list_locations(self) -> list[dict]:
        rows = self.db.query(
            "SELECT * FROM locations WHERE deleted = 0 ORDER BY name"
        )
        return [dict(row) for row in rows]

    def location_tree(self) -> list[dict]:
        return self._tree("locations", "location_id", "location_type")

    def get_location(self, ident: int) -> dict:
        row = self.db.query_one(
            "SELECT * FROM locations WHERE location_id = ? AND deleted = 0",
            (int(ident),),
        )
        if row is None:
            raise NotFoundError("Локация не найдена")
        return dict(row)

    def create_location(self, name: str, location_type: str = "room",
                        parent_id: int | None = None) -> int:
        title = str(name or "").strip()
        if not title:
            raise ValidationError("name", "Укажите название локации")
        with self.db.transaction() as conn:
            if parent_id is not None:
                self._require_parent(conn, "locations", "location_id", parent_id)
            duplicate = None
            for row in conn.execute("SELECT name FROM locations WHERE deleted = 0").fetchall():
                if str(row["name"] or "").strip().casefold() == title.casefold():
                    duplicate = row
                    break
            if duplicate is not None:
                raise ValidationError("name", "Локация с таким названием уже есть")
            ident = int(
                conn.execute(
                    "SELECT COALESCE(MAX(location_id), 0) + 1 FROM locations"
                ).fetchone()[0]
            )
            conn.execute(
                "INSERT INTO locations(location_id, parent_id, location_type,"
                " name, deleted) VALUES (?,?,?,?,0)",
                (ident, parent_id, str(location_type or "room"), title),
            )
            AuditRepository.write(
                conn, "locations", str(ident), "CREATE", now_utc(),
                self.user, {"name": title, "parent_id": [None, parent_id]},
            )
        return ident

    def update_location(self, ident: int, name: str | None = None,
                        location_type: str | None = None,
                        parent_id: int | None | str = "keep") -> None:
        table, id_col, _name = self._table("locations")
        with self.db.transaction() as conn:
            current = conn.execute(
                f"SELECT * FROM {table} WHERE {id_col} = ? AND deleted = 0",  # sql-safe
                (int(ident),),
            ).fetchone()
            if current is None:
                raise NotFoundError("Локация не найдена")
            new_parent = current["parent_id"] if parent_id == "keep" else parent_id
            if new_parent == "":
                new_parent = None
            if new_parent is not None:
                new_parent = int(new_parent)
                self._require_parent(conn, table, id_col, new_parent)
                if self._is_descendant(conn, table, id_col, ident, new_parent):
                    raise ConflictError(
                        "Нельзя выбрать родителем вложенную локацию"
                    )
            new_name = str(current["name"] if name is None else name).strip()
            if not new_name:
                raise ValidationError("name", "Укажите название локации")
            duplicate = None
            for row in conn.execute(
                "SELECT location_id, name FROM locations WHERE deleted = 0"
            ).fetchall():
                if int(row["location_id"]) == int(ident):
                    continue
                if str(row["name"] or "").strip().casefold() == new_name.casefold():
                    duplicate = row
                    break
            if duplicate is not None:
                raise ValidationError("name", "Локация с таким названием уже есть")
            new_type = str(
                current["location_type"] if location_type is None
                else location_type or "room"
            ).strip() or "room"
            conn.execute(
                f"UPDATE {table} SET parent_id = ?, location_type = ?, name = ?"
                f" WHERE {id_col} = ?",
                (new_parent, new_type, new_name, int(ident)),
            )
            AuditRepository.write(
                conn, "locations", str(int(ident)), "UPDATE", now_utc(),
                self.user,
                {"name": [current["name"], new_name],
                 "parent_id": [current["parent_id"], new_parent]},
            )

    def set_location_parent(self, ident: int, parent_id: int | None) -> None:
        self.update_location(ident, parent_id=parent_id)

    def delete_location(self, ident: int) -> None:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM locations WHERE location_id = ? AND deleted = 0",
                (int(ident),),
            ).fetchone()
            if row is None:
                raise NotFoundError("Локация не найдена")
            child = conn.execute(
                "SELECT 1 FROM locations WHERE parent_id = ? AND deleted = 0",
                (int(ident),),
            ).fetchone()
            if child is not None:
                raise ConflictError(
                    "Сначала перенесите или удалите вложенные локации"
                )
            conn.execute(
                "UPDATE locations SET deleted = 1 WHERE location_id = ?",
                (int(ident),),
            )
            AuditRepository.write(
                conn, "locations", str(int(ident)), "DELETE", now_utc(),
                self.user, {"deleted": [0, 1]},
            )

    def location_names_with_children(self, name: str) -> list[str]:
        """Названия локации и всех вложенных локаций (для фильтра)."""
        text = str(name or "").strip()
        if not text:
            return []
        row = self.db.query_one(
            "SELECT location_id FROM locations"
            " WHERE name = ? AND deleted = 0 LIMIT 1",
            (text,),
        )
        if row is None:
            return [text]
        ids = self.descendants("locations", int(row["location_id"]))
        marks = ", ".join("?" for _ in ids)
        names = [
            str(item["name"]) for item in self.db.query(
                f"SELECT name FROM locations WHERE location_id IN ({marks})",
                ids,
            )
        ]
        return sorted(set(names) | {text})

    # ------------------------------------------------------------------ #
    #  Служебные проверки
    # ------------------------------------------------------------------ #
    @staticmethod
    def _require_parent(conn: sqlite3.Connection, table: str, id_col: str,
                        parent_id: int) -> None:
        row = conn.execute(
            f"SELECT 1 FROM {table} WHERE {id_col} = ? AND deleted = 0",  # sql-safe
            (int(parent_id),),
        ).fetchone()
        if row is None:
            raise NotFoundError("Родительский узел не найден")
