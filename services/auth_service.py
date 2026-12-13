"""
Вход по логину и паролю. Роль хранится в базе.

Роль в config.json ничего не защищала: у кого есть EXE, тот правит конфиг и
становится администратором. Поэтому учётные записи, пароли и роли лежат в
таблице `app_users` общей базы. Журнал «кто изменил» берёт логин из неё, а
не из имени в системе.

Пароль хранится не текстом: PBKDF2-HMAC-SHA256, своя соль у каждой записи.
Библиотек нет — только стандартный hashlib.

Учётная запись может быть без пароля: у неё пустой хеш. Первый вход —
логин `admin` с пустым паролем. Это знак «пароль ещё не задан», а не
открытая дверь: вход пустым паролем проверяется так же строго.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import secrets

from db.connection import Database
from utils.errors import ConflictError, NotFoundError, ValidationError
from utils.timeutil import now_utc

logger = logging.getLogger(__name__)

#: Число повторов хеширования: пароль и соль в БД, не в конфиге.
ITERATIONS = 120_000
#: Первая учётная запись: логин `admin` без пароля.
DEFAULT_ADMIN_LOGIN = "admin"
DEFAULT_ADMIN_PASSWORD = ""
#: Минимальная длина нового пароля.
MIN_PASSWORD_LENGTH = 6

ROLES = ("admin", "editor", "viewer")


def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    """Возвращает (хеш, соль) для пароля."""
    text = str(password or "")
    if not text:
        raise ValidationError("password", "Пароль не может быть пустым")
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", text.encode("utf-8"), salt.encode("utf-8"), ITERATIONS
    )
    return digest.hex(), salt


def check_password(password: str, salt: str, expected: str) -> bool:
    """Сверяет пароль с сохранённым хешем (постоянное время сравнения).

    Пустой хеш значит «пароль не задан»: такая учётная запись пускает
    только с пустым паролем.
    """
    if not str(expected or ""):
        return not str(password or "")
    try:
        actual, _salt = hash_password(password, salt)
    except ValidationError:
        return False
    return hmac.compare_digest(actual, str(expected or ""))


def normalize_login(login: str) -> str:
    """Логин без пробелов по краям и в нижнем регистре."""
    text = str(login or "").strip().lower()
    if not text:
        raise ValidationError("login", "Укажите логин")
    return text


class AuthService:
    """Учётные записи, пароли и роли из таблицы app_users."""

    def __init__(self, database: Database):
        self.db = database

    # ------------------------------------------------------------------ #
    #  Первый запуск
    # ------------------------------------------------------------------ #
    def has_users(self) -> bool:
        return int(self.db.scalar("SELECT COUNT(*) FROM app_users", default=0)) > 0

    def ensure_bootstrap(self) -> bool:
        """Создаёт первого администратора, если учётных записей нет."""
        if self.has_users():
            return False
        login = os.environ.get("CMDB_ADMIN_LOGIN", DEFAULT_ADMIN_LOGIN)
        password = os.environ.get("CMDB_ADMIN_PASSWORD", DEFAULT_ADMIN_PASSWORD)
        self.add(login, password, "admin", full_name="Администратор")
        logger.warning(
            "Создана первая учётная запись «%s». Смените пароль в разделе "
            "«Пользователи и роли».",
            login,
        )
        return True

    # ------------------------------------------------------------------ #
    #  Вход
    # ------------------------------------------------------------------ #
    def authenticate(self, login: str, password: str) -> dict | None:
        """Проверяет логин и пароль. Возвращает запись пользователя."""
        try:
            text = normalize_login(login)
        except ValidationError:
            return None
        row = self.db.query_one(
            "SELECT * FROM app_users WHERE login = ? AND is_active = 1", (text,)
        )
        if row is None:
            return None
        if not check_password(password, str(row["password_salt"]),
                              str(row["password_hash"])):
            logger.warning("Неверный пароль: %s", text)
            return None
        self.db.execute(
            "UPDATE app_users SET last_login = ? WHERE id = ?",
            (now_utc(), int(row["id"])),
        )
        result = dict(row)
        logger.info("Вход выполнен: %s (%s)", result["login"], result["role"])
        return result

    # ------------------------------------------------------------------ #
    #  Учётные записи
    # ------------------------------------------------------------------ #
    def list_users(self) -> list[dict]:
        rows = self.db.query(
            "SELECT id, login, full_name, department, role, is_active,"
            " created_at, last_login FROM app_users ORDER BY login"
        )
        return [dict(row) for row in rows]

    def get(self, user_id: int) -> dict | None:
        row = self.db.query_one("SELECT * FROM app_users WHERE id = ?", (int(user_id),))
        return dict(row) if row else None

    def add(
        self,
        login: str,
        password: str,
        role: str = "viewer",
        full_name: str = "",
        department: str = "",
    ) -> int:
        """Создаёт учётную запись."""
        text = normalize_login(login)
        if role not in ROLES:
            raise ValidationError("role", "Неизвестная роль")
        text_password = str(password or "")
        if text_password and len(text_password) < MIN_PASSWORD_LENGTH:
            raise ValidationError(
                "password",
                f"Пароль короче {MIN_PASSWORD_LENGTH} символов",
            )
        # Пустой пароль — учётная запись без пароля (так создаётся admin).
        digest, salt = (
            hash_password(text_password) if text_password else ("", "")
        )
        with self.db.transaction() as conn:
            exists = conn.execute(
                "SELECT 1 FROM app_users WHERE login = ?", (text,)
            ).fetchone()
            if exists:
                raise ConflictError(f"Учётная запись «{text}» уже есть")
            cursor = conn.execute(
                "INSERT INTO app_users(login, full_name, department, role,"
                " password_hash, password_salt, is_active, created_at)"
                " VALUES (?,?,?,?,?,?,1,?)",
                (
                    text,
                    (full_name or "").strip()[:120] or None,
                    (department or "").strip()[:120] or None,
                    role,
                    digest,
                    salt,
                    now_utc(),
                ),
            )
            return int(cursor.lastrowid)

    def set_password(self, user_id: int, password: str) -> None:
        """Меняет пароль. Пустая строка снимает пароль с учётной записи."""
        text = str(password or "")
        if text and len(text) < MIN_PASSWORD_LENGTH:
            raise ValidationError(
                "password", f"Пароль короче {MIN_PASSWORD_LENGTH} символов"
            )
        if self.get(user_id) is None:
            raise NotFoundError("Учётная запись не найдена")
        digest, salt = hash_password(text) if text else ("", "")
        self.db.execute(
            "UPDATE app_users SET password_hash = ?, password_salt = ?"
            " WHERE id = ?",
            (digest, salt, int(user_id)),
        )
        logger.info("Пароль учётной записи %s изменён", user_id)

    def change_own_password(self, login: str, old_password: str,
                            new_password: str) -> None:
        """Меняет свой пароль: сначала проверяется старый."""
        user = self.authenticate(login, old_password)
        if user is None:
            raise ValidationError("old_password", "Старый пароль неверен")
        self.set_password(int(user["id"]), new_password)

    def set_role(self, user_id: int, role: str) -> None:
        """Меняет роль учётной записи."""
        if role not in ROLES:
            raise ValidationError("role", "Неизвестная роль")
        user = self.get(user_id)
        if user is None:
            raise NotFoundError("Учётная запись не найдена")
        if user["role"] == "admin" and role != "admin":
            others = int(
                self.db.scalar(
                    "SELECT COUNT(*) FROM app_users"
                    " WHERE role = 'admin' AND is_active = 1 AND id <> ?",
                    (int(user_id),),
                    default=0,
                )
            )
            if others == 0:
                raise ConflictError(
                    "Это последний администратор. Сначала назначьте другого."
                )
        self.db.execute(
            "UPDATE app_users SET role = ? WHERE id = ?", (role, int(user_id))
        )

    def set_active(self, user_id: int, active: bool) -> None:
        """Включает или отключает учётную запись."""
        user = self.get(user_id)
        if user is None:
            raise NotFoundError("Учётная запись не найдена")
        if not active and user["role"] == "admin":
            others = int(
                self.db.scalar(
                    "SELECT COUNT(*) FROM app_users"
                    " WHERE role = 'admin' AND is_active = 1 AND id <> ?",
                    (int(user_id),),
                    default=0,
                )
            )
            if others == 0:
                raise ConflictError("Нельзя отключить последнего администратора.")
        self.db.execute(
            "UPDATE app_users SET is_active = ? WHERE id = ?",
            (1 if active else 0, int(user_id)),
        )


__all__ = [
    "AuthService",
    "hash_password",
    "check_password",
    "normalize_login",
    "MIN_PASSWORD_LENGTH",
    "ROLES",
]
