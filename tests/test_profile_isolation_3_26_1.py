"""Изоляция тестов от реального профиля пользователя (3.26.1)."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest


def test_autouse_fixture_sets_temporary_profile(tmp_path):
    from utils import paths
    from utils.config import config_path

    profile = tmp_path / "user_profile" / "CMDB"
    assert os.environ["CMDB_DATA_DIR"] == str(profile)
    assert paths.user_data_dir() == profile
    assert config_path() == profile / "config.json"


def test_ensure_https_does_not_touch_real_profile(tmp_path):
    from utils.config import config_path
    from web.server import WebServerController

    pytest.importorskip("cryptography")
    real_profile = (Path(os.environ.get("LOCALAPPDATA", "")) / "CMDB"
                    if os.environ.get("LOCALAPPDATA") else None)
    real_config = (real_profile / "config.json") if real_profile else None
    before = None
    if real_config is not None and real_config.exists():
        stat = real_config.stat()
        before = (stat.st_mtime_ns, real_config.read_bytes())

    controller = WebServerController(root=tmp_path / "app")
    result = controller.ensure_https()

    assert result.get("ok"), result
    temp_config = config_path()
    assert temp_config.is_file()
    saved = json.loads(temp_config.read_text(encoding="utf-8"))
    assert saved["web"]["ssl_certfile"] == str(
        tmp_path / "app" / "data" / "certs" / "cert.pem"
    )
    if real_config is not None and real_config.exists():
        stat = real_config.stat()
        assert (stat.st_mtime_ns, real_config.read_bytes()) == before
