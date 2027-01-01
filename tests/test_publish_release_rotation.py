"""Тесты поворота релизов в tools/publish_release.py.

Релизы сканера (теги scanner-*) не входят в лимит 5 и не удаляются.
Лимит 5 считается только по релизам CMDB (теги v*). Новый релиз сначала
создаётся и проверяется, и только потом удаляется самый старый CMDB-релиз.
"""
from __future__ import annotations

from tools import publish_release


def _release(rid: int, tag: str, created_at: str, draft: bool = False) -> dict:
    return {
        "id": rid,
        "tag_name": tag,
        "created_at": created_at,
        "draft": draft,
        "assets": [],
    }


def _patch_api(monkeypatch, releases: list[dict], calls: list[tuple]) -> None:
    monkeypatch.setattr(publish_release, "_token", lambda: "token")
    monkeypatch.setattr(publish_release, "_repo_slug", lambda: "owner/repo")

    def fake_api(method: str, path: str, token: str, **kwargs):
        calls.append((method, path))
        if method == "GET" and "/releases?" in path:
            return 200, releases
        if method == "DELETE":
            return 204, {}
        raise AssertionError(f"неожиданный запрос: {method} {path}")

    monkeypatch.setattr(publish_release, "_api", fake_api)


def _deleted_tags(calls: list[tuple]) -> list[str]:
    tags = []
    for method, path in calls:
        if method == "DELETE" and "/git/refs/tags/" in path:
            tags.append(path.rsplit("/", 1)[-1])
    return tags


def test_scanner_releases_not_counted_in_limit(monkeypatch):
    """4 релиза CMDB и 2 сканера: лимит 5 не превышен, ничего не удаляется."""
    releases = [
        _release(1, "v3.26.4", "2027-01-01T10:00:00Z"),
        _release(2, "v3.26.3", "2027-01-01T09:00:00Z"),
        _release(3, "v3.26.2", "2026-12-30T17:00:00Z"),
        _release(4, "v3.26.1", "2026-12-30T10:00:00Z"),
        _release(5, "scanner-v1.4.10", "2026-12-30T03:52:00Z"),
        _release(6, "scanner-v1.2.1", "2026-12-20T10:00:00Z"),
    ]
    calls: list[tuple] = []
    _patch_api(monkeypatch, releases, calls)

    removed = publish_release._rotate_releases(5)

    assert removed == []
    assert [c for c in calls if c[0] == "DELETE"] == []


def test_oldest_cmdb_removed_scanner_kept(monkeypatch):
    """6 релизов CMDB: удаляется самый старый CMDB-релиз с тегом, сканер цел."""
    releases = [
        _release(1, "v3.26.5", "2027-01-01T11:15:00Z"),
        _release(2, "v3.26.4", "2027-01-01T10:36:00Z"),
        _release(3, "v3.26.3", "2027-01-01T09:46:00Z"),
        _release(4, "v3.26.2", "2026-12-30T17:55:00Z"),
        _release(5, "v3.26.1", "2026-12-30T10:42:00Z"),
        _release(6, "v3.26.0", "2026-12-27T14:00:00Z"),
        _release(7, "scanner-v1.4.10", "2026-12-30T03:52:00Z"),
    ]
    calls: list[tuple] = []
    _patch_api(monkeypatch, releases, calls)

    removed = publish_release._rotate_releases(5, keep="v3.26.5")

    assert removed == ["v3.26.0"]
    assert _deleted_tags(calls) == ["v3.26.0"]
    assert ("DELETE", "/repos/owner/repo/releases/6") in calls
    assert not any("scanner" in path for _method, path in calls)


def test_new_release_kept_even_if_oldest_by_date(monkeypatch):
    """Только что опубликованный релиз не удаляется, даже если дата старая."""
    releases = [
        _release(1, "v3.26.4", "2027-01-01T10:00:00Z"),
        _release(2, "v3.26.3", "2027-01-01T09:00:00Z"),
        _release(3, "v3.26.2", "2026-12-30T17:00:00Z"),
        _release(4, "v3.26.1", "2026-12-30T10:00:00Z"),
        _release(5, "v3.26.0", "2026-12-27T14:00:00Z"),
        _release(6, "v3.26.6", "2026-01-01T00:00:00Z"),
        _release(7, "scanner-v1.4.10", "2026-12-30T03:52:00Z"),
    ]
    calls: list[tuple] = []
    _patch_api(monkeypatch, releases, calls)

    removed = publish_release._rotate_releases(5, keep="v3.26.6")

    assert removed == ["v3.26.0"]
    assert _deleted_tags(calls) == ["v3.26.0"]


def test_draft_cmdb_not_counted(monkeypatch):
    """Черновик CMDB не занимает место в лимите."""
    releases = [
        _release(1, "v3.26.5", "2027-01-01T11:15:00Z"),
        _release(2, "v3.26.4", "2027-01-01T10:36:00Z"),
        _release(3, "v3.26.3", "2027-01-01T09:46:00Z"),
        _release(4, "v3.26.2", "2026-12-30T17:55:00Z"),
        _release(5, "v3.26.1", "2026-12-30T10:42:00Z"),
        _release(6, "v3.26.0", "2026-12-27T14:00:00Z", draft=True),
    ]
    calls: list[tuple] = []
    _patch_api(monkeypatch, releases, calls)

    assert publish_release._rotate_releases(5) == []
    assert [c for c in calls if c[0] == "DELETE"] == []


def _patch_publish(monkeypatch, tmp_path, *, verify_ok: bool, events: list[str]):
    exe = tmp_path / "CMDB.exe"
    exe.write_bytes(b"MZ")
    monkeypatch.setattr(publish_release, "check_exe",
                        lambda _path: (True, "ok"))
    monkeypatch.setattr(publish_release.shutil, "which", lambda _name: None)
    monkeypatch.setattr(publish_release, "_repo_slug", lambda: "owner/repo")
    monkeypatch.setattr(publish_release, "_token", lambda: "token")

    def fake_create(slug, token, tag, notes=None, create=False):
        events.append("create")
        return {"id": 1, "tag_name": tag, "assets": []}

    def fake_upload(slug, token, release, executable):
        events.append("upload")

    def fake_download(slug, token, tag, folder):
        events.append("download")
        return folder / "CMDB.exe"

    def fake_verify(tag, downloaded, expected):
        events.append("verify")
        return verify_ok

    def fake_rotate(limit=5, keep=""):
        events.append(f"rotate:{keep}")
        return []

    monkeypatch.setattr(publish_release, "_release_api", fake_create)
    monkeypatch.setattr(publish_release, "_upload_api", fake_upload)
    monkeypatch.setattr(publish_release, "_download_api", fake_download)
    monkeypatch.setattr(publish_release, "_verify", fake_verify)
    monkeypatch.setattr(publish_release, "_rotate_releases", fake_rotate)
    return exe


def test_main_rotates_after_verify(tmp_path, monkeypatch):
    """Новый релиз создаётся и проверяется, потом поворот с защитой нового."""
    events: list[str] = []
    exe = _patch_publish(monkeypatch, tmp_path, verify_ok=True, events=events)

    code = publish_release.main(["--tag", "v3.26.6", "--file", str(exe)])

    assert code == 0
    assert events == ["create", "upload", "download", "verify", "rotate:v3.26.6"]


def test_main_no_rotation_when_verify_fails(tmp_path, monkeypatch):
    """Если проверка нового релиза не прошла, старые релизы не удаляются."""
    events: list[str] = []
    exe = _patch_publish(monkeypatch, tmp_path, verify_ok=False, events=events)

    code = publish_release.main(["--tag", "v3.26.6", "--file", str(exe)])

    assert code == 1
    assert "verify" in events
    assert not any(event.startswith("rotate") for event in events)
