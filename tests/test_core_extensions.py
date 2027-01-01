"""Тесты ядра для встраивания в ITSM: сервисы, пути, сборка, меню веба."""
from __future__ import annotations

import sys

from db.connection import ensure_database


def test_services_work_without_itsm(tmp_path, monkeypatch):
    """AppServices собирается без ITSM, сервис подключается лениво."""
    from services import AppServices

    path = tmp_path / "cmdb.db"
    ensure_database(path)
    from db.connection import Database

    database = Database(path)
    services = AppServices(database, itsm_enabled=False)
    assert services.workplaces is not None
    assert services.auth is not None
    try:
        services.itsm
    except RuntimeError:
        pass
    else:
        raise AssertionError("отключённый ITSM не должен создаваться")
    # Без установленного модуля обращение к ITSM даёт понятную ошибку.
    monkeypatch.setitem(sys.modules, "services.itsm_service", None)
    services2 = AppServices(database)
    try:
        services2.itsm
    except RuntimeError as exc:
        assert "ITSM" in str(exc)
    else:
        raise AssertionError("без модуля ITSM сервис не должен создаваться")


def test_paths_profile_and_env(tmp_path, monkeypatch):
    """Имя профиля и переменная данных задаются для продукта на ядре."""
    from utils import paths

    try:
        monkeypatch.setenv("ITSM_DATA_DIR", str(tmp_path / "itsm_data"))
        paths.configure("ITSM", "ITSM_DATA_DIR")
        assert paths.profile_name() == "ITSM"
        assert paths.data_env_name() == "ITSM_DATA_DIR"
        assert paths.user_data_dir() == tmp_path / "itsm_data"
        monkeypatch.delenv("ITSM_DATA_DIR")
        assert paths.user_data_dir().name == "ITSM"
    finally:
        paths.configure("CMDB", "CMDB_DATA_DIR")
    assert paths.profile_name() == "CMDB"
    assert paths.data_env_name() == "CMDB_DATA_DIR"


def test_build_exe_accepts_product_parameters(tmp_path, monkeypatch):
    """Сборка принимает имя EXE, точку входа, иконку, hidden imports и DATA."""
    import build_exe

    saved = (
        build_exe.GUI_NAME, build_exe.CLI_NAME, build_exe.GUI_ENTRY,
        build_exe.CLI_ENTRY, build_exe.ICON_PATH,
        list(build_exe.HIDDEN_IMPORTS), list(build_exe.DATAS),
    )
    try:
        icon = tmp_path / "itsm.ico"
        icon.write_bytes(b"ico")
        data = tmp_path / "extra.txt"
        data.write_text("x", encoding="utf-8")
        build_exe.configure(
            name="ITSM", entry="itsm_gui.py", cli_name="ITSM_CLI",
            cli_entry="itsm_cli.py", icon=icon,
            hidden_imports=["json"], datas=[(data, "assets")],
        )
        assert build_exe.GUI_NAME == "ITSM"
        assert build_exe.CLI_NAME == "ITSM_CLI"
        assert build_exe.GUI_ENTRY == "itsm_gui.py"
        assert build_exe.ICON_PATH == icon
        assert "json" in build_exe.HIDDEN_IMPORTS
        assert (data, "assets") in build_exe.DATAS
        command = build_exe._build_command(
            build_exe.GUI_NAME, tmp_path / "itsm_gui.py", True, True
        )
        text = " ".join(command)
        assert "--name ITSM" in text
        assert f"--icon {icon}" in text
        assert "--hidden-import json" in text
        assert f"--add-data {data}" in text
        assert f"--distpath {build_exe.DIST_DIR}" in text
    finally:
        (build_exe.GUI_NAME, build_exe.CLI_NAME, build_exe.GUI_ENTRY,
         build_exe.CLI_ENTRY, build_exe.ICON_PATH,
         build_exe.HIDDEN_IMPORTS, build_exe.DATAS) = saved


def test_web_extension_route_and_menu(tmp_path, monkeypatch):
    """Расширение подключает свой раздел и пункт меню без правок ядра."""
    import pytest

    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient
    from web import ui as webui
    from web.main import create_app
    from web.security import WebSettings

    webui.clear_registered_sections()

    def extension(application, _config):
        @application.get("/itsm-custom")
        def custom_page():
            return {"ok": True}

        webui.register_sections(main=[("/itsm-custom", "Свой раздел", False)])

    try:
        app = create_app(
            str(tmp_path / "cmdb.db"),
            settings=WebSettings(secret="x" * 40, password_iterations=1000),
            extensions=[extension],
        )
        client = TestClient(app, base_url="https://testserver",
                            follow_redirects=False)
        assert client.get("/itsm-custom").status_code == 200
        page = webui.layout(
            "Обзор", {"login": "admin", "role": "admin"}, "", "/overview"
        )
        assert "/itsm-custom" in page
        assert "Свой раздел" in page
    finally:
        webui.clear_registered_sections()
