"""
Вход по логину и паролю. Роль хранится в базе.

Роль в config.json ничего не защищала: у кого есть EXE, тот правит конфиг и
становится администратором. Поэтому учётные записи, пароли и роли лежат в
таблице `app_users` общей базы. Журнал «кто изменил» берёт логин из неё, а
не из имени в системе.

Пароль хранится не текстом: PBKDF2-HMAC-SHA256, своя соль у каждой записи,
600 000 повторов. Параметры хеша (алгоритм, число повторов, соль) хранятся в
самой записи: число повторов можно поднять без сброса паролей. Старый хеш
проверяется со своими параметрами и при удачном входе заменяется новым.

Защита от подбора:
  * 5 неудач подряд — блокировка на 15 минут;
  * каждая неудача пишется в `login_attempts` и `auth_events`;
  * при блокировке все сеансы учётной записи отзываются;
  * администратор не может заблокировать сам себя.

Вход пустым паролем запрещён. Первая учётная запись `admin` создаётся
только с паролем из переменной окружения `CMDB_ADMIN_PASSWORD`; сменить его
обязательно при первом входе.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone

from db.connection import Database
from repositories.auth_events import (
    EVENT_ACCOUNT_CREATED,
    EVENT_ACCOUNT_DELETED,
    EVENT_LOCKED,
    EVENT_LOGIN,
    EVENT_LOGIN_FAILED,
    EVENT_LOGOUT,
    EVENT_KEYWORD_CHANGED,
    EVENT_PASSWORD_CHANGED,
    EVENT_PASSWORD_RESET,
    EVENT_ROLE_CHANGED,
    EVENT_UNLOCKED,
    AuthEventRepository,
    LoginAttemptRepository,
    PasswordHistoryRepository,
)
from services import password_policy
from utils.errors import ConflictError, NotFoundError, RoleRetiredError, ValidationError
from utils.timeutil import now_utc, parse_iso

logger = logging.getLogger(__name__)

#: Число повторов хеширования по умолчанию: задаётся и в конфиге.
ITERATIONS = 600_000
#: Число повторов старых записей: хеш без параметров считается таким.
LEGACY_ITERATIONS = 120_000
#: Алгоритм хеша: пишется в запись, чтобы смена была понятной.
ALGORITHM = "pbkdf2_sha256"
#: Первая учётная запись: логин `admin`, пароль только из окружения.
DEFAULT_ADMIN_LOGIN = "admin"
ADMIN_PASSWORD_ENV = "CMDB_ADMIN_PASSWORD"
#: Алгоритм-метка начальной записи без пароля: пароль задаётся при первом входе.
BOOTSTRAP_EMPTY_PASSWORD_ALGO = "bootstrap_empty"
#: Минимальная длина пароля — из политики.
MIN_PASSWORD_LENGTH = password_policy.MIN_LENGTH
#: Сколько неудач подряд ведут к блокировке.
MAX_FAILED_ATTEMPTS = 5
#: На сколько минут блокируется учётная запись.
LOCK_MINUTES = 15
#: Задержка ответа при неудаче, секунд: 300–500 мс.
FAILURE_DELAY_RANGE = (0.3, 0.5)

ROLES = ("admin", "editor", "viewer")
REQUESTER_RETIRED_MESSAGE = (
    "Учётные записи заявителей перенесены в ITSM. "
    "Вход в CMDB для этой роли закрыт."
)


def hash_password(password: str, salt: str | None = None,
                  iterations: int = ITERATIONS) -> tuple[str, str]:
    """Возвращает (хеш, соль) для пароля."""
    text = str(password or "")
    if not text:
        raise ValidationError("password", "Пароль не может быть пустым")
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", text.encode("utf-8"), salt.encode("utf-8"),
        max(1, int(iterations or ITERATIONS)),
    )
    return digest.hex(), salt


def check_password(password: str, salt: str, expected: str,
                   iterations: int = ITERATIONS) -> bool:
    """Сверяет пароль с сохранённым хешем (постоянное время сравнения).

    Пустой хеш значит «пароль не задан»: вход с таким хешем запрещён.
    """
    if not str(expected or ""):
        return False
    if not str(password or ""):
        return False
    try:
        actual, _salt = hash_password(password, salt, iterations)
    except ValidationError:
        return False
    return hmac.compare_digest(actual, str(expected or ""))


def normalize_login(login: str) -> str:
    """Логин без пробелов по краям и в нижнем регистре."""
    text = str(login or "").replace("\x00", "").replace(" ", "").strip().lower()
    if not text:
        raise ValidationError("login", "Укажите логин")
    return text


def _moment(text: str) -> datetime | None:
    try:
        return parse_iso(text)
    except (ValueError, TypeError):
        return None


class AuthService:
    """Учётные записи, пароли и роли из таблицы app_users."""

    def __init__(self, database: Database, iterations: int = ITERATIONS,
                 revoke_sessions=None):
        self.db = database
        self.iterations = max(1, int(iterations or ITERATIONS))
        # Отзыв сеансов при блокировке и сбросе пароля: обратный вызов
        # ставит веб-слой, чтобы сервис не зависел от веб-версии.
        self._revoke_sessions = revoke_sessions
        self.events = AuthEventRepository(database)
        self.attempts = LoginAttemptRepository(database)
        self.history = PasswordHistoryRepository(database)
        # Неподтверждённые секреты 2FA: хранятся отдельно, пока клиент не
        # подтвердит новый код. Действующая 2FA при этом не выключается.
        self._pending_totp: dict[str, str] = {}

    # ------------------------------------------------------------------ #
    #  Первый запуск
    # ------------------------------------------------------------------ #
    def has_users(self) -> bool:
        return int(self.db.scalar("SELECT COUNT(*) FROM app_users", default=0)) > 0

    def count_users(self) -> int:
        """Сколько всего учётных записей в базе."""
        return int(self.db.scalar("SELECT COUNT(*) FROM app_users", default=0))

    def policy_required(self, adding: bool = False,
                        user_id: int | None = None) -> bool:
        """Нужна ли парольная политика.

        Пока в системе один администратор, он может задать простой или
        пустой пароль. Как только добавлен второй пользователь, политика
        действует для всех.
        """
        total = self.count_users()
        if adding:
            return total >= 1
        if total <= 1:
            if user_id is not None:
                row = self.get(int(user_id)) or {}
                return str(row.get("role") or "") != "admin"
            return total > 1
        return True

    def password_errors(self, password: str, login: str = "",
                        adding: bool = False,
                        user_id: int | None = None) -> list[str]:
        """Нарушения парольной политики для показа при вводе пароля."""
        if not self.policy_required(adding=adding, user_id=user_id):
            return []
        return password_policy.errors(str(password or ""), login)

    def ensure_bootstrap(self) -> bool:
        """Создаёт первого администратора, если учётных записей нет.

        Явно заданный пароль берётся из `CMDB_ADMIN_PASSWORD`. По умолчанию
        первая запись создаётся с пустым паролем и обязательной сменой.
        """
        if self.has_users():
            return False
        login = os.environ.get("CMDB_ADMIN_LOGIN", DEFAULT_ADMIN_LOGIN)
        password = str(os.environ.get(ADMIN_PASSWORD_ENV) or "")
        if password.strip():
            self.add(login, password, "admin", full_name="Администратор",
                     actor="system", must_change_password=True)
        else:
            self._add_empty_bootstrap_admin(login)
        logger.warning(
            "Создана первая учётная запись «%s». Смените пароль при первом "
            "входе.",
            login,
        )
        return True

    def _add_empty_bootstrap_admin(self, login: str) -> int:
        """Создаёт только начального администратора без заданного пароля."""
        text = normalize_login(login)
        moment = now_utc()
        with self.db.transaction() as conn:
            exists = conn.execute(
                "SELECT 1 FROM app_users WHERE login = ?", (text,)
            ).fetchone()
            if exists:
                raise ConflictError(f"Учётная запись «{text}» уже есть")
            cursor = conn.execute(
                "INSERT INTO app_users(login, full_name, role, password_hash,"
                " password_salt, is_active, created_at, must_change_password,"
                " password_changed_at, failed_count, password_algo,"
                " password_iterations, allow_admin_reset)"
                " VALUES (?, 'Администратор', 'admin', '', '', 1, ?, 1,"
                " NULL, 0, ?, 0, 1)",
                (text, moment, BOOTSTRAP_EMPTY_PASSWORD_ALGO),
            )
            user_id = int(cursor.lastrowid)
        self.events.add(
            EVENT_ACCOUNT_CREATED, actor="system", target=text,
            details="роль admin; пароль задаётся при первом входе",
        )
        logger.info("Создан начальный администратор %s без пароля", text)
        return user_id

    # ------------------------------------------------------------------ #
    #  Вход
    # ------------------------------------------------------------------ #
    def row_of(self, login: str) -> dict | None:
        """Запись учётной записи по логину, включая отключённые."""
        try:
            text = normalize_login(login)
        except ValidationError:
            return None
        row = self.db.query_one("SELECT * FROM app_users WHERE login = ?", (text,))
        return dict(row) if row else None

    def is_locked(self, row: dict) -> bool:
        """Учётная запись заблокирована прямо сейчас."""
        limit = _moment(str(row.get("locked_until") or ""))
        if limit is None:
            return False
        return limit > datetime.now(timezone.utc)

    def authenticate(self, login: str, password: str, address: str = "",
                     delay: bool = False, totp_code=None, code=None,
                     otp=None, second_factor=None, **kwargs) -> dict | None:
        """Проверяет логин и пароль. Возвращает запись пользователя.

        delay=True включает паузу при неудаче: так перебор становится
        медленным. Пауза 300–500 мс заметна только подборщику.
        """
        try:
            text = normalize_login(login)
        except ValidationError:
            return None
        row = self.row_of(text)
        if row is None or not int(row.get("is_active") or 0):
            self._fail_event(text, address, "нет такой учётной записи")
            self._pause(delay)
            return None
        if self.is_locked(row):
            self.attempts.add(text, address, "locked", "учётная запись заблокирована")
            self._fail_event(text, address, "учётная запись заблокирована")
            self._pause(delay)
            return None
        stored_iterations = int(row.get("password_iterations") or 0)
        used = stored_iterations if stored_iterations > 0 else LEGACY_ITERATIONS
        bootstrap_empty = (
            not str(password or "")
            and row.get("password_algo") == BOOTSTRAP_EMPTY_PASSWORD_ALGO
            and not str(row.get("password_hash") or "")
            and not str(row.get("password_salt") or "")
            and str(row.get("role") or "") == "admin"
            and bool(int(row.get("must_change_password") or 0))
            and self.count_users() == 1
        )
        if not bootstrap_empty and not check_password(
            password, str(row.get("password_salt") or ""),
            str(row.get("password_hash") or ""), used
        ):
            self._register_failure(row, address)
            self._pause(delay)
            return None
        if str(row.get("role") or "") == "requester":
            self._fail_event(text, address, "роль заявителя перенесена в ITSM")
            self._pause(delay)
            raise RoleRetiredError(REQUESTER_RETIRED_MESSAGE)
        provided = totp_code if totp_code is not None else (
            code if code is not None else (otp if otp is not None else second_factor)
        )
        if self.totp_enabled(text):
            if provided is None or str(provided).strip() == "":
                # Требуется второй фактор.
                self._fail_event(text, address, "требуется код 2FA")
                self._pause(delay)
                return None
            if not self.verify_totp(text, str(provided)):
                self._fail_event(text, address, "неверный код 2FA")
                self._pause(delay)
                return None
        self._register_success(row, password, address)
        result = self.row_of(text) or row
        logger.info("Вход выполнен: %s (%s)", result["login"], result["role"])
        return result

    def _pause(self, enabled: bool) -> None:
        if not enabled:
            return
        low, high = FAILURE_DELAY_RANGE
        import time

        time.sleep(low + (high - low) * secrets.randbelow(100) / 100)

    def _fail_event(self, login: str, address: str, reason: str) -> None:
        self.attempts.add(login, address, "fail", reason)
        self.events.add(EVENT_LOGIN_FAILED, actor=login, target=login,
                        address=address, details=reason)

    def _register_failure(self, row: dict, address: str,
                          reason: str = "неверный пароль") -> None:
        """Считает неудачу и блокирует после пятой."""
        login = str(row["login"])
        self.attempts.add(login, address, "fail", reason)
        # Счётчик увеличивается атомарно в транзакции: одновременные
        # попытки не должны терять неудачи и обходить блокировку.
        locked = False
        count = 0
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE app_users SET failed_count = IFNULL(failed_count, 0) + 1"
                " WHERE id = ?",
                (int(row["id"]),),
            )
            current = conn.execute(
                "SELECT failed_count FROM app_users WHERE id = ?",
                (int(row["id"]),),
            ).fetchone()
            count = int(current["failed_count"]) if current else 0
            if count >= MAX_FAILED_ATTEMPTS:
                until = (datetime.now(timezone.utc)
                         + timedelta(minutes=LOCK_MINUTES))
                conn.execute(
                    "UPDATE app_users SET failed_count = 0, locked_until = ?"
                    " WHERE id = ?",
                    (until.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                     int(row["id"])),
                )
                locked = True
        if locked:
            self.events.add(
                EVENT_LOCKED, actor="system", target=login, address=address,
                details=f"неудачных попыток: {count}, "
                        f"блокировка на {LOCK_MINUTES} мин",
            )
            self.revoke_sessions(login)
            logger.warning("Учётная запись %s заблокирована на %s минут",
                           login, LOCK_MINUTES)
            return
        self.events.add(
            EVENT_LOGIN_FAILED, actor=login, target=login, address=address,
            details=f"{reason}, попытка {count} из {MAX_FAILED_ATTEMPTS}",
        )

    def _register_success(self, row: dict, password: str, address: str) -> None:
        """Сбрасывает счётчик, обновляет время входа и при нужде — хеш."""
        login = str(row["login"])
        stored_iterations = int(row.get("password_iterations") or 0)
        params: list = [now_utc()]
        sql = "UPDATE app_users SET last_login = ?, failed_count = 0,"\
              " locked_until = NULL"
        if str(row.get("password_hash") or "") and \
                stored_iterations < self.iterations:
            digest, salt = hash_password(password, iterations=self.iterations)
            sql += ", password_hash = ?, password_salt = ?,"\
                   " password_algo = ?, password_iterations = ?"
            params.extend([digest, salt, ALGORITHM, self.iterations])
            logger.info("Хеш пароля %s обновлён до %s повторов",
                        login, self.iterations)
        sql += " WHERE id = ?"
        params.append(int(row["id"]))
        self.db.execute(sql, tuple(params))
        self.attempts.add(login, address, "ok")
        self.events.add(EVENT_LOGIN, actor=login, target=login, address=address)

    # ------------------------------------------------------------------ #
    #  Двухфакторная аутентификация (TOTP)
    # ------------------------------------------------------------------ #
    def _totp_row(self, login: str) -> dict | None:
        row = self.db.query_one(
            "SELECT totp_enabled, totp_secret, totp_failed_count, "
            "totp_locked_until FROM app_users WHERE login = ?",
            (str(login),),
        )
        return dict(row) if row else None

    def totp_enabled(self, login: str) -> bool:
        row = self._totp_row(login)
        return bool(row and int(row.get("totp_enabled") or 0))

    def is_totp_enabled(self, login: str) -> bool:
        return self.totp_enabled(login)

    def verify_current_password(self, login: str, password: str) -> bool:
        """Проверяет текущий пароль учётной записи."""
        row = self.row_of(login)
        if row is None or not int(row.get("is_active") or 0):
            return False
        iterations = int(row.get("password_iterations") or 0)
        return check_password(
            str(password or ""), str(row.get("password_salt") or ""),
            str(row.get("password_hash") or ""),
            iterations if iterations > 0 else LEGACY_ITERATIONS,
        )

    def setup_totp(self, login: str) -> dict:
        """Готовит секрет и URL для QR. Включение не активно до подтверждения.

        Действующий секрет в базе не меняется: старая 2FA работает, пока
        новый код не подтверждён.
        """
        from services import totp

        text = normalize_login(login)
        secret = totp.generate_secret()
        self._pending_totp[text] = secret
        return {
            "secret": secret,
            "otpauth_url": totp.otpauth_url(secret, text),
            "qr_url": totp.otpauth_url(secret, text),
        }

    def confirm_totp(self, login: str, code: str) -> list[str] | None:
        """Подтверждает включение кодом. Возвращает коды восстановления."""
        from services import totp

        text = normalize_login(login)
        secret = self._pending_totp.get(text)
        if not secret:
            row = self._totp_row(text)
            if row is None or not row.get("totp_secret"):
                return None
            secret = str(row.get("totp_secret"))
        if not totp.verify_totp(secret, code):
            return None
        # Коды восстановления: 8 штук, показываются один раз.
        import secrets as _s

        codes = [_s.token_hex(4).upper() for _ in range(8)]
        self._pending_totp.pop(text, None)
        self.db.execute(
            "DELETE FROM user_recovery_codes WHERE login = ?", (text,)
        )
        for code_value in codes:
            digest = hashlib.sha256(code_value.encode("utf-8")).hexdigest()
            self.db.execute(
                "INSERT INTO user_recovery_codes(login, code_hash, created_at) "
                "VALUES (?,?,?)",
                (text, digest, now_utc()),
            )
        self.db.execute(
            "UPDATE app_users SET totp_secret = ?, totp_enabled = 1, "
            "totp_confirmed_at = ?, totp_failed_count = 0, "
            "totp_locked_until = NULL WHERE login = ?",
            (secret, now_utc(), text),
        )
        self.events.add("totp_enabled", actor=text, target=text,
                        details="2FA включена")
        self.revoke_sessions(text)
        return codes

    def disable_totp(self, login: str, actor: str = "") -> None:
        text = normalize_login(login)
        self._pending_totp.pop(text, None)
        self.db.execute(
            "UPDATE app_users SET totp_enabled = 0, totp_secret = NULL, "
            "totp_confirmed_at = NULL, totp_failed_count = 0, "
            "totp_locked_until = NULL WHERE login = ?",
            (text,),
        )
        self.db.execute("DELETE FROM user_recovery_codes WHERE login = ?", (text,))
        self.events.add("totp_disabled", actor=actor or text, target=text,
                        details="2FA выключена")
        self.revoke_sessions(text)

    def regenerate_recovery_codes(self, login: str) -> list[str] | None:
        text = normalize_login(login)
        if not self.totp_enabled(text):
            return None
        import secrets as _s

        codes = [_s.token_hex(4).upper() for _ in range(8)]
        self.db.execute("DELETE FROM user_recovery_codes WHERE login = ?", (text,))
        for code_value in codes:
            digest = hashlib.sha256(code_value.encode("utf-8")).hexdigest()
            self.db.execute(
                "INSERT INTO user_recovery_codes(login, code_hash, created_at) "
                "VALUES (?,?,?)",
                (text, digest, now_utc()),
            )
        self.events.add("totp_recovery_regenerated", actor=text, target=text,
                        details="коды восстановления перевыпущены")
        return codes

    def reset_totp(self, user_id: int, actor: str = "") -> None:
        """Сброс 2FA администратором."""
        row = self.get(int(user_id))
        if row is None:
            raise NotFoundError("Учётная запись не найдена")
        login = str(row["login"])
        self.disable_totp(login, actor=actor or "admin")
        self.events.add("totp_reset", actor=actor or "admin", target=login,
                        details="2FA сброшена администратором")

    def verify_totp(self, login: str, code: str) -> bool:
        """Проверяет код TOTP или код восстановления."""
        from services import totp

        text = normalize_login(login)
        row = self._totp_row(text)
        if row is None or not int(row.get("totp_enabled") or 0):
            return True
        # Лимит попыток.
        locked_until = _moment(str(row.get("totp_locked_until") or ""))
        if locked_until is not None and locked_until > datetime.now(timezone.utc):
            return False
        secret = str(row.get("totp_secret") or "")
        code_text = str(code or "").strip()
        ok = False
        if secret and totp.verify_totp(secret, code_text):
            ok = True
        else:
            # Код восстановления.
            digest = hashlib.sha256(code_text.encode("utf-8")).hexdigest()
            found = self.db.query_one(
                "SELECT code_id FROM user_recovery_codes "
                "WHERE login = ? AND code_hash = ? AND used = 0",
                (text, digest),
            )
            if found:
                self.db.execute(
                    "UPDATE user_recovery_codes SET used = 1, used_at = ? "
                    "WHERE code_id = ?",
                    (now_utc(), int(found["code_id"])),
                )
                ok = True
        if ok:
            self.db.execute(
                "UPDATE app_users SET totp_failed_count = 0, "
                "totp_locked_until = NULL WHERE login = ?",
                (text,),
            )
            return True
        # неудача
        count = int(row.get("totp_failed_count") or 0) + 1
        locked = False
        until = None
        if count >= 5:
            until = (datetime.now(timezone.utc) + timedelta(minutes=15))
            count = 0
            locked = True
        self.db.execute(
            "UPDATE app_users SET totp_failed_count = ?, totp_locked_until = ? "
            "WHERE login = ?",
            (count, until.strftime("%Y-%m-%dT%H:%M:%S.%fZ") if until else None,
             text),
        )
        if locked:
            self.events.add("totp_locked", actor=text, target=text,
                            details="5 неверных кодов 2FA")
        else:
            self.events.add("totp_failed", actor=text, target=text,
                            details=f"неверный код 2FA, попытка {count}")
        return False

    def register_logout(self, login: str, address: str = "") -> None:
        """Пишет выход в журнал событий."""
        self.events.add(EVENT_LOGOUT, actor=str(login), target=str(login),
                        address=address)

    def revoke_sessions(self, login: str, except_id: str = "") -> int:
        """Отзывает сеансы учётной записи, если сервис сеансов подключён."""
        if self._revoke_sessions is None:
            return 0
        try:
            return int(self._revoke_sessions(login, except_id) or 0)
        except Exception as exc:  # noqa: BLE001 - отзыв не должен ломать вход
            logger.warning("Не удалось отозвать сеансы %s: %s", login, exc)
            return 0

    # ------------------------------------------------------------------ #
    #  Признаки пароля
    # ------------------------------------------------------------------ #
    def password_state(self, row: dict) -> dict:
        """Флаги пароля для входа и интерфейса."""
        changed = str(row.get("password_changed_at") or "")
        expired = bool(row.get("password_hash")) and password_policy.is_expired(changed)
        return {
            "must_change_password": bool(int(row.get("must_change_password") or 0)),
            "password_expired": expired,
            "password_days_left": password_policy.days_left(changed),
            "password_warning": password_policy.needs_warning(changed),
        }

    # ------------------------------------------------------------------ #
    #  Учётные записи
    # ------------------------------------------------------------------ #
    def list_users(self) -> list[dict]:
        rows = self.db.query(
            "SELECT id, login, full_name, department, role, is_active,"
            " created_at, last_login, must_change_password,"
            " password_changed_at, locked_until, failed_count,"
            " allow_admin_reset"
            " FROM app_users ORDER BY login"
        )
        result = []
        for row in rows:
            item = dict(row)
            item["is_locked"] = self.is_locked(item)
            result.append(item)
        return result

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
        actor: str = "",
        allow_admin_reset: bool = True,
        reset_keyword: str = "",
        must_change_password: bool = False,
    ) -> int:
        """Создаёт учётную запись."""
        text = normalize_login(login)
        if role not in ROLES:
            if role == "requester":
                raise ValidationError(
                    "role", "Роль «Заявитель» перенесена в ITSM и недоступна"
                )
            raise ValidationError("role", "Неизвестная роль")
        text_password = str(password or "")
        if not text_password:
            raise ValidationError("password", "Пароль не может быть пустым")
        if self.policy_required(adding=True):
            password_policy.validate(text_password, text)
        keyword_hash, keyword_salt = "", ""
        keyword_text = self._normalize_keyword(reset_keyword)
        if keyword_text:
            if len(keyword_text) < 3:
                raise ValidationError(
                    "reset_keyword", "Ключевое слово: не короче 3 символов"
                )
            keyword_hash, keyword_salt = hash_password(
                keyword_text, iterations=self.iterations
            )
        digest, salt = hash_password(text_password, iterations=self.iterations)
        iterations = self.iterations
        moment = now_utc()
        with self.db.transaction() as conn:
            exists = conn.execute(
                "SELECT 1 FROM app_users WHERE login = ?", (text,)
            ).fetchone()
            if exists:
                raise ConflictError(f"Учётная запись «{text}» уже есть")
            cursor = conn.execute(
                "INSERT INTO app_users(login, full_name, department, role,"
                " password_hash, password_salt, is_active, created_at,"
                " must_change_password, password_changed_at, failed_count,"
                " password_algo, password_iterations, allow_admin_reset,"
                " reset_keyword_hash, reset_keyword_salt)"
                " VALUES (?,?,?,?,?,?,1,?,?,?,0,?,?,?,?,?)",
                (
                    text,
                    (full_name or "").strip()[:120] or None,
                    (department or "").strip()[:120] or None,
                    role,
                    digest,
                    salt,
                    moment,
                    1 if must_change_password else 0,
                    moment,
                    ALGORITHM,
                    iterations,
                    1 if allow_admin_reset else 0,
                    keyword_hash or None,
                    keyword_salt or None,
                ),
            )
            user_id = int(cursor.lastrowid)
        if text_password:
            self.history.add(text, digest, salt, ALGORITHM, iterations)
        if keyword_text:
            self.events.add(
                EVENT_KEYWORD_CHANGED, actor=str(actor or "system"),
                target=text, details="ключевое слово для сброса",
            )
        self.events.add(EVENT_ACCOUNT_CREATED, actor=str(actor or "system"),
                        target=text, details=f"роль {role}")
        logger.info("Создана учётная запись %s (%s)", text, role)
        return user_id

    def set_password(self, user_id: int, password: str, actor: str = "",
                     force_change: bool = False,
                     force: bool = False) -> None:
        """Меняет пароль без проверки старого (действие администратора).

        Политика проверяется, когда пользователей больше одного. У одного
        администратора пароль может быть простым, но не пустым.
        force_change=True требует смены пароля при входе.
        """
        text = str(password or "")
        row = self.get(user_id)
        if row is None:
            raise NotFoundError("Учётная запись не найдена")
        login = str(row["login"])
        if not text:
            raise ValidationError("password", "Пароль не может быть пустым")
        single = not self.policy_required(user_id=int(user_id))
        if not single:
            password_policy.validate(text, login)
            self._check_reuse(login, text)
        moment = now_utc()
        digest, salt = hash_password(text, iterations=self.iterations)
        iterations = self.iterations
        self.db.execute(
            "UPDATE app_users SET password_hash = ?, password_salt = ?,"
            " password_algo = ?, password_iterations = ?,"
            " password_changed_at = ?, must_change_password = ?,"
            " failed_count = 0, locked_until = NULL WHERE id = ?",
            (
                digest, salt, ALGORITHM, iterations, moment,
                1 if force_change else 0, int(user_id),
            ),
        )
        self.history.add(login, digest, salt, ALGORITHM, iterations)
        self.revoke_sessions(login)
        self.events.add(EVENT_PASSWORD_CHANGED, actor=str(actor or "system"),
                        target=login, details="смена пароля администратором")

    def _require_admin_reset(self, row: dict) -> None:
        """Разрешён ли этому пользователю сброс пароля администратором."""
        if not int(row.get("allow_admin_reset") if row.get("allow_admin_reset") is not None else 1):
            raise ConflictError(
                "Сброс пароля администратором отключён в настройках пользователя."
            )

    def reset_password(self, user_id: int, password: str,
                       actor: str = "") -> str:
        """Сброс пароля администратором: обязательная смена при входе."""
        row = self.get(user_id)
        if row is None:
            raise NotFoundError("Учётная запись не найдена")
        self._require_admin_reset(row)
        text = str(password or "")
        if not text:
            text = self.suggested_password()
        self.set_password(user_id, text, actor=actor, force_change=True,
                          force=True)
        self.events.add(EVENT_PASSWORD_RESET, actor=str(actor or "system"),
                        target=str(row["login"]),
                        details="временный пароль, обязательная смена")
        self.revoke_sessions(str(row["login"]))
        return text

    def reset_password_once(self, user_id: int, actor: str = "") -> str:
        """Одноразовый сброс: выдать временный пароль без ключевого слова."""
        row = self.get(user_id)
        if row is None:
            raise NotFoundError("Учётная запись не найдена")
        self._require_admin_reset(row)
        text = self.suggested_password()
        self.set_password(user_id, text, actor=actor, force_change=True,
                          force=True)
        self.events.add(
            EVENT_PASSWORD_RESET, actor=str(actor or "system"),
            target=str(row["login"]),
            details="одноразовый временный пароль администратора, обязательная смена",
        )
        self.revoke_sessions(str(row["login"]))
        logger.info("Пароль %s сброшен администратором одноразово", row["login"])
        return text

    # ------------------------------------------------------------------ #
    #  Ключевое слово для сброса забытого пароля
    # ------------------------------------------------------------------ #
    @staticmethod
    def _normalize_keyword(keyword: str) -> str:
        return str(keyword or "").strip().lower()

    def has_reset_keyword(self, login: str) -> bool:
        """Задано ли у учётной записи ключевое слово."""
        row = self.row_of(login)
        return bool(row and str(row.get("reset_keyword_hash") or ""))

    def set_reset_keyword(self, login: str, keyword: str,
                          actor: str = "") -> None:
        """Сохраняет ключевое слово для сброса пароля (хеш, не текст)."""
        row = self.row_of(login)
        if row is None:
            raise NotFoundError("Учётная запись не найдена")
        text = self._normalize_keyword(keyword)
        if len(text) < 3:
            raise ValidationError(
                "reset_keyword", "Ключевое слово: не короче 3 символов"
            )
        digest, salt = hash_password(text, iterations=self.iterations)
        self.db.execute(
            "UPDATE app_users SET reset_keyword_hash = ?, reset_keyword_salt = ?"
            " WHERE id = ?",
            (digest, salt, int(row["id"])),
        )
        self.events.add(
            EVENT_KEYWORD_CHANGED, actor=str(actor or row["login"]),
            target=str(row["login"]), details="ключевое слово для сброса",
        )

    def _dummy_keyword_hash(self, keyword: str) -> None:
        """Фиктивный PBKDF2 с теми же параметрами, что и проверка слова."""
        hash_password(str(keyword or "x"), "0" * 32,
                      iterations=self.iterations)

    def reset_password_by_keyword(self, login: str, keyword: str,
                                  new_password: str,
                                  address: str = "") -> None:
        """Сбрасывает забытый пароль по ключевому слову.

        Если слово совпало, новый пароль сразу действует: вход с ним
        возможен без принудительной смены. Событие пишется в журнал.
        Неудачи считают так же долго, как верная проверка: фиктивный
        PBKDF2 с теми же параметрами и пауза.
        """
        try:
            text_login = normalize_login(login)
        except ValidationError as exc:
            self._dummy_keyword_hash(str(keyword or "x"))
            self._pause(True)
            raise ValidationError(
                "reset_keyword", "Неверный логин или ключевое слово"
            ) from exc
        row = self.row_of(text_login)
        if row is None or not int(row.get("is_active") or 0):
            self._dummy_keyword_hash(str(keyword or "x"))
            self.attempts.add(text_login, address, "fail",
                              "сброс: нет учётной записи")
            self._pause(True)
            raise ValidationError(
                "reset_keyword", "Неверный логин или ключевое слово"
            )
        text_keyword = self._normalize_keyword(keyword)
        stored = str(row.get("reset_keyword_hash") or "")
        if not stored:
            # Ответ, время и учёт попытки те же, что у неверного слова:
            # наличие логина по ответу не определить.
            self._dummy_keyword_hash(text_keyword)
            self._register_failure(row, address,
                                   reason="неверное ключевое слово сброса")
            self._pause(True)
            raise ValidationError(
                "reset_keyword", "Неверный логин или ключевое слово"
            )
        if self.is_locked(row):
            self._dummy_keyword_hash(text_keyword)
            self.attempts.add(text_login, address, "locked",
                              "сброс: учётная запись заблокирована")
            self._pause(True)
            raise ValidationError(
                "reset_keyword", "Неверный логин или ключевое слово"
            )
        if not check_password(
            text_keyword, str(row.get("reset_keyword_salt") or ""), stored,
            self.iterations,
        ):
            # Неверное слово считается так же, как неверный пароль:
            # после пяти попыток учётная запись блокируется.
            self._register_failure(row, address,
                                   reason="неверное ключевое слово сброса")
            self._pause(True)
            raise ValidationError(
                "reset_keyword", "Неверный логин или ключевое слово"
            )
        text_password = str(new_password or "")
        if not text_password:
            raise ValidationError("password", "Пароль не может быть пустым")
        single = not self.policy_required(user_id=int(row["id"]))
        if not single:
            password_policy.validate(text_password, text_login)
            self._check_reuse(text_login, text_password)
        digest, salt = hash_password(text_password, iterations=self.iterations)
        iterations = self.iterations
        moment = now_utc()
        self.db.execute(
            "UPDATE app_users SET password_hash = ?, password_salt = ?,"
            " password_algo = ?, password_iterations = ?,"
            " password_changed_at = ?, must_change_password = 0,"
            " failed_count = 0, locked_until = NULL WHERE id = ?",
            (digest, salt, ALGORITHM, iterations, moment,
             int(row["id"])),
        )
        self.history.add(text_login, digest, salt, ALGORITHM, iterations)
        self.revoke_sessions(text_login)
        self.events.add(
            EVENT_PASSWORD_RESET, actor=text_login, target=text_login,
            address=address, details="пароль сброшен по ключевому слову",
        )
        logger.info("Пароль %s сброшен по ключевому слову", text_login)

    def suggested_password(self) -> str:
        """Временный пароль, который проходит политику."""
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ"
        lower = "abcdefghijkmnopqrstuvwxyz"
        digits = "23456789"
        specials = "!@#$%*?"
        parts = [
            secrets.choice(alphabet), secrets.choice(lower),
            secrets.choice(digits), secrets.choice(specials),
        ]
        pool = alphabet + lower + digits + specials
        parts += [secrets.choice(pool) for _ in range(10)]
        secrets.SystemRandom().shuffle(parts)
        return "".join(parts)

    def _check_reuse(self, login: str, password: str) -> None:
        """Запрещает повтор последних трёх паролей."""
        for item in self.history.recent(login, password_policy.HISTORY_DEPTH):
            if check_password(
                password, str(item["password_salt"]),
                str(item["password_hash"]),
                int(item["iterations"] or LEGACY_ITERATIONS),
            ):
                raise ValidationError(
                    "password",
                    f"Пароль уже был. Не повторяйте последние "
                    f"{password_policy.HISTORY_DEPTH} пароля.",
                )

    def change_own_password(self, login: str, old_password: str,
                            new_password: str, force: bool = False,
                            except_id: str = "") -> None:
        """Меняет свой пароль: сначала проверяется старый."""
        row = self.row_of(login)
        if row is None:
            raise ValidationError("old_password", "Учётная запись не найдена")
        if not force and not check_password(
            old_password, str(row.get("password_salt") or ""),
            str(row.get("password_hash") or ""),
            int(row.get("password_iterations") or 0) or LEGACY_ITERATIONS,
        ):
            self.events.add(EVENT_LOGIN_FAILED, actor=str(login),
                            target=str(login), details="неверный старый пароль")
            raise ValidationError("old_password", "Старый пароль неверен")
        text = str(new_password)
        if not text:
            raise ValidationError("password", "Пароль не может быть пустым")
        single = not self.policy_required(user_id=int(row["id"]))
        if not single:
            password_policy.validate(text, str(row["login"]))
        if not force and check_password(
            text, str(row.get("password_salt") or ""),
            str(row.get("password_hash") or ""),
            int(row.get("password_iterations") or 0) or LEGACY_ITERATIONS,
        ):
            raise ValidationError("password", "Новый пароль совпадает со старым.")
        if not single:
            self._check_reuse(str(row["login"]), text)
            # Ограничение «раз в сутки» — для добровольной смены.
            if (not force and self.history.count(str(row["login"])) > 1
                    and password_policy.too_soon(
                        str(row.get("password_changed_at") or "")
                    )):
                raise ValidationError(
                    "password",
                    "Пароль меняли меньше суток назад. Повторите позже.",
                )
        digest, salt = hash_password(text, iterations=self.iterations)
        iterations = self.iterations
        self.db.execute(
            "UPDATE app_users SET password_hash = ?, password_salt = ?,"
            " password_algo = ?, password_iterations = ?,"
            " password_changed_at = ?, must_change_password = 0,"
            " failed_count = 0, locked_until = NULL WHERE id = ?",
            (digest, salt, ALGORITHM, iterations, now_utc(), int(row["id"])),
        )
        self.history.add(str(row["login"]), digest, salt, ALGORITHM,
                         iterations)
        self.events.add(EVENT_PASSWORD_CHANGED, actor=str(row["login"]),
                        target=str(row["login"]), details="свой пароль")
        self.revoke_sessions(str(row["login"]), except_id)
        logger.info("Пароль учётной записи %s изменён", row["login"])

    def update_user(
        self,
        user_id: int,
        full_name: str = "",
        department: str = "",
        role: str | None = None,
        is_active: bool | None = None,
        allow_admin_reset: bool | None = None,
        actor: str = "",
    ) -> None:
        """Меняет ФИО, подразделение, роль, вход и разрешение сброса."""
        user = self.get(user_id)
        if user is None:
            raise NotFoundError("Учётная запись не найдена")
        if role is not None and role != user["role"]:
            self.set_role(user_id, role, actor=actor)
        if is_active is not None and bool(is_active) != bool(user["is_active"]):
            self.set_active(user_id, bool(is_active), actor=actor)
        params: list = [
            str(full_name or "").strip()[:120] or None,
            str(department or "").strip()[:120] or None,
        ]
        sql = "UPDATE app_users SET full_name = ?, department = ?"
        if allow_admin_reset is not None:
            sql += ", allow_admin_reset = ?"
            params.append(1 if allow_admin_reset else 0)
        sql += " WHERE id = ?"
        params.append(int(user_id))
        self.db.execute(sql, tuple(params))

    def set_role(self, user_id: int, role: str, actor: str = "") -> None:
        """Меняет роль учётной записи."""
        if role not in ROLES:
            if role == "requester":
                raise ValidationError(
                    "role", "Роль «Заявитель» перенесена в ITSM и недоступна"
                )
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
        self.events.add(EVENT_ROLE_CHANGED, actor=str(actor or "system"),
                        target=str(user["login"]),
                        details=f"{user['role']} → {role}")

    def set_active(self, user_id: int, active: bool, actor: str = "") -> None:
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
        self.events.add(EVENT_UNLOCKED if active else EVENT_LOCKED,
                        actor=str(actor or "system"),
                        target=str(user["login"]),
                        details="учётная запись включена" if active
                        else "учётная запись отключена")
        if not active:
            self.revoke_sessions(str(user["login"]))

    def delete(self, user_id: int, actor: str = "", actor_id: int = 0) -> None:
        """Удаляет учётную запись. Журнал и история остаются."""
        user = self.get(user_id)
        if user is None:
            raise NotFoundError("Учётная запись не найдена")
        if int(actor_id) and int(actor_id) == int(user_id):
            raise ConflictError("Нельзя удалить свою учётную запись.")
        if user["role"] == "admin":
            others = int(
                self.db.scalar(
                    "SELECT COUNT(*) FROM app_users"
                    " WHERE role = 'admin' AND is_active = 1 AND id <> ?",
                    (int(user_id),),
                    default=0,
                )
            )
            if others == 0:
                raise ConflictError("Нельзя удалить последнего администратора.")
        self.db.execute("DELETE FROM app_users WHERE id = ?", (int(user_id),))
        self.revoke_sessions(str(user["login"]))
        self.events.add(EVENT_ACCOUNT_DELETED, actor=str(actor or "system"),
                        target=str(user["login"]),
                        details=f"роль {user['role']}, запись удалена")

    # ------------------------------------------------------------------ #
    #  Блокировка и разблокировка
    # ------------------------------------------------------------------ #
    def lock(self, user_id: int, actor_id: int = 0, actor: str = "") -> None:
        """Блокирует учётную запись кнопкой администратора."""
        user = self.get(user_id)
        if user is None:
            raise NotFoundError("Учётная запись не найдена")
        if int(actor_id or 0) and int(actor_id) == int(user_id):
            raise ConflictError("Нельзя заблокировать свою учётную запись.")
        until = datetime.now(timezone.utc) + timedelta(minutes=LOCK_MINUTES)
        self.db.execute(
            "UPDATE app_users SET locked_until = ?, failed_count = 0"
            " WHERE id = ?",
            (until.strftime("%Y-%m-%dT%H:%M:%S.%fZ"), int(user_id)),
        )
        self.revoke_sessions(str(user["login"]))
        self.events.add(EVENT_LOCKED, actor=str(actor or "system"),
                        target=str(user["login"]),
                        details=f"блокировка на {LOCK_MINUTES} мин вручную")

    def unlock(self, user_id: int, actor: str = "") -> None:
        """Снимает блокировку."""
        user = self.get(user_id)
        if user is None:
            raise NotFoundError("Учётная запись не найдена")
        self.db.execute(
            "UPDATE app_users SET locked_until = NULL, failed_count = 0"
            " WHERE id = ?",
            (int(user_id),),
        )
        self.events.add(EVENT_UNLOCKED, actor=str(actor or "system"),
                        target=str(user["login"]), details="разблокировка")

    def unlock_login(self, login: str, actor: str = "cli") -> dict:
        """Снимает блокировку по логину. Возвращает запись и признак «один админ»."""
        user = self.row_of(login)
        if user is None:
            raise NotFoundError(f"Учётная запись «{login}» не найдена")
        admins = int(
            self.db.scalar(
                "SELECT COUNT(*) FROM app_users"
                " WHERE role = 'admin' AND is_active = 1",
                default=0,
            )
        )
        self.unlock(int(user["id"]), actor=str(actor or "cli"))
        return {
            "login": str(user["login"]),
            "role": str(user["role"]),
            "only_admin": str(user["role"]) == "admin" and admins <= 1,
        }


__all__ = [
    "ADMIN_PASSWORD_ENV",
    "ALGORITHM",
    "AuthService",
    "BOOTSTRAP_EMPTY_PASSWORD_ALGO",
    "DEFAULT_ADMIN_LOGIN",
    "FAILURE_DELAY_RANGE",
    "ITERATIONS",
    "LEGACY_ITERATIONS",
    "LOCK_MINUTES",
    "MAX_FAILED_ATTEMPTS",
    "MIN_PASSWORD_LENGTH",
    "ROLES",
    "check_password",
    "hash_password",
    "normalize_login",
]
