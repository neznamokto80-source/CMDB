from ui.dialogs.help_dialog import GUIDE_HTML, WEB_HTML


def test_help_mentions_acts():
    assert "Акты приёма-передачи" in GUIDE_HTML
    assert "АКТ-YYYY-NN" in GUIDE_HTML
    assert "Акт выдачи" in GUIDE_HTML
    assert "Акт возврата" in GUIDE_HTML
    assert "Последний акт" in GUIDE_HTML


def test_help_mentions_scanner_import():
    assert "Импорт файла сканера" in GUIDE_HTML
    assert "Все листы" in GUIDE_HTML
    assert "Обновлено" in GUIDE_HTML
    assert "Без изменений" in GUIDE_HTML
    assert "Ошибка" in GUIDE_HTML


def test_help_mentions_external_databases():
    assert "Внешние СУБД" in GUIDE_HTML
    assert "psycopg2" in GUIDE_HTML
    assert "oracledb" in GUIDE_HTML
    assert "ODBC" in GUIDE_HTML


def test_help_mentions_linux():
    assert "Linux и Astra Linux" in GUIDE_HTML
    assert "Linux" in WEB_HTML


def test_help_mentions_windows_web_service():
    assert "Веб-служба Windows" in GUIDE_HTML
    assert "Веб-служба Windows" in WEB_HTML or "Служба Windows" in WEB_HTML
