"""
Публикация EXE в GitHub Releases.

Два пути:
  * `gh` — GitHub CLI, если он установлен: `gh release create/upload`;
  * API GitHub — если `gh` нет: запросы к api.github.com с токеном из
    `git credential fill`.

Файл в обоих случаях загружается байтами, поэтому в него не попадают
HTTP-заголовки: в релизе v2.2.0 файл загрузили вручную, и он начинался не с
«MZ», а Windows отвечал «Не удалось запустить это приложение на вашем ПК».

Что делает скрипт:
  1. находит dist/CMDB.exe и проверяет, что это настоящий EXE (MZ + PE);
  2. создаёт релиз, если его ещё нет;
  3. загружает файл с заменой;
  4. скачивает файл обратно и сверяет SHA-256 и заголовок MZ.

Использование:
    python tools/publish_release.py --tag v2.3.0
    python tools/publish_release.py --tag v2.3.0 --notes ChangeLog.md
    python tools/publish_release.py --tag v2.2.0 --check   # только проверка
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from build_exe import check_exe  # noqa: E402 - общая проверка EXE

API = "https://api.github.com"
UPLOAD_API = "https://uploads.github.com"
#: Имя продукта для заголовков релиза и имени файла по умолчанию.
APP_NAME = "CMDB"
DIST_DIR = PROJECT_ROOT / "dist"
#: Лимит релизов из AGENTS.md: после публикации самые старые удаляются.
#: Релизы сканера (теги scanner-*) в лимит не входят и не удаляются.
MAX_RELEASES = 5


def _sha256(path: Path) -> str:
    """Контрольная сумма файла."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _run(args: list[str], check: bool = True) -> subprocess.CompletedProcess:
    """Запускает команду и печатает её."""
    print("+ " + " ".join(args))
    result = subprocess.run(
        args,
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.stdout.strip():
        print(result.stdout.strip())
    if result.returncode != 0:
        message = (result.stderr or result.stdout).strip()
        if check:
            raise SystemExit(f"Команда не выполнена: {message}")
        print(message)
    return result


# --------------------------------------------------------------------------
#  GitHub API: работает без gh
# --------------------------------------------------------------------------
def _token() -> str:
    """Токен GitHub: переменная окружения (CI), затем хранилище git."""
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):
        value = str(os.environ.get(name) or "").strip()
        if value:
            return value
    result = subprocess.run(
        ["git", "credential", "fill"],
        input="protocol=https\nhost=github.com\n\n",
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    for line in result.stdout.splitlines():
        if line.startswith("password="):
            return line.removeprefix("password=").strip()
    raise SystemExit(
        "Не найден токен GitHub. Выполните git push в этот репозиторий или"
        " установите GitHub CLI (gh) и войдите через `gh auth login`."
    )


def _repo_slug() -> str:
    """Репозиторий «владелец/имя» из адреса origin."""
    result = _run(["git", "remote", "get-url", "origin"])
    url = result.stdout.strip()
    if url.endswith(".git"):
        url = url[:-4]
    parts = url.replace(":", "/").split("/")
    if len(parts) < 2:
        raise SystemExit(f"Не понял адрес репозитория: {url}")
    return f"{parts[-2]}/{parts[-1]}"


def _api(
    method: str, path: str, token: str, payload: dict | None = None,
    body: bytes | None = None, content_type: str = "application/json",
) -> tuple[int, dict]:
    """Запрос к API GitHub. Возвращает код ответа и разобранный JSON."""
    data = body
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        path if path.startswith("http") else API + path,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": content_type,
            "User-Agent": f"{APP_NAME}-release",
        },
    )
    try:
        with urllib.request.urlopen(request) as answer:
            raw = answer.read()
            status = answer.status
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = exc.code
    try:
        return status, json.loads(raw.decode("utf-8")) if raw else {}
    except json.JSONDecodeError:
        return status, {}


def _release_api(
    slug: str, token: str, tag: str, notes: Path | None = None, create: bool = False
) -> dict | None:
    """Релиз по тегу: создаёт при create, иначе возвращает или None."""
    status, data = _api("GET", f"/repos/{slug}/releases/tags/{tag}", token)
    if status == 200:
        return data
    if not create:
        return None
    payload = {"tag_name": tag, "name": f"{APP_NAME} {tag}"}
    if notes and notes.exists():
        payload["body"] = notes.read_text(encoding="utf-8")
    status, data = _api("POST", f"/repos/{slug}/releases", token, payload=payload)
    if status not in (200, 201):
        raise SystemExit(f"Не удалось создать релиз {tag}: {status} {data}")
    return data


def _upload_api(slug: str, token: str, release: dict, executable: Path) -> None:
    """Загружает EXE в релиз; старый файл с тем же именем заменяется."""
    for asset in release.get("assets", []):
        if asset.get("name") == executable.name:
            _api(
                "DELETE",
                f"/repos/{slug}/releases/assets/{asset['id']}",
                token,
            )
    print(f"+ загрузка {executable.name} в {release['tag_name']}")
    status, data = _api(
        "POST",
        f"{UPLOAD_API}/repos/{slug}/releases/{release['id']}/assets"
        f"?name={executable.name}",
        token,
        body=executable.read_bytes(),
        content_type="application/octet-stream",
    )
    if status not in (200, 201):
        raise SystemExit(f"Не удалось загрузить файл: {status} {data}")
    print(f"  размер в релизе: {data.get('size', 0)} байт")


def _download_api(slug: str, token: str, tag: str, folder: Path) -> Path | None:
    """Скачивает EXE из релиза для сверки."""
    release = _release_api(slug, token, tag)
    if release is None:
        print("  [ошибка] релиз не найден")
        return None
    assets = release.get("assets", [])
    if not assets:
        print("  [ошибка] в релизе нет файлов")
        return None
    asset = assets[0]
    request = urllib.request.Request(
        asset["url"],
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/octet-stream",
            "User-Agent": f"{APP_NAME}-release",
        },
    )
    try:
        with urllib.request.urlopen(request) as answer:
            data = answer.read()
    except urllib.error.HTTPError as exc:
        print(f"  [ошибка] не удалось скачать файл: {exc.code}")
        return None
    target = folder / str(asset["name"])
    target.write_bytes(data)
    return target


# --------------------------------------------------------------------------
#  GitHub CLI
# --------------------------------------------------------------------------
def _ensure_gh() -> None:
    """Проверяет, что GitHub CLI установлен."""
    if shutil.which("gh") is None:
        raise SystemExit("Не найден GitHub CLI (gh).")
    _run(["gh", "auth", "status"], check=False)


def _download_gh(tag: str, name: str, folder: Path) -> Path | None:
    """Скачивает файл релиза через gh."""
    result = _run(
        ["gh", "release", "download", tag, "--pattern", name, "--dir", str(folder)],
        check=False,
    )
    if result.returncode != 0:
        print("  [ошибка] не удалось скачать файл из релиза")
        return None
    target = folder / name
    return target if target.exists() else None


# --------------------------------------------------------------------------
#  Общая часть
# --------------------------------------------------------------------------
def _verify(tag: str, downloaded: Path | None, expected: Path) -> bool:
    """Сверяет скачанный файл с локальным."""
    if downloaded is None:
        return False
    fine, note = check_exe(downloaded)
    print(f"  проверка EXE: {'OK' if fine else 'ОШИБКА'} — {note}")
    if not fine:
        return False
    remote_hash = _sha256(downloaded)
    local_hash = _sha256(expected)
    print(f"  sha256 в релизе: {remote_hash}")
    print(f"  sha256 локально: {local_hash}")
    return remote_hash == local_hash


def _is_cmdb_release(tag: str) -> bool:
    """Релиз продукта — тег вида vX.Y.Z; релизы сканера scanner-* не считаются."""
    return bool(re.match(r"^v\d", tag))


def _rotate_releases(limit: int = MAX_RELEASES, keep: str = "") -> list[str]:
    """Удаляет самые старые релизы CMDB и их теги: остаётся не больше limit.

    Лимит считается только по релизам CMDB (теги v*). Релизы сканера
    (теги scanner-*) не входят в лимит и никогда не удаляются. Релиз keep
    (только что опубликованный) тоже не удаляется.

    Вызывается только после успешной публикации и проверки нового релиза,
    как требует AGENTS.md: сначала новый релиз, затем удаление старого.
    """
    token = _token()
    slug = _repo_slug()
    status, data = _api("GET", f"/repos/{slug}/releases?per_page=100", token)
    if status != 200 or not isinstance(data, list):
        print(f"  [предупреждение] список релизов не получен: {status}")
        return []
    releases = [
        item for item in data
        if not item.get("draft")
        and _is_cmdb_release(str(item.get("tag_name") or ""))
    ]
    releases.sort(key=lambda item: str(item.get("created_at") or ""),
                  reverse=True)
    kept = [item for item in releases
            if keep and str(item.get("tag_name") or "") == keep]
    others = [item for item in releases
              if not (keep and str(item.get("tag_name") or "") == keep)]
    slots = max(limit - len(kept), 0)
    removed: list[str] = []
    for item in others[slots:]:
        tag = str(item.get("tag_name") or "")
        code, _answer = _api(
            "DELETE", f"/repos/{slug}/releases/{item.get('id')}", token
        )
        if code not in (200, 204, 404):
            print(f"  [ошибка] релиз {tag} не удалён: {code}")
            continue
        if tag:
            _api("DELETE", f"/repos/{slug}/git/refs/tags/{tag}", token)
        removed.append(tag)
        print(f"  удалён старый релиз: {tag}")
    if not removed:
        print(f"  релизов {APP_NAME} не больше {limit}: удалять нечего")
    return removed


def main(argv: list[str] | None = None) -> int:
    """Собирает релиз продукта из dist/<имя>.exe с проверкой результата."""
    global APP_NAME, DIST_DIR
    parser = argparse.ArgumentParser(description="Публикация EXE в релиз")
    parser.add_argument("--tag", required=True, help="тег релиза, например v2.3.0")
    parser.add_argument("--name", default=APP_NAME,
                        help="имя продукта и файла по умолчанию (CMDB)")
    parser.add_argument("--file", default="", help="путь к EXE (по умолчанию dist/<имя>.exe)")
    parser.add_argument("--dist", default="", help="каталог сборки (по умолчанию dist/)")
    parser.add_argument("--max-releases", type=int, default=MAX_RELEASES,
                        help="сколько релизов продукта оставлять")
    parser.add_argument("--notes", default="", help="файл с текстом описания релиза")
    parser.add_argument("--check", action="store_true", help="только проверить релиз")
    args = parser.parse_args(argv)

    APP_NAME = str(args.name or "CMDB")
    if args.dist:
        DIST_DIR = Path(args.dist)
    executable = Path(args.file) if args.file else DIST_DIR / f"{APP_NAME}.exe"
    tag = args.tag
    use_gh = shutil.which("gh") is not None
    notes = Path(args.notes) if args.notes else None

    if use_gh:
        _ensure_gh()
        slug = ""
        token = ""
    else:
        print("GitHub CLI не найден: публикую через API GitHub.")
        slug = _repo_slug()
        token = _token()

    if not args.check:
        if not executable.exists():
            raise SystemExit(
                f"Нет файла {executable}. Сначала выполните: python build_exe.py --gui"
            )
        fine, note = check_exe(executable)
        print(f"Локальный файл: {note}")
        if not fine:
            raise SystemExit(f"{executable} не является EXE: {note}")

    if args.check:
        name = executable.name
        print(f"\n=== Проверка релиза {tag} ===")
        with tempfile.TemporaryDirectory() as folder:
            if use_gh:
                found = _download_gh(tag, name, Path(folder))
            else:
                found = _download_api(slug, token, tag, Path(folder))
            return 0 if _verify(tag, found, executable) else 1

    if use_gh:
        if _run(["gh", "release", "view", tag], check=False).returncode == 0:
            print(f"Релиз {tag} уже есть: файл будет заменён.")
        else:
            command = ["gh", "release", "create", tag, "--title", f"{APP_NAME} {tag}"]
            if notes:
                command += ["--notes-file", str(notes)]
            else:
                command += ["--notes", f"{APP_NAME} {tag}"]
            _run(command)
        _run(["gh", "release", "upload", tag, str(executable), "--clobber"])
    else:
        release = _release_api(slug, token, tag, notes, create=True)
        _upload_api(slug, token, release, executable)

    print(f"\n=== Проверка загруженного файла ({tag}) ===")
    with tempfile.TemporaryDirectory() as folder:
        if use_gh:
            found = _download_gh(tag, executable.name, Path(folder))
        else:
            found = _download_api(slug, token, tag, Path(folder))
        if not _verify(tag, found, executable):
            print("Проверка не прошла: в релизе лежит не тот файл.")
            return 1
    print(f"\nГотово: {executable.name} опубликован в {tag} и совпадает побайтно.")
    try:
        _rotate_releases(int(args.max_releases), keep=tag)
    except SystemExit as exc:
        print(f"[ошибка] старые релизы не удалены: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
