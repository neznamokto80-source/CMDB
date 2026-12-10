"""
Справка приложения: руководство пользователя и вкладка «Разработчик».

Открывается по F1 и из меню «Справка». Версия программы показывается только
здесь — в заголовке окна и имени файла EXE её нет.
"""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from gui.version import APP_NAME, APP_VERSION
from ui import style
from ui.widgets.tabs import ProjectTabWidget
from utils.paths import app_dir

GUIDE_HTML = """
<h1>Руководство пользователя</h1>
<p class="lead">CMDB — учёт рабочих мест, пользователей и техники с историей
изменений. Любая правка не стирает прежние данные: создаётся новая версия
записи, а старая остаётся в истории.</p>

<h2>1. Назначение</h2>
<ul>
  <li><b>Рабочие места</b> — точки размещения техники (кабинет, стол).</li>
  <li><b>Пользователи</b> — справочник пользователей; на него ссылаются
      рабочие места и выдача техники.</li>
  <li><b>Техника</b> — ПК, ноутбуки, принтеры, мониторы, телефоны.</li>
  <li><b>Связи</b> — какая техника стоит на рабочем месте и кому она выдана.</li>
</ul>
<p>Данные хранятся в SQLite-файле. Все изменения пишутся в журнал: кто, когда
и что изменил.</p>

<h2>2. Первый запуск и база данных</h2>
<ol>
  <li>При первом запуске приложение предлагает создать базу данных.</li>
  <li>Путь к файлу БД хранится в <code>config.json</code>. Если каталог с EXE
      доступен только для чтения, конфиг и журналы создаются в
      <code>%LOCALAPPDATA%\\CMDB</code>.</li>
  <li>Базу можно положить на сетевой ресурс (UNC-путь вида
      <code>\\\\server\\share\\cmdb.db</code>). В этом режиме приложение
      включает журнал SQLite <code>DELETE</code>, ждёт блокировки до 30 секунд
      и повторяет операцию при сообщении «database is locked».</li>
  <li>Одновременная работа нескольких пользователей с одним файлом
      поддерживается. Не открывайте один файл по разным сетевым путям и не
      копируйте его во время работы.</li>
  <li>Сменить базу можно из интерфейса: <b>«Файл → Сменить базу данных…»</b>
      (Ctrl+D). Там есть кнопки «Открыть тестовую БД» и «Пересоздать
      тестовую БД». Приложение перезапустится с выбранной базой.</li>
</ol>

<h2>3. Рабочие места</h2>
<p>Вкладка «Рабочие места» — список актуальных РМ.</p>
<ul>
  <li><b>Добавить</b> — код (например, <code>РМ-0101</code>), расположение,
      ответственный (выбирается из справочника пользователей) и статус.</li>
  <li><b>Изменить</b> — создаёт новую версию; прежняя остаётся в истории.</li>
  <li><b>Удалить</b> — закрывает версию и снимает с РМ всю технику.</li>
  <li><b>Карточка</b> (двойной клик) — реквизиты, размещённая техника,
      история. Из карточки размещают технику и выдают её пользователям.</li>
</ul>

<h2>4. Справочник пользователей</h2>
<p>Вкладка «Пользователи»: логин, ФИО, должность, подразделение, телефон,
почта, статус. Логин — уникальный ключ в нижнем регистре (латиница, цифры,
точка, дефис, подчёркивание).</p>
<ul>
  <li>При вводе рабочего места ответственный выбирается из выпадающего
      списка этого справочника.</li>
  <li>Карточка пользователя показывает его технику и рабочие места,
      где он ответственный.</li>
  <li>Удаление пользователя закрывает его выдачи и снимает его с рабочих
      мест — история сохраняется.</li>
</ul>

<h2>5. Техника</h2>
<p>Пять вкладок: «ПК», «Ноутбуки», «Принтеры», «Мониторы», «Телефоны».
Инвентарный номер уникален внутри своего типа. У ноутбука есть серийный
номер, у телефона — номер и IMEI, у монитора — диагональ.</p>
<p>Статусы: <b>Активен</b>, <b>В ремонте</b>, <b>На складе</b>,
<b>Списан</b>. Смена статуса — обычное изменение версии и попадает в историю.</p>

<h2>6. Связи: размещение и выдача</h2>
<p>Два независимых вида связи:</p>
<ol>
  <li><b>Размещение на рабочем месте</b> (вкладка «Связи»). На одном РМ может
      быть несколько устройств одного типа: два монитора, принтер и МФУ.
      Устройство стоит не более чем на одном РМ.</li>
  <li><b>Выдача пользователю</b> (вкладка «Выдача»). У пользователя может быть
      несколько устройств одного типа; одно устройство (сетевой принтер)
      можно выдать нескольким пользователям.</li>
</ol>
<p>Роль в выдаче: <b>Основной</b>, <b>Совместный доступ</b>,
<b>Ответственный</b>. Снятие связи не удаляет историю.</p>

<h2>7. Карточки и история</h2>
<p>Двойной клик по строке любой таблицы открывает карточку. Каждая вкладка
показывает только свои данные:</p>
<ul>
  <li><b>Реквизиты</b> — поля записи, статус, даты версии и автор.</li>
  <li><b>Пользователь</b> — ответственный и пользователи техники.</li>
  <li><b>Рабочее место</b> — размещение техники и рабочие места пользователя.</li>
  <li><b>История</b> — все версии записи и история принадлежности.</li>
</ul>
<p>Кнопка «Состояние на дату» в списке показывает, каким объект был в выбранный
момент. Кнопка «История» показывает все версии выбранной записи.</p>

<h2>8. Поиск</h2>
<p>Вкладка «Поиск» ищет по всем актуальным данным: коду РМ, ФИО, логину,
инвентарному номеру, модели, IP, серийному номеру, номеру телефона,
комментариям связей.
Двойной клик открывает карточку найденного объекта.</p>

<h2>9. Экспорт, импорт и журнал</h2>
<p>Кнопка «Экспорт» на вкладке сохраняет CSV (Excel, разделитель «;») или
XLSX и ODS. Кнопка «Импорт» (или меню «Файл → Импорт из CSV, Excel
или ODS…»)
загружает записи из файла. Первая строка файла — заголовки: подписи полей
(«Код РМ») или их имена (code). Приложение показывает предварительную
таблицу: какие строки готовы, а где ошибка.</p>
<p>Обязательные поля (код РМ, логин, инвентарный номер) нельзя оставлять
пустыми: такая строка не загружается, в последней колонке будет причина.
Если в файле нет колонок обязательных полей, появится предупреждение.
Строки с ошибками пропускаются, корректные загружаются после подтверждения.</p>
<p>Вкладка «Журнал изменений» показывает действия с фильтрами по объекту
и ключу; журнал тоже выгружается в CSV.</p>

<h2>10. Проверка согласованности</h2>
<p>Меню «Файл → Проверка согласованности» находит ссылки на отсутствующие
записи, дубли актуальных версий, РМ без ответственного. Запускайте её после
импорта или правок базы сторонними средствами.</p>

<h2>11. Совместная работа</h2>
<ul>
  <li>EXE можно запускать с сетевого диска несколькими пользователями.</li>
  <li>Каждое сохранение — короткая транзакция; конфликтов «последний
      перезаписал» нет, потому что версии не перезаписываются.</li>
  <li>Если два человека одновременно правят одну запись, второй увидит
      сообщение об ошибке уникальности и сможет повторить действие.</li>
  <li>Резервная копия базы создаётся не чаще одного раза в день рядом
      с файлом БД.</li>
</ul>

<h2>12. Горячие клавиши</h2>
<ul>
  <li><b>F1</b> — эта справка.</li>
  <li><b>F5</b> — обновить данные.</li>
  <li><b>Ctrl+F</b> — поиск.</li>
  <li><b>Ctrl+E</b> — экспорт текущей вкладки в CSV.</li>
  <li><b>Ctrl+Q</b> — выход.</li>
</ul>

<h2>13. Тестовая база</h2>
<p>В проекте есть <code>data/cmdb_test.db</code> с автогенерируемыми данными
(пользователи, рабочие места, техника, связи, история). Создать заново:</p>
<pre>python tools/make_test_db.py</pre>
<p>Открыть её: <code>python main.py --db data/cmdb_test.db</code>.</p>

<h2>14. Частые вопросы</h2>
<p><b>«Запись уже есть в актуальных данных»</b> — ключ занят. Откройте
историю: возможно, запись была удалена, тогда создайте новую с другим
номером или восстановите прежнюю правкой.</p>
<p><b>«database is locked»</b> — база занята другой программой. Закройте её;
приложение само повторит операцию.</p>
<p><b>Не видно изменений коллеги</b> — нажмите F5: списки читаются из БД при
каждом обновлении.</p>
"""


class HelpDialog(QDialog):
    """Справка: руководство и сведения о разработчике."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Справка — {APP_NAME}")
        self.resize(920, 680)
        self.setMinimumSize(720, 520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        self.tabs = ProjectTabWidget(self)
        self.tabs.addTab(self._build_guide(), "Руководство")
        self.tabs.addTab(self._build_developer(), "Разработчик")
        layout.addWidget(self.tabs, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Close, self)
        buttons.button(QDialogButtonBox.Close).setText("Закрыть")
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    # ------------------------------------------------------------------ #
    #  Вкладки
    # ------------------------------------------------------------------ #
    def _css(self) -> str:
        """Оформление текста под текущую тему."""
        accent = "#89b4fa" if style.is_dark() else "#1e66f5"
        text = "#cdd6f4" if style.is_dark() else "#333333"
        muted = "#a6adc8" if style.is_dark() else "#6a6a6a"
        code_bg = "#313244" if style.is_dark() else "#eef1f7"
        return f"""
        body {{ color: {text}; font-size: 13px; line-height: 1.5; }}
        h1 {{ color: {accent}; font-size: 22px; margin-bottom: 4px; }}
        h2 {{ color: {accent}; font-size: 16px; margin-top: 18px; }}
        p.lead {{ color: {muted}; font-size: 13px; }}
        code {{ background: {code_bg}; padding: 1px 4px; }}
        pre {{ background: {code_bg}; padding: 8px; }}
        li {{ margin-bottom: 4px; }}
        """

    def _build_guide(self) -> QWidget:
        """Вкладка «Руководство» с версией программы."""
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)

        version = QLabel(f"{APP_NAME} — версия {APP_VERSION}")
        version.setObjectName("hint")
        layout.addWidget(version)

        browser = QTextBrowser(page)
        browser.setOpenExternalLinks(True)
        browser.document().setDefaultStyleSheet(self._css())
        browser.setHtml(GUIDE_HTML)
        layout.addWidget(browser, 1)
        return page

    def _build_developer(self) -> QWidget:
        """Вкладка «Разработчик»: автор, контакты, репозиторий."""
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 20, 16, 12)
        layout.setSpacing(10)

        avatar = QLabel(page)
        avatar.setFixedSize(160, 160)
        avatar.setAlignment(Qt.AlignCenter)
        path = app_dir() / "assets" / "avatr.jpg"
        if path.exists():
            pixmap = QPixmap(str(path))
            avatar.setPixmap(
                pixmap.scaled(160, 160, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )
        else:  # pragma: no cover - файл есть в проекте
            avatar.setText("CMDB")
        layout.addWidget(avatar, 0, Qt.AlignHCenter)

        name = QLabel("Береговой Д. В.")
        name.setAlignment(Qt.AlignCenter)
        name.setObjectName("card_title")
        layout.addWidget(name)

        role = QLabel("Разработчик приложения CMDB")
        role.setAlignment(Qt.AlignCenter)
        role.setObjectName("hint")
        layout.addWidget(role)

        contacts = QLabel(page)
        contacts.setAlignment(Qt.AlignCenter)
        contacts.setTextInteractionFlags(Qt.TextSelectableByMouse)
        contacts.setOpenExternalLinks(True)
        contacts.setText(
            "<p>Telegram: <b>@BDV_80</b><br>"
            "Почта: <a href='mailto:beregovoid80@gmail.com'>beregovoid80@gmail.com</a><br>"
            "Репозиторий: "
            "<a href='https://github.com/neznamokto80-source/BO_API'>"
            "github.com/neznamokto80-source/BO_API</a></p>"
        )
        layout.addWidget(contacts)

        info = QLabel(page)
        info.setWordWrap(True)
        info.setObjectName("hint")
        info.setText(
            f"<p>{APP_NAME} {APP_VERSION} · ноябрь 2026</p>"
            "<p>Python 3, PyQt5, SQLite. Учёт с историей изменений "
            "(SCD Type 2), сетевой режим БД, выдача техники пользователям.</p>"
            "<p>Сторонние библиотеки: PyQt5 (интерфейс), openpyxl (экспорт "
            "в Excel, необязательно). Логотип и оформление — автора проекта.</p>"
        )
        info.setAlignment(Qt.AlignCenter)
        layout.addWidget(info)
        layout.addStretch(1)

        copyright_label = QLabel("© 2026 Береговой Д. В.")
        copyright_label.setAlignment(Qt.AlignCenter)
        copyright_label.setObjectName("hint")
        layout.addWidget(copyright_label)
        return page
