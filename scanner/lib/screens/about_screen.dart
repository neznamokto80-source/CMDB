import 'package:flutter/material.dart';

class AboutScreen extends StatelessWidget {
  const AboutScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('О программе')),
      body: Padding(
        padding: const EdgeInsets.all(16),
        child: ListView(
          children: const [
            Text('CMDB Сканер', style: TextStyle(fontSize: 22, fontWeight: FontWeight.bold)),
            SizedBox(height: 8),
            Text('Версия: 1.3.0 (сборка 5)'),
            SizedBox(height: 16),
            Text('Офлайн Android-приложение для учёта оборудования. '
                'Сканирует коды, заполняет серийный номер и модель, '
                'позволяет вручную ввести инвентарный номер и другие поля, '
                'ведёт список за день и экспортирует данные в CSV/XLSX. '
                'Поддерживает обмен с CMDB через файлы .cmdb.json.'),
            SizedBox(height: 16),
            Text('Список изменений', style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
            SizedBox(height: 8),
            Text('1.3.0:'),
            Text('• Загрузка базы CMDB из файла .cmdb.json.'),
            Text('• Поиск карточки по серийному/инвентарному номеру при сканировании.'),
            Text('• Автоподстановка полей по модели.'),
            Text('• Выгрузка правок обратно в CMDB.'),
            Text('• Хранение MAC-адреса без редактирования.'),
            SizedBox(height: 8),
            Text('1.2.1:'),
            Text('• Автоопределение типа устройства и модели.'),
            Text('• Рамка-прицел при сканировании.'),
            Text('• Разбор ссылки монитора на модель и серийный номер.'),
            Text('• Проверка распознанных полей перед сохранением.'),
            Text('• Префикс PRN для принтеров и МФУ.'),
            Text('• Раздельные поля серийного и инвентарного номеров.'),
            SizedBox(height: 8),
            Text('1.2.0:'),
            Text('• Выбор префикса инвентарного номера PC, LT, MON, PH.'),
            Text('• Миграция старых данных SQLite.'),
            SizedBox(height: 8),
            Text('1.1.0:'),
            Text('• Разделение сканированного кода и серийного номера.'),
            SizedBox(height: 8),
            Text('1.0.0:'),
            Text('• Первый выпуск сканера.'),
          ],
        ),
      ),
    );
  }
}
