"""
Сервисный слой: единая точка доступа к данным для интерфейса.

AppServices собирает все сервисы один раз при старте и передаётся вкладкам,
чтобы UI не создавал репозитории и не собирал SQL вручную.
"""
from __future__ import annotations

from db.connection import Database
from repositories.audit import AuditRepository
from repositories.filter_state import FilterStateRepository
from repositories.saved_filters import SavedFilterRepository
from services.act_service import ActService
from services.assignment_service import AssignmentService
from services.attachment_service import AttachmentService
from services.audit_export import AuditExportService
from services.auth_service import AuthService
from services.backup_service import BackupService
from services.bulk_service import BulkService
from services.cartridge_movement_service import CartridgeMovementService
from services.computer_service import ComputerService
from services.consistency_service import ConsistencyService
from services.draft_service import DraftService
from services.inventory_service import InventoryService
from services.kit_service import KitService
from services.laptop_service import LaptopService
from services.maintenance_service import MaintenanceService
from services.model_service import ModelService
from services.license_service import LicenseService
from services.ci_relationships import CIRelationshipService
from services.link_service import LinkService
from services.organization_service import OrganizationService
from services.monitor_service import MonitorService
from services.phone_service import PhoneService
from services.printer_service import PrinterService
from services.quality_service import QualityService
from services.reminder_service import ReminderService
from services.report_service import ReportService
from services.scanner_exchange import ScannerExchangeService
from services.search_service import SearchService
from services.session_service import SessionService
from services.status_service import StatusService
from services.ticket_archive import TicketArchiveService
from services.transfer_service import TransferService
from services.user_service import UserService
from services.value_dict_service import ValueDictService
from services.workplace_service import WorkplaceService


class AppServices:
    """Набор сервисов приложения с общими настройками пользователя и лимита."""

    def __init__(
        self,
        database: Database,
        user: str = "",
        lenient_codes: bool = False,
        table_limit: int = 500,
        config=None,
        role: str | None = None,
        itsm_database: Database | None = None,
        itsm_enabled: bool = True,
        itsm_factory=None,
    ):
        self.database = database
        # ITSM — необязательный модуль: ядро работает и без него. Сервис
        # создаётся при первом обращении к services.itsm.
        self._itsm_enabled = bool(itsm_enabled)
        self._itsm_factory = itsm_factory
        self._itsm = None
        if (self._itsm_enabled and itsm_database is None
                and not getattr(database, "is_external", False)):
            candidate = database.path.parent / "itsm.db"
            if candidate.exists():
                try:
                    from db.connection import Database as _Db
                    itsm_database = _Db(candidate)
                except Exception:  # noqa: BLE001
                    itsm_database = None
        self.itsm_database = itsm_database if itsm_database is not None else database
        self.user = user or "system"
        self.table_limit = int(table_limit)
        # Настройки приложения: формы берут из них префикс номера записи.
        self.config = config
        #: Роль из базы (app_users). None — взять из config.json.
        self._role = role

        # Учётные записи: вход, пароли и роли.
        self.auth = AuthService(database)
        # Вложения записей: файлы рядом с базой, с квотой папки.
        quota_mb = 0
        if config is not None:
            try:
                quota_mb = int(
                    config.value("security", "attachments_quota_mb", 0) or 0
                )
            except (TypeError, ValueError):
                quota_mb = 0
        self.attachments = AttachmentService(database, self.user, quota_mb)
        # Групповые операции по связям: РМ, выдача, статус.
        self.bulk = BulkService(self)
        # Программы и лицензии: отдельный учёт.
        self.licenses = LicenseService(database, self.user)

        self.workplaces = WorkplaceService(database, self.user, lenient_codes)
        self.users = UserService(database, self.user, lenient_codes,
                                 config=config)
        self.computers = ComputerService(database, self.user, lenient_codes)
        self.laptops = LaptopService(database, self.user, lenient_codes)
        self.printers = PrinterService(database, self.user, lenient_codes)
        self.monitors = MonitorService(database, self.user, lenient_codes)
        self.phones = PhoneService(database, self.user, lenient_codes)
        self.links = LinkService(database, self.user)
        self.assignments = AssignmentService(database, self.user)
        self.acts = ActService(database, self.user)
        # Граф связей КЕ, иерархия подразделений и ITSM-контур.
        self.ci_relationships = CIRelationshipService(database, self.user)
        self.organization = OrganizationService(database, self.user)
        self.search = SearchService(database)
        # Счётчики заявок из архивных ITSM-таблиц (только чтение).
        self.ticket_archive = TicketArchiveService(database)
        self.audit = AuditRepository(database)
        # Последние условия фильтра: раздел + логин, общие для программы и веба.
        self.filter_state = FilterStateRepository(database)
        # Сохранённые пользователем условия поиска.
        self.saved_filters = SavedFilterRepository(database)
        self.consistency = ConsistencyService(database)
        # Черновики: отдельный список неполных записей.
        self.drafts = DraftService(database)
        self.kit = KitService(database, self.user)
        self.quality = QualityService(database)
        # Обслуживание, инвентаризация и отчёты: только чтение и журнал работ.
        self.maintenance = MaintenanceService(database, self.user,
                                                role=self.role)
        self.cartridge_movement = CartridgeMovementService(
            database, self.user, role=self.role,
        )
        # Справочник моделей: характеристики для автозаполнения техники.
        self.models = ModelService(database, self.user, role=self.role)
        # Обмен данными с Android-сканером: выгрузка и загрузка .cmdb.json.
        self.scanner_exchange = ScannerExchangeService(self)
        self.scanner = self.scanner_exchange
        self.scanner_sync = self.scanner_exchange
        self.scanner_data = self.scanner_exchange
        self.inventory = InventoryService(database, self.user)
        self.reports = ReportService(database, self.maintenance)
        # Напоминания о сроках: гарантия, ТО, инвентаризация.
        self.reminders = ReminderService(database, self.maintenance)
        # Отметки работы с общей базой: кто ещё открыл приложение сейчас.
        self.sessions = SessionService(database, self.user)
        # Копии базы с вложениями и выгрузка журнала: раз в сутки.
        from pathlib import Path

        key_setting = str(
            config.value("security", "backup_key_file", "") or ""
        ) if config else ""
        self.backup = BackupService(
            database,
            folder=(config.backup_dir / "archives") if config else None,
            keep_daily=int(config.value("security", "backup_keep_daily", 30)
                           or 30) if config else 30,
            keep_update=int(config.value("security", "backup_keep_update", 5)
                            or 5) if config else 5,
            encrypt=bool(config.value("security", "backup_encrypt", True))
            if config else True,
            encryption=str(config.value(
                "security", "backup_encryption", "aes"
            ) or "aes") if config else "aes",
            key_file=Path(key_setting) if key_setting else None,
        )
        self.audit_export = AuditExportService(
            database,
            folder=(config.export_dir / "audit") if config else None,
            hours=int(config.value("security", "audit_export_hours", 24)
                      or 24) if config else 24,
        )
        # Передача дел сотрудника: техника, РМ и статус за одну операцию.
        self.transfer = TransferService(self)
        # Справочник статусов читается до первого сохранения: кэш подписей
        # нужен формам, таблицам и импорту.
        self.statuses = StatusService(database, self.user)
        # Справочник значений правит кабинеты, КЕ и другие подсказки.
        self.values_dict = ValueDictService(self)

    @property
    def itsm(self):
        """Сервис ITSM. Подключается лениво; без модуля ядро работает."""
        if not self._itsm_enabled:
            raise RuntimeError("Модуль ITSM отключён")
        if self._itsm is None:
            if self._itsm_factory is not None:
                self._itsm = self._itsm_factory(self)
            else:
                try:
                    from services.itsm_service import ITSMService
                except ImportError as exc:
                    raise RuntimeError("Модуль ITSM не установлен") from exc
                self._itsm = ITSMService(
                    self.itsm_database, self.user, core_database=self.database,
                    role=str(self._role) if self._role else str(self.role),
                )
        return self._itsm

    @property
    def role(self) -> str:
        """Роль пользователя: admin, editor или viewer.

        Роль приходит из таблицы app_users при входе. config.json остаётся
        запасным вариантом для тестов и командной строки.
        """
        from utils.access import normalize_role

        if self._role:
            return normalize_role(self._role)
        if self.config is None:
            return "admin"
        return normalize_role(getattr(self.config, "role", "admin"))

    @property
    def can_edit(self) -> bool:
        """Можно ли менять записи и связи."""
        from utils.access import can_edit

        return can_edit(self.role)

    @property
    def can_admin(self) -> bool:
        """Можно ли менять настройки и справочники."""
        from utils.access import can_admin

        return can_admin(self.role)

    def entity_service(self, entity: str):
        """Сервис сущности по её имени."""
        mapping = {
            "workplaces": self.workplaces,
            "users": self.users,
            "computers": self.computers,
            "laptops": self.laptops,
            "printers": self.printers,
            "monitors": self.monitors,
            "phones": self.phones,
        }
        if entity not in mapping:
            raise KeyError(f"Неизвестная сущность: {entity}")
        return mapping[entity]

    def equipment_service(self, equipment_type: str):
        """Сервис техники по типу оборудования (pc, laptop, printer…)."""
        mapping = {
            "pc": self.computers,
            "laptop": self.laptops,
            "printer": self.printers,
            "monitor": self.monitors,
            "phone": self.phones,
        }
        if equipment_type not in mapping:
            raise KeyError(f"Неизвестный тип оборудования: {equipment_type}")
        return mapping[equipment_type]


__all__ = [
    "AppServices",
    "AssignmentService",
    "AttachmentService",
    "AuditExportService",
    "AuditRepository",
    "AuthService",
    "BackupService",
    "BulkService",
    "CIRelationshipService",
    "ComputerService",
    "ConsistencyService",
    "DraftService",
    "InventoryService",
    "MaintenanceService",
    "ModelService",
    "KitService",
    "LaptopService",
    "LicenseService",
    "LinkService",
    "MonitorService",
    "OrganizationService",
    "PhoneService",
    "PrinterService",
    "QualityService",
    "ReminderService",
    "ReportService",
    "ScannerExchangeService",
    "SearchService",
    "SessionService",
    "TransferService",
    "StatusService",
    "TicketArchiveService",
    "UserService",
    "ValueDictService",
    "WorkplaceService",
]
