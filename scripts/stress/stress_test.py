"""Стресс-тест CMDB на копии базы.

Рабочая база не открывается на запись: файл копируется во временную
папку, и все действия идут только с копией. Проверяются:
  * веб-версия на временном HTTPS-порту (вход, списки, поиск, карточки,
    создание и правка, вложения, конкурентная правка, неудачные входы
    и сбросы, длинные строки и битые данные);
  * сервисы без Qt (массовое создание, поиск, выгрузка, копия и
    восстановление, параллельные записи).

Запуск из каталога CMDB:
    .venv/Scripts/python.exe scripts/stress/stress_test.py
    .venv/Scripts/python.exe scripts/stress/stress_test.py --quick
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402

from db.attrs import ensure_attribute_layer  # noqa: E402
from db.connection import Database, ensure_database  # noqa: E402
from services import AppServices  # noqa: E402
from services.auth_service import AuthService  # noqa: E402
from services.backup_service import BackupService, sha256_of  # noqa: E402
from utils.demo import seed_demo  # noqa: E402
from utils.export import export_csv, export_excel  # noqa: E402
from utils.fields import FIELDS  # noqa: E402

PASSWORD = "Stress-" + secrets.token_urlsafe(12) + "!aA1"
NEW_PASSWORD = "Stress2-" + secrets.token_urlsafe(12) + "!aA1"
RESET_KEYWORD = "rk" + secrets.token_hex(4)
WRONG_PASSWORD = "Wrong-" + secrets.token_urlsafe(8) + "!aA1"
SECRET = secrets.token_urlsafe(32)
CSRF_RE = re.compile(r"name='csrf_token' value='([^']+)'")
TAG = secrets.token_hex(3)


class Report:
    """Собирает измерения по разделам."""

    def __init__(self) -> None:
        self.sections: dict[str, list[dict]] = {}
        self.notes: list[str] = []
        self.started = time.perf_counter()

    def add(self, section: str, name: str, elapsed: float,
            ok: bool, status: int | str = "", detail: str = "") -> None:
        self.sections.setdefault(section, []).append({
            "name": name,
            "elapsed": float(elapsed),
            "ok": bool(ok),
            "status": str(status),
            "detail": str(detail)[:300],
        })

    def note(self, text: str) -> None:
        self.notes.append(text)

    @staticmethod
    def _percentile(values: list[float], pct: float) -> float:
        if not values:
            return 0.0
        ordered = sorted(values)
        index = min(len(ordered) - 1, max(0, int(round(pct * (len(ordered) - 1)))))
        return ordered[index]

    def summary(self) -> dict:
        result = {}
        for section, items in self.sections.items():
            times = [item["elapsed"] for item in items]
            errors = [item for item in items if not item["ok"]]
            statuses: dict[str, int] = {}
            for item in items:
                statuses[item["status"]] = statuses.get(item["status"], 0) + 1
            result[section] = {
                "requests": len(items),
                "ok": len(items) - len(errors),
                "errors": len(errors),
                "p50_ms": round(self._percentile(times, 0.50) * 1000, 1),
                "p95_ms": round(self._percentile(times, 0.95) * 1000, 1),
                "max_ms": round(max(times, default=0) * 1000, 1),
                "statuses": statuses,
                "error_samples": [
                    {"name": item["name"], "status": item["status"],
                     "detail": item["detail"]}
                    for item in errors[:12]
                ],
            }
        return result

    def render(self) -> str:
        lines = ["# Отчёт стресс-теста CMDB", ""]
        lines.append(
            f"Время выполнения: {time.perf_counter() - self.started:.1f} с"
        )
        if self.notes:
            lines.append("")
            lines.extend(f"* {note}" for note in self.notes)
        lines.append("")
        summary = self.summary()
        lines.append("| Раздел | Запросов | OK | Ошибок | p50, мс | p95, мс | max, мс | Статусы |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---|")
        for section, data in summary.items():
            lines.append(
                f"| {section} | {data['requests']} | {data['ok']} | "
                f"{data['errors']} | {data['p50_ms']} | {data['p95_ms']} | "
                f"{data['max_ms']} | {json.dumps(data['statuses'], ensure_ascii=False)} |"
            )
        lines.append("")
        for section, data in summary.items():
            if data["error_samples"]:
                lines.append(f"## Ошибки: {section}")
                for item in data["error_samples"]:
                    lines.append(
                        f"* {item['name']} — статус {item['status']}: {item['detail']}"
                    )
                lines.append("")
        return "\n".join(lines)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def make_certificate(cert_path: Path, key_path: Path) -> None:
    """Самоподписанный сертификат для 127.0.0.1 и localhost."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    import datetime as dt

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=2))
        .add_extension(
            x509.SubjectAlternativeName([
                x509.DNSName("localhost"),
                x509.IPAddress(__import__("ipaddress").ip_address("127.0.0.1")),
            ]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))


def copy_database(source: Path, target_dir: Path) -> Path:
    """Копирует файл базы и его WAL/SHM во временную папку."""
    source = Path(source).resolve()
    target_dir = Path(target_dir).resolve()
    if source.parent == target_dir:
        raise RuntimeError("Копия не должна лежать в папке рабочей базы")
    target = target_dir / "cmdb.db"
    shutil.copy2(source, target)
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(source) + suffix)
        if sidecar.exists():
            shutil.copy2(sidecar, Path(str(target) + suffix))
    attachments = source.parent / "attachments"
    if attachments.is_dir():
        shutil.copytree(attachments, target_dir / "attachments")
    return target


def prepare_data(db_path: Path, args) -> dict:
    """Миграция копии, демо-данные и учётные записи для теста."""
    ensure_database(db_path)
    database = Database(db_path, timeout=30.0, busy_timeout_ms=30_000, retries=5)
    try:
        stats_before = database.stats()
        if not int(stats_before.get("workplaces") or 0):
            seed_demo(database, f"stress-{TAG}", args.seed_records)
        ensure_attribute_layer(database.connection())
        auth = AuthService(database, iterations=args.iterations)
        users: list[dict] = []
        roles = (
            [("editor", f"st_e{i:02d}_{TAG}") for i in range(1, args.editors + 1)]
            + [("viewer", f"st_v{i:02d}_{TAG}") for i in range(1, args.viewers + 1)]
            + [("admin", f"st_a{i:02d}_{TAG}") for i in range(1, args.admins + 1)]
        )
        for role, login in roles:
            auth.add(login, PASSWORD, role, full_name=f"Тест {login}",
                     actor="stress")
            users.append({"login": login, "password": PASSWORD, "role": role})

        lock_users = []
        for index in range(1, args.lock_users + 1):
            login = f"st_lock{index:02d}_{TAG}"
            auth.add(login, PASSWORD, "editor", actor="stress")
            lock_users.append(login)

        lock_keyword_login = f"st_lockkw_{TAG}"
        auth.add(lock_keyword_login, PASSWORD, "editor",
                 reset_keyword="goodword", actor="stress")
        reset_users = []
        for index in range(1, args.reset_users + 1):
            login = f"st_reset{index:02d}_{TAG}"
            auth.add(login, PASSWORD, "editor",
                     reset_keyword=RESET_KEYWORD, actor="stress")
            reset_users.append(login)

        base_keys = []
        services = AppServices(database, user="stress", role="admin")
        for index in range(1, 4):
            key = f"ST-BASE-{TAG}-{index:02d}".upper()
            services.computers.create({
                "inventory_no": key, "model": "Base Stress",
                "status": "active", "comment": "базовая запись стресс-теста",
            }, "stress")
            base_keys.append(key)
        stats = database.stats()
        return {
            "users": users,
            "lock_users": lock_users,
            "lock_keyword_login": lock_keyword_login,
            "reset_users": reset_users,
            "base_keys": base_keys,
            "stats": stats,
        }
    finally:
        database.close()


def new_client(base_url: str) -> httpx.Client:
    """Клиент стресс-теста: TLS проверяется по своему сертификату."""
    cafile = os.environ.get("CMDB_STRESS_CAFILE", "")
    return httpx.Client(base_url=base_url, verify=cafile or True,
                        timeout=120.0, follow_redirects=False)


def login_client(base_url: str, login: str, password: str) -> httpx.Client:
    client = new_client(base_url)
    response = client.post("/login", data={"login": login, "password": password})
    if response.status_code != 303:
        raise RuntimeError(
            f"Вход {login}: статус {response.status_code} {response.text[:200]}"
        )
    return client


def csrf_token(client: httpx.Client) -> str:
    for path in ("/password", "/search"):
        response = client.get(path)
        match = CSRF_RE.search(response.text)
        if match:
            return match.group(1)
    raise RuntimeError("В ответе нет csrf_token")


def child_env() -> dict:
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    return env


def wait_server(base_url: str, proc: subprocess.Popen, log_path: Path) -> None:
    deadline = time.time() + 40
    client = new_client(base_url)
    try:
        while time.time() < deadline:
            if proc.poll() is not None:
                log = log_path.read_text(encoding="utf-8", errors="replace")
                raise RuntimeError(f"Сервер остановился: {log[-2000:]}")
            try:
                response = client.get("/health")
                if response.status_code == 200:
                    return
            except Exception:  # noqa: BLE001
                time.sleep(0.25)
        log = log_path.read_text(encoding="utf-8", errors="replace")
        raise RuntimeError(f"Сервер не поднялся: {log[-2000:]}")
    finally:
        client.close()


def logged_request(report: Report, section: str, name: str, fn,
                   expect: set[int]) -> httpx.Response | None:
    started = time.perf_counter()
    try:
        response = fn()
    except Exception as exc:  # noqa: BLE001
        report.add(section, name, time.perf_counter() - started, False,
                   "exception", repr(exc))
        return None
    elapsed = time.perf_counter() - started
    ok = response.status_code in expect
    detail = ""
    if not ok:
        detail = response.text[:200].replace("\n", " ")
    report.add(section, name, elapsed, ok, response.status_code, detail)
    return response


def web_mixed_workload(report: Report, base_url: str, users: list[dict],
                       db_path: Path, tag: str, base_keys: list[str]) -> dict:
    """Одновременная работа разных пользователей в вебе."""
    created: list[str] = []
    errors: list[str] = []
    barrier = threading.Barrier(len(users))

    def worker(index: int, user: dict) -> None:
        client = new_client(base_url)
        try:
            login = logged_request(
                report, "web: вход", f"login {user['login']}",
                lambda: client.post("/login", data={
                    "login": user["login"], "password": user["password"],
                }),
                {303},
            )
            if login is None:
                return
            barrier.wait(timeout=60)
            logged_request(
                report, "web: поиск", f"search {user['login']}",
                lambda: client.get("/search", params={"q": "INV-PC"}),
                {200},
            )
            logged_request(
                report, "web: длинные списки", f"list {user['login']}",
                lambda: client.get("/entity/computers"),
                {200},
            )
            key = base_keys[index % len(base_keys)]
            logged_request(
                report, "web: карточки", f"card {user['login']} {key}",
                lambda: client.get(f"/entity/computers/{key}"),
                {200},
            )
            token = csrf_token(client)
            new_key = f"ST-{tag}-{index:02d}"
            data = {
                "inventory_no": new_key, "model": "Dell OptiPlex 7010",
                "status": "active", "csrf_token": token,
            }
            if user["role"] == "viewer":
                logged_request(
                    report, "web: запрет записи", f"viewer create {user['login']}",
                    lambda: client.post("/entity/computers", data=data),
                    {403},
                )
                logged_request(
                    report, "web: запрет записи", f"viewer update {user['login']}",
                    lambda: client.post(
                        "/entity/computers/INV-PC-0002",
                        data={"model": "HP", "status": "active",
                              "csrf_token": token},
                    ),
                    {403},
                )
                return
            response = logged_request(
                report, "web: создание записей", f"create {new_key}",
                lambda: client.post("/entity/computers", data=data),
                {303},
            )
            if response is not None and response.status_code == 303:
                created.append(new_key)
            logged_request(
                report, "web: правка записей", f"update {new_key}",
                lambda: client.post(
                    f"/entity/computers/{new_key}",
                    data={"model": "HP ProDesk 400 G7", "status": "active",
                          "csrf_token": token},
                ),
                {303},
            )
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{user['login']}: {exc!r}")
        finally:
            client.close()

    with ThreadPoolExecutor(max_workers=len(users)) as pool:
        futures = [pool.submit(worker, index, user)
                   for index, user in enumerate(users)]
        for future in as_completed(futures):
            future.result()
    for item in errors:
        report.note(f"Исключение в web: {item}")
    return {"created": created}


def web_long_lists(report: Report, base_url: str, users: list[dict],
                   db_path: Path) -> None:
    """Параллельные запросы больших списков."""
    viewers = [user for user in users if user["role"] == "admin"][:8]
    clients = []
    try:
        for user in viewers:
            client = login_client(base_url, user["login"], user["password"])
            clients.append((user, client))
        barrier = threading.Barrier(len(clients))

        def worker(user: dict, client: httpx.Client) -> None:
            barrier.wait(timeout=60)
            for entity in ("computers", "monitors", "users", "workplaces"):
                logged_request(
                    report, "web: длинные списки",
                    f"list {entity} {user['login']}",
                    lambda entity=entity: client.get(f"/entity/{entity}"),
                    {200},
                )

        with ThreadPoolExecutor(max_workers=len(clients)) as pool:
            futures = [pool.submit(worker, user, client)
                       for user, client in clients]
            for future in as_completed(futures):
                future.result()
    finally:
        for _user, client in clients:
            client.close()


def web_attachments(report: Report, base_url: str, users: list[dict],
                    workdir: Path, db_path: Path, large_mb: int,
                    base_keys: list[str]) -> None:
    """Большие вложения: два одновременных файла и отказ при превышении."""
    editors = [user for user in users if user["role"] == "editor"][:2]
    if not editors:
        report.note("Нет редакторов для теста вложений")
        return
    size = max(1, int(large_mb)) * 1024 * 1024
    large_path = workdir / "big.pdf"
    with large_path.open("wb") as handle:
        handle.write(b"%PDF-1.4\n")
        chunk = b"0" * (1024 * 1024)
        remaining = size - 9
        while remaining > 0:
            piece = chunk[:min(len(chunk), remaining)]
            handle.write(piece)
            remaining -= len(piece)
    over_path = workdir / "over.pdf"
    with over_path.open("wb") as handle:
        handle.write(b"%PDF-1.4\n")
        chunk = b"0" * (1024 * 1024)
        remaining = 51 * 1024 * 1024 - 9
        while remaining > 0:
            piece = chunk[:min(len(chunk), remaining)]
            handle.write(piece)
            remaining -= len(piece)

    target_key = base_keys[0]
    clients = []
    for user in editors:
        clients.append((user, login_client(base_url, user["login"],
                                           user["password"])))
    barrier = threading.Barrier(len(clients))

    def upload(user: dict, client: httpx.Client, path: Path, filename: str,
               caption: str, section: str, expect: set[int]) -> None:
        token = csrf_token(client)
        barrier.wait(timeout=60)

        def send():
            with path.open("rb") as handle:
                return client.post(
                    f"/entity/computers/{target_key}/attach",
                    data={"caption": caption, "csrf_token": token},
                    files={"file": (filename, handle, "application/pdf")},
                )

        logged_request(report, section, f"upload {filename} {user['login']}",
                       send, expect)

    try:
        with ThreadPoolExecutor(max_workers=len(clients)) as pool:
            futures = [
                pool.submit(upload, user, client, large_path, "big.pdf",
                            "большой вложение", "web: вложения", {303})
                for user, client in clients
            ]
            for future in as_completed(futures):
                future.result()
        # Файл больше 50 МБ: форма отвечает 303, но запись не создаётся.
        user, client = clients[0]
        token = csrf_token(client)
        with over_path.open("rb") as handle:
            response = client.post(
                f"/entity/computers/{target_key}/attach",
                data={"caption": "слишком большой", "csrf_token": token},
                files={"file": ("over.pdf", handle, "application/pdf")},
            )
        report.add("web: вложения", "upload over 51 MB", 0.0,
                   response.status_code == 303, response.status_code,
                   "" if response.status_code == 303 else response.text[:200])
        database = Database(db_path, timeout=30.0, busy_timeout_ms=30_000)
        try:
            rows = database.query(
                "SELECT attachment_id, size, created_by FROM attachments"
                " WHERE entity = 'computers' AND entity_key = ?"
                " ORDER BY attachment_id DESC",
                (target_key.upper(),),
            )
            oversized = [dict(row) for row in rows if int(row["size"]) > 50 * 1024 * 1024]
            report.note(
                f"Вложений у {target_key}: {len(rows)}; "
                f"из них >50 МБ: {len(oversized)}"
            )
            report.add("web: вложения", "большие вложения сохранены", 0.0,
                       len([row for row in rows if int(row["size"]) == size]) >= 2,
                       len(rows), f"ожидалось 2 файла по {size} байт")
            if rows:
                attachment_id = int(rows[0]["attachment_id"])
                logged_request(
                    report, "web: вложения", "download big.pdf",
                    lambda: client.get(f"/attachment/{attachment_id}"),
                    {200},
                )
            if oversized:
                report.add("web: вложения", "oversized rejected", 0.0,
                           False, "oversized", "файл >50 МБ сохранён")
        finally:
            database.close()
    finally:
        for _user, client in clients:
            client.close()
        for path in (large_path, over_path):
            try:
                path.unlink()
            except OSError:
                pass


def web_concurrent_edit(report: Report, base_url: str, users: list[dict],
                        db_path: Path, base_keys: list[str]) -> None:
    """Два пользователя одновременно правят одну карточку с одной версией."""
    editors = [user for user in users if user["role"] == "editor"][:2]
    if len(editors) < 2:
        report.note("Мало редакторов для конкурентной правки")
        return
    target_key = base_keys[1]
    db = Database(db_path, timeout=30.0, busy_timeout_ms=30_000)
    try:
        row = db.query_one(
            "SELECT * FROM computers WHERE inventory_no = ? AND valid_to IS NULL",
            (target_key,),
        )
        if row is None:
            report.note(f"Нет {target_key} для конкурентной правки")
            return
        record = dict(row)
    finally:
        db.close()
    version = str(record.get("valid_from") or "")
    base_data = {}
    for field in FIELDS["computers"]:
        if field.name == "inventory_no":
            continue
        value = record.get(field.name)
        base_data[field.name] = "" if value is None else str(value)
    clients = [
        (editors[0], login_client(base_url, editors[0]["login"],
                                  editors[0]["password"]), "Dell-Concurrent-A"),
        (editors[1], login_client(base_url, editors[1]["login"],
                                  editors[1]["password"]), "HP-Concurrent-B"),
    ]
    tokens = [csrf_token(client) for _u, client, _m in clients]
    barrier = threading.Barrier(2)

    def update(index: int) -> httpx.Response:
        user, client, model = clients[index]
        data = dict(base_data)
        data.update({
            "model": model, "status": "active", "version": version,
            "csrf_token": tokens[index],
        })
        barrier.wait(timeout=60)
        return client.post(f"/entity/computers/{target_key}", data=data)

    results: list[tuple[int, int]] = []
    started = time.perf_counter()
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(update, index) for index in range(2)]
            for index, future in enumerate(futures):
                response = future.result()
                results.append((index, response.status_code))
                report.add(
                    "web: конкурентная правка",
                    f"edit {clients[index][0]['login']}",
                    time.perf_counter() - started,
                    response.status_code in (303, 409),
                    response.status_code,
                    response.text[:200] if response.status_code not in (303, 409) else "",
                )
    finally:
        for _user, client, _model in clients:
            client.close()
    codes = sorted(code for _index, code in results)
    ok = codes == [303, 409]
    report.add("web: конкурентная правка", "ровно один 303 и один 409",
               time.perf_counter() - started, ok, codes, "" if ok else f"коды {codes}")
    db = Database(db_path, timeout=30.0, busy_timeout_ms=30_000)
    try:
        current = db.query_one(
            "SELECT model FROM computers WHERE inventory_no = ? AND valid_to IS NULL",
            (target_key,),
        )
        model = str(current["model"]) if current else ""
        report.add("web: конкурентная правка", "победитель сохранён",
                   time.perf_counter() - started,
                   model in ("Dell-Concurrent-A", "HP-Concurrent-B"),
                   model, model)
    finally:
        db.close()


def web_failed_logins(report: Report, base_url: str, lock_users: list[str],
                      db_path: Path, iterations: int) -> None:
    """Много одновременных неудачных входов: блокировка после пяти."""
    attempts = []
    for login in lock_users:
        for _ in range(10):
            attempts.append(login)

    def worker(login: str) -> None:
        client = new_client(base_url)
        try:
            def send():
                return client.post("/login", data={
                    "login": login, "password": WRONG_PASSWORD,
                })
            logged_request(report, "web: неудачные входы",
                           f"bad login {login}", send, {401})
        finally:
            client.close()

    with ThreadPoolExecutor(max_workers=20) as pool:
        futures = [pool.submit(worker, login) for login in attempts]
        for future in as_completed(futures):
            future.result()
    database = Database(db_path, timeout=30.0, busy_timeout_ms=30_000)
    auth = AuthService(database, iterations=iterations)
    try:
        for login in lock_users:
            row = auth.row_of(login)
            locked = bool(row and auth.is_locked(row))
            report.add("web: неудачные входы", f"блокировка {login}", 0.0,
                       locked, "locked" if locked else "not locked")
    finally:
        database.close()


def web_password_resets(report: Report, base_url: str,
                        lock_keyword_login: str, reset_users: list[str],
                        db_path: Path, iterations: int) -> None:
    """Одновременные сбросы по ключевому слову: неверные и верные."""
    # Неверное слово: ответ одинаковый, после пяти попыток блокировка.
    clients = [new_client(base_url) for _ in range(10)]
    barrier = threading.Barrier(len(clients))
    messages: list[str] = []

    def wrong_reset(index: int, client: httpx.Client) -> None:
        barrier.wait(timeout=60)

        def send():
            return client.post("/forgot-password", data={
                "login": lock_keyword_login, "keyword": "wrong-word",
                "new_password": NEW_PASSWORD, "repeat_password": NEW_PASSWORD,
            })

        response = logged_request(report, "web: неудачные сбросы",
                                  f"wrong keyword {index}", send, {400})
        if response is not None:
            messages.append(response.text)

    with ThreadPoolExecutor(max_workers=len(clients)) as pool:
        futures = [pool.submit(wrong_reset, index, client)
                   for index, client in enumerate(clients)]
        for future in as_completed(futures):
            future.result()
    for client in clients:
        client.close()
    generic = "Неверный логин или ключевое слово"
    same = bool(messages) and all(generic in text for text in messages)
    leaks = any("Ключевое слово не задано" in text for text in messages)
    report.add("web: неудачные сбросы", "одинаковый ответ", 0.0,
               same and not leaks, "same" if same else "different",
               "" if same and not leaks else "тексты ответов отличаются")
    database = Database(db_path, timeout=30.0, busy_timeout_ms=30_000)
    auth = AuthService(database, iterations=iterations)
    try:
        row = auth.row_of(lock_keyword_login)
        locked = bool(row and auth.is_locked(row))
        report.add("web: неудачные сбросы", "блокировка после 5 попыток",
                   0.0, locked, "locked" if locked else "not locked")
    finally:
        database.close()

    # Верный сброс разных учётных записей одновременно.
    reset_clients = []
    for login in reset_users:
        client = login_client(base_url, login, PASSWORD)
        reset_clients.append((login, client))
    # У первой учётной записи откроем сеанс и проверим его отзыв после сброса.
    old_session_login, old_session = reset_clients[0]
    barrier = threading.Barrier(len(reset_clients))

    def good_reset(login: str, client: httpx.Client) -> None:
        no_session = new_client(base_url)
        try:
            barrier.wait(timeout=60)
            logged_request(
                report, "web: успешные сбросы", f"reset {login}",
                lambda: no_session.post("/forgot-password", data={
                    "login": login, "keyword": RESET_KEYWORD,
                    "new_password": NEW_PASSWORD, "repeat_password": NEW_PASSWORD,
                }),
                {200},
            )
        finally:
            no_session.close()

    with ThreadPoolExecutor(max_workers=len(reset_clients)) as pool:
        futures = [pool.submit(good_reset, login, client)
                   for login, client in reset_clients]
        for future in as_completed(futures):
            future.result()
    logged_request(
        report, "web: успешные сбросы", "старый сеанс отозван",
        lambda: old_session.get("/search"), {303},
    )
    database = Database(db_path, timeout=30.0, busy_timeout_ms=30_000)
    auth = AuthService(database, iterations=iterations)
    try:
        for login in reset_users:
            new_ok = auth.authenticate(login, NEW_PASSWORD) is not None
            old_bad = auth.authenticate(login, PASSWORD) is None
            report.add("web: успешные сбросы", f"пароль {login}", 0.0,
                       new_ok and old_bad, "ok" if new_ok and old_bad else "bad")
    finally:
        database.close()
    for _login, client in reset_clients:
        client.close()


def web_malformed_input(report: Report, base_url: str, users: list[dict],
                        tag: str, base_keys: list[str]) -> None:
    """Длинные строки, разметка и битые данные в полях и поиске."""
    editors = [user for user in users if user["role"] == "editor"]
    if not editors:
        return
    token_client = login_client(base_url, editors[0]["login"],
                                editors[0]["password"])
    token = csrf_token(token_client)
    token_client.close()
    target_key = base_keys[2]
    cases = [
        ("model 5000", {"model": "A" * 5000, "status": "active"}),
        ("comment script", {"model": "Test", "status": "active",
                            "comment": "<script>alert(1)</script>" * 80}),
        ("ram huge", {"model": "Test", "status": "active",
                      "ram_gb": "9" * 100}),
        ("ip bad", {"model": "Test", "status": "active",
                    "ip": "999.999.999.999"}),
        ("date bad", {"model": "Test", "status": "active",
                      "manufacture_date": "32.13.2026"}),
        ("null byte", {"model": "Test\x00Model", "status": "active"}),
        ("very long name", {"model": "Test", "status": "active",
                            "name": "N" * 10000}),
    ]

    def run_case(index: int, name: str, payload: dict) -> None:
        client = login_client(base_url, editors[index % len(editors)]["login"],
                              editors[index % len(editors)]["password"])
        try:
            token_local = csrf_token(client)
            data = dict(payload)
            data["csrf_token"] = token_local
            response = logged_request(
                report, "web: битые данные", name,
                lambda: client.post(
                    f"/entity/computers/{target_key}", data=data,
                ),
                {303, 400},
            )
            if response is not None:
                ok = response.status_code < 500
                report.add("web: битые данные", f"нет 500: {name}", 0.0,
                           ok, response.status_code)
        finally:
            client.close()

    with ThreadPoolExecutor(max_workers=min(4, len(cases))) as pool:
        futures = [pool.submit(run_case, index, name, payload)
                   for index, (name, payload) in enumerate(cases)]
        for future in as_completed(futures):
            future.result()

    # Поиск с SQL-инъекцией, разметкой и очень длинной строкой.
    client = login_client(base_url, editors[0]["login"],
                          editors[0]["password"])
    try:
        for name, query in (
            ("sql injection", "' OR 1=1 --"),
            ("html", "<script>alert(1)</script>"),
            ("long query", "Q" * 5000),
        ):
            response = logged_request(
                report, "web: битые данные", f"search {name}",
                lambda query=query: client.get("/search", params={"q": query}),
                {200},
            )
            if response is not None:
                escaped = "<script>alert(1)</script>" not in response.text
                report.add("web: битые данные", f"без XSS: {name}", 0.0,
                           escaped, response.status_code)
    finally:
        client.close()
    _ = (token, tag)


def service_stress(report: Report, db_path: Path, args, workdir: Path) -> dict:
    """Сервисы без Qt: массовое создание, поиск, выгрузка, копия, параллель."""
    database = Database(db_path, timeout=30.0, busy_timeout_ms=30_000, retries=8)
    services = AppServices(database, user=f"stress-{TAG}", role="admin")
    created_keys = []
    try:
        # Массовое создание записей.
        for index in range(1, args.service_create + 1):
            key = f"ST-SVC-{TAG}-{index:04d}"
            started = time.perf_counter()
            try:
                services.computers.create({
                    "inventory_no": key,
                    "model": f"Stress Model {index % 10}",
                    "status": "active",
                    "comment": "нагрузка",
                }, f"stress-{TAG}")
                created_keys.append(key)
                report.add("services: массовое создание", key,
                           time.perf_counter() - started, True, "created")
            except Exception as exc:  # noqa: BLE001
                report.add("services: массовое создание", key,
                           time.perf_counter() - started, False,
                           "exception", repr(exc))

        # Поиск.
        queries = ["INV-PC-0", "Dell", "Иванов", "Stress Model", "РМ-0",
                   "несуществующий-запрос"]
        for index in range(args.search_count):
            query = queries[index % len(queries)]
            started = time.perf_counter()
            try:
                rows = services.search.search(query, "all", 500)
                report.add("services: поиск", f"search {query}",
                           time.perf_counter() - started, True, len(rows))
            except Exception as exc:  # noqa: BLE001
                report.add("services: поиск", f"search {query}",
                           time.perf_counter() - started, False,
                           "exception", repr(exc))

        # Выгрузка CSV и Excel.
        rows = services.computers.list_current("", "", None)
        columns = [(field.name, field.label) for field in FIELDS["computers"]]
        csv_path = workdir / "computers.csv"
        started = time.perf_counter()
        try:
            count = export_csv(csv_path, columns, rows, ";", "utf-8-sig")
            report.add("services: выгрузка", f"CSV строк {count}",
                       time.perf_counter() - started, count == len(rows),
                       count, "")
            with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.reader(handle, delimiter=";")
                header = next(reader)
                data_rows = sum(1 for _ in reader)
            report.add("services: выгрузка", "CSV читается",
                       time.perf_counter() - started,
                       data_rows == len(rows) and bool(header),
                       data_rows, f"строк {len(rows)}")
        except Exception as exc:  # noqa: BLE001
            report.add("services: выгрузка", "CSV", time.perf_counter() - started,
                       False, "exception", repr(exc))
        if args.excel:
            excel_path = workdir / "computers.xlsx"
            started = time.perf_counter()
            try:
                count = export_excel(excel_path, columns, rows, "ПК")
                report.add("services: выгрузка", f"Excel строк {count}",
                           time.perf_counter() - started,
                           count == len(rows), count, "")
            except Exception as exc:  # noqa: BLE001
                report.add("services: выгрузка", "Excel",
                           time.perf_counter() - started, False,
                           "exception", repr(exc))

        # Резервная копия и восстановление из неё.
        backup_service = BackupService(
            database,
            folder=workdir / "backup" / "archives",
            encrypt=True,
            encryption="aes",
            key_file=workdir / "backup.key",
        )
        started = time.perf_counter()
        try:
            result = backup_service.create("daily")
            archive = Path(result["path"])
            checksum = sha256_of(archive)
            checksum_file = archive.with_name(archive.name + ".sha256")
            stored_checksum = checksum_file.read_text(encoding="utf-8").split()[0]
            report.add("services: копия и восстановление", "копия AES",
                       time.perf_counter() - started,
                       archive.exists() and checksum == stored_checksum,
                       result.get("size", 0), str(archive))
            restore_dir = workdir / "restore"
            restore_dir.mkdir(parents=True, exist_ok=True)
            zip_path = backup_service.decrypt(
                archive, restore_dir / "backup.zip"
            )
            restore_db = restore_dir / "restored.db"
            with zipfile.ZipFile(zip_path) as box:
                names = box.namelist()
                box.extract("cmdb.db", restore_dir)
                (restore_dir / "cmdb.db").replace(restore_db)
            restore_database = Database(restore_db, timeout=30.0,
                                        busy_timeout_ms=30_000)
            try:
                restored_stats = restore_database.stats()
                live_stats = database.stats()
                same = all(
                    restored_stats.get(key) == live_stats.get(key)
                    for key in ("computers", "workplaces", "users")
                )
                report.add("services: копия и восстановление",
                           "восстановленная база читается",
                           time.perf_counter() - started,
                           same and "cmdb.db" in names and "manifest.json" in names,
                           restored_stats.get("computers", 0), str(names[:5]))
            finally:
                restore_database.close()
        except Exception as exc:  # noqa: BLE001
            report.add("services: копия и восстановление", "исключение",
                       time.perf_counter() - started, False,
                       "exception", repr(exc))

        # Параллельные записи через отдельные соединения.
        def parallel_worker(worker_index: int) -> tuple[int, int]:
            db = Database(db_path, timeout=30.0, busy_timeout_ms=30_000,
                          retries=8)
            service = AppServices(db, user=f"par-{worker_index}", role="admin")
            ok = 0
            failed = 0
            try:
                for item in range(args.parallel_per_worker):
                    key = f"ST-PAR-{TAG}-{worker_index:02d}-{item:03d}"
                    started = time.perf_counter()
                    try:
                        service.computers.create({
                            "inventory_no": key,
                            "model": f"Parallel {worker_index}",
                            "status": "active",
                        }, f"par-{worker_index}")
                        ok += 1
                        report.add("services: параллельные записи", key,
                                   time.perf_counter() - started, True, "created")
                    except Exception as exc:  # noqa: BLE001
                        failed += 1
                        report.add("services: параллельные записи", key,
                                   time.perf_counter() - started, False,
                                   "exception", repr(exc))
            finally:
                db.close()
            return ok, failed

        with ThreadPoolExecutor(max_workers=args.parallel_workers) as pool:
            futures = [pool.submit(parallel_worker, index)
                       for index in range(args.parallel_workers)]
            for future in as_completed(futures):
                future.result()

        # Согласованность данных после всей нагрузки.
        try:
            problems = services.consistency.check()
            report.note(
                "Проверка согласованности после нагрузки: "
                + ("нарушений нет" if not problems else
                   f"нарушений {len(problems)}: "
                   + ", ".join(str(item.get("problem")) for item in problems[:5]))
            )
        except Exception as exc:  # noqa: BLE001
            report.note(f"Проверка согласованности упала: {exc!r}")
        return {"created": len(created_keys), "stats": database.stats()}
    finally:
        database.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Стресс-тест CMDB на копии базы")
    parser.add_argument("--source", default=str(ROOT / "data" / "cmdb.db"),
                        help="исходная база (только копируется)")
    parser.add_argument("--workdir", default="",
                        help="папка для копии и файлов теста")
    parser.add_argument("--keep", action="store_true",
                        help="не удалять временную папку")
    parser.add_argument("--report", default="",
                        help="куда записать отчёт Markdown")
    parser.add_argument("--seed-records", type=int, default=500)
    parser.add_argument("--editors", type=int, default=12)
    parser.add_argument("--viewers", type=int, default=6)
    parser.add_argument("--admins", type=int, default=4)
    parser.add_argument("--lock-users", type=int, default=5)
    parser.add_argument("--reset-users", type=int, default=8)
    parser.add_argument("--service-create", type=int, default=250)
    parser.add_argument("--search-count", type=int, default=100)
    parser.add_argument("--parallel-workers", type=int, default=8)
    parser.add_argument("--parallel-per-worker", type=int, default=25)
    parser.add_argument("--large-mb", type=int, default=20)
    parser.add_argument("--iterations", type=int, default=600_000)
    parser.add_argument("--quota-mb", type=int, default=1024)
    parser.add_argument("--excel", action="store_true", default=True)
    parser.add_argument("--quick", action="store_true",
                        help="короткий прогон для проверки скрипта")
    args = parser.parse_args(argv)
    if args.quick:
        args.seed_records = 80
        args.editors = 4
        args.viewers = 2
        args.admins = 2
        args.lock_users = 2
        args.reset_users = 2
        args.service_create = 30
        args.search_count = 10
        args.parallel_workers = 3
        args.parallel_per_worker = 5
        args.large_mb = 1
        args.iterations = 5_000

    source = Path(args.source).resolve()
    if not source.is_file():
        print(f"Нет исходной базы: {source}", file=sys.stderr)
        return 2
    workdir = Path(args.workdir).resolve() if args.workdir else Path(
        tempfile.mkdtemp(prefix="cmdb_stress_")
    )
    workdir.mkdir(parents=True, exist_ok=True)
    report = Report()
    server = None
    try:
        db_path = copy_database(source, workdir)
        report.note(f"Рабочая база не изменялась: копия {db_path}")
        prepared = prepare_data(db_path, args)
        report.note(
            "Данные копии: "
            + ", ".join(f"{key} {value}" for key, value in prepared["stats"].items())
        )
        cert_path = workdir / "cert.pem"
        key_path = workdir / "key.pem"
        make_certificate(cert_path, key_path)
        os.environ["CMDB_STRESS_CAFILE"] = str(cert_path)
        port = free_port()
        base_url = f"https://127.0.0.1:{port}"
        server_script = Path(__file__).resolve().parent / "web_stress_server.py"
        log_path = workdir / "web_server.log"
        log_handle = log_path.open("w", encoding="utf-8")
        server = subprocess.Popen(
            [
                sys.executable, str(server_script),
                "--db", str(db_path), "--port", str(port),
                "--secret", SECRET, "--cert", str(cert_path),
                "--key", str(key_path), "--iterations", str(args.iterations),
                "--quota-mb", str(args.quota_mb),
            ],
            cwd=str(ROOT), env=child_env(),
            stdout=log_handle, stderr=subprocess.STDOUT,
        )
        try:
            wait_server(base_url, server, log_path)
            report.note(f"Веб-сервер поднят: {base_url} (порт {port})")
            users = prepared["users"]
            base_keys = prepared["base_keys"]
            web_mixed_workload(report, base_url, users, db_path, TAG, base_keys)
            web_long_lists(report, base_url, users, db_path)
            web_attachments(report, base_url, users, workdir, db_path,
                            args.large_mb, base_keys)
            web_concurrent_edit(report, base_url, users, db_path, base_keys)
            web_failed_logins(report, base_url, prepared["lock_users"],
                              db_path, args.iterations)
            web_password_resets(
                report, base_url, prepared["lock_keyword_login"],
                prepared["reset_users"], db_path, args.iterations,
            )
            web_malformed_input(report, base_url, users, TAG, base_keys)
            client = new_client(base_url)
            try:
                logged_request(
                    report, "web: итог", "health после нагрузки",
                    lambda: client.get("/health"), {200},
                )
            finally:
                client.close()
        finally:
            if server is not None:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)
            log_handle.close()
        service_stress(report, db_path, args, workdir)
        render = report.render()
        print(render)
        if args.report:
            Path(args.report).write_text(render, encoding="utf-8")
        summary = report.summary()
        total_errors = sum(item["errors"] for item in summary.values())
        return 0 if total_errors == 0 else 1
    finally:
        if server is not None and server.poll() is None:
            server.kill()
        if not args.keep:
            shutil.rmtree(workdir, ignore_errors=True)
        else:
            print(f"Временная папка сохранена: {workdir}")


if __name__ == "__main__":
    raise SystemExit(main())
