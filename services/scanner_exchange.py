"""Сервис обмена данными с Android-сканером (.cmdb.json)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from utils.scanner_exchange import (
    FORMAT_NAME,
    FORMAT_VERSION,
    build_export,
    export_to_file,
    import_from_data,
    import_from_file,
)


class ScannerExchangeService:
    """Выгрузка и загрузка данных для Android-сканера."""

    def __init__(self, services=None, database=None, user: str = "system"):
        if services is not None and hasattr(services, "database"):
            self.services = services
            return
        if services is not None and database is None and hasattr(services, "path"):
            # Передали Database как первый аргумент.
            database = services
            services = None
        if services is None:
            if database is None:
                raise ValueError("Нужен services или database")
            from db.connection import Database
            from services import AppServices

            if not isinstance(database, Database):
                database = Database(database)
            self.services = AppServices(database, user=user or "system")
            return
        self.services = services

    # ------------------------------------------------------------------ #
    #  Выгрузка
    # ------------------------------------------------------------------ #
    def export(self, path=None) -> Any:
        if path is None:
            return build_export(self.services)
        return export_to_file(self.services, path)

    def export_for_scanner(self, path=None) -> Any:
        return self.export(path)

    def export_to_file(self, path) -> dict:
        return export_to_file(self.services, path)

    def build_export(self) -> dict:
        return build_export(self.services)

    # ------------------------------------------------------------------ #
    #  Загрузка
    # ------------------------------------------------------------------ #
    def import_data(self, data, **kwargs) -> dict:
        return import_from_data(self.services, data, **kwargs)

    def import_from_scanner(self, source, **kwargs) -> dict:
        if isinstance(source, (str, Path)):
            return import_from_file(self.services, source, **kwargs)
        if isinstance(source, (bytes, bytearray)):
            data = json.loads(bytes(source).decode("utf-8"))
            return import_from_data(self.services, data, **kwargs)
        if isinstance(source, dict):
            return import_from_data(self.services, source, **kwargs)
        # Файловый объект.
        try:
            data = json.load(source)
            return import_from_data(self.services, data, **kwargs)
        except Exception:  # noqa: BLE001
            return import_from_file(self.services, source, **kwargs)

    def import_from_file(self, path, **kwargs) -> dict:
        return import_from_file(self.services, path, **kwargs)

    def import_scanner(self, source, **kwargs) -> dict:
        return self.import_from_scanner(source, **kwargs)

    # ------------------------------------------------------------------ #
    #  Свойства
    # ------------------------------------------------------------------ #
    @property
    def format_name(self) -> str:
        return FORMAT_NAME

    @property
    def format_version(self) -> int:
        return FORMAT_VERSION


# Синонимы класса.
ScannerExchange = ScannerExchangeService
ScannerService = ScannerExchangeService
ScannerSyncService = ScannerExchangeService
ScannerDataExchangeService = ScannerExchangeService


__all__ = [
    "ScannerExchangeService",
    "ScannerExchange",
    "ScannerService",
    "ScannerSyncService",
    "ScannerDataExchangeService",
    "FORMAT_NAME",
    "FORMAT_VERSION",
]
