import 'dart:convert';
import 'dart:isolate';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import '../db/database_helper.dart';
import '../models/device.dart';
import '../models/cmdb_exchange.dart';
import '../services/device_cmdb_mapper.dart';
import '../services/device_import_service.dart';
import '../services/device_export_service.dart';
import '../services/device_xlsx_import_service.dart';
import '../services/export_file_service.dart';
import '../services/export_service.dart';
import 'device_scan_screen.dart';
import 'device_detail_screen.dart';
import '../widgets/device_card.dart';

class TechScreen extends StatefulWidget {
  const TechScreen({super.key});

  @override
  State<TechScreen> createState() => _TechScreenState();
}

class _TechScreenState extends State<TechScreen> {
  List<Device> _devices = [];
  String _query = '';
  String _type = 'ALL';
  final TextEditingController _searchCtrl = TextEditingController();

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _searchCtrl.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    final list = await DatabaseHelper.instance.getDevices(query: _query, type: _type);
    if (!mounted) return;
    setState(() => _devices = list);
  }

  Future<void> _scan() async {
    final code = await Navigator.push<String?>(
      context,
      MaterialPageRoute(builder: (_) => const DeviceScanScreen()),
    );
    if (code == null || code.trim().isEmpty) return;
    final found = await DatabaseHelper.instance.findDeviceBySerialOrInventoryOrMac(code.trim());
    if (!mounted) return;
    if (found != null) {
      await Navigator.push(
        context,
        MaterialPageRoute(builder: (_) => DeviceDetailScreen(device: found)),
      );
    } else {
      final create = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: const Text('Устройство не найдено'),
          content: Text('Создать новое устройство с номером $code?'),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Отмена')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Создать')),
          ],
        ),
      );
      if (create == true && mounted) {
        await Navigator.push(
          context,
          MaterialPageRoute(builder: (_) => DeviceDetailScreen(initialSerial: code.trim())),
        );
      }
    }
    _load();
  }

  Future<void> _add() async {
    await Navigator.push(
      context,
      MaterialPageRoute(builder: (_) => const DeviceDetailScreen()),
    );
    _load();
  }

  Future<void> _importCmdb() async {
    final files = await FilePicker.pickFiles(type: FileType.any);
    if (files.isEmpty) return;
    final pf = files.first;
    String text;
    try {
      final bytes = await pf.readAsBytes();
      text = utf8.decode(bytes);
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Не удалось прочитать файл: $e')),
      );
      return;
    }
    try {
      final parsed = CmdbExchangeFile.parse(text);
      await DatabaseHelper.instance.replaceCmdbBase(parsed.dictionaries, parsed.devices);
      final existing = await DatabaseHelper.instance.getDevices();
      final incoming = parsed.devices.map(DeviceCmdbMapper.fromCmdbDevice).toList();
      final merged = DeviceImportService.mergeDevices(existing, incoming);
      for (final d in merged) {
        if (d.id == null) {
          await DatabaseHelper.instance.insertDevice(d);
        } else {
          final cur = await DatabaseHelper.instance.getDevice(d.id!);
          if (cur != null) {
            await DatabaseHelper.instance.updateDevice(d);
          } else {
            await DatabaseHelper.instance.insertDevice(d.copyWith(id: null));
          }
        }
      }
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Загружено из CMDB: ${parsed.devices.length} записей')),
      );
      _load();
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Ошибка разбора файла: $e')),
      );
    }
  }

  Future<void> _importExcel() async {
    List<PlatformFile> picked;
    try {
      picked = await FilePicker.pickFiles(type: FileType.any);
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Не удалось открыть выбор файла: $e')),
      );
      return;
    }
    if (picked.isEmpty) return;
    final pf = picked.first;
    Uint8List bytes;
    try {
      bytes = await pf.readAsBytes();
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Не удалось прочитать файл: $e')),
      );
      return;
    }

    if (bytes.length < 4) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Файл слишком мал или повреждён')),
      );
      return;
    }
    final isOle2 = bytes.length >= 4 && bytes[0] == 0xD0 && bytes[1] == 0xCF && bytes[2] == 0x11 && bytes[3] == 0xE0;
    final isZip = bytes.length >= 4 && bytes[0] == 0x50 && bytes[1] == 0x4B && bytes[2] == 0x03 && bytes[3] == 0x04;
    final sample = bytes.length > 512 ? bytes.sublist(0, 512) : bytes;
    final isText = !sample.contains(0);
    if (!isOle2 && !isZip && !isText) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Неподдерживаемый формат. Поддерживаются: csv, xlsx, xls, xlsb, ods')),
      );
      return;
    }

    XlsxImportData data;
    try {
      data = await _readXlsxWithProgress(bytes);
    } catch (e) {
      if (!mounted) return;
      XlsxHeaderInfo info;
      try {
        info = await _inspectXlsxWithProgress(bytes);
      } catch (e2) {
        if (!mounted) return;
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              'Ошибка разбора Excel: ${DeviceXlsxImportService.describeError(e2)}',
            ),
          ),
        );
        return;
      }
      final mapping = await _showXlsxColumnMapping(info.headers, info.autoMapping);
      if (mapping == null || !mounted) return;
      try {
        data = await _readXlsxWithProgress(bytes, columnMap: mapping);
      } catch (e2) {
        if (!mounted) return;
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              'Ошибка разбора Excel: ${DeviceXlsxImportService.describeError(e2)}',
            ),
          ),
        );
        return;
      }
    }
    if (!mounted) return;

    final existing = await DatabaseHelper.instance.getDevices();
    int added = 0;
    int updated = 0;
    for (final inc in data.devices) {
      final match = existing.any((d) {
        final serialMatch = inc.serialNumber.trim().isNotEmpty &&
            d.serialNumber.trim() == inc.serialNumber.trim();
        final invMatch = inc.inventoryNumber.trim().isNotEmpty &&
            d.inventoryNumber.trim() == inc.inventoryNumber.trim();
        return serialMatch || invMatch;
      });
      if (match) {
        updated++;
      } else {
        added++;
      }
    }

    if (!mounted) return;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Импорт из Excel'),
        content: Text(
          'Найдено записей: ${data.devices.length}\n'
          'Добавится: $added\n'
          'Обновится: $updated\n'
          'Пропущено строк: ${data.skippedRows}\n\n'
          'Загрузить эти устройства в «Технику»?',
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Отмена')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Загрузить')),
        ],
      ),
    );
    if (ok != true || !mounted) return;

    try {
      final merged = DeviceImportService.mergeDevices(existing, data.devices);
      for (final d in merged) {
        if (d.id == null) {
          await DatabaseHelper.instance.insertDevice(d);
        } else {
          final cur = await DatabaseHelper.instance.getDevice(d.id!);
          if (cur != null) {
            await DatabaseHelper.instance.updateDevice(d);
          } else {
            await DatabaseHelper.instance.insertDevice(d.copyWith(id: null));
          }
        }
      }
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            'Загружено из Excel: добавлено $added, обновлено $updated, пропущено ${data.skippedRows}',
          ),
        ),
      );
      _load();
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Не удалось загрузить из Excel: $e')),
      );
    }
  }

  Future<XlsxImportData> _readXlsxWithProgress(
    Uint8List bytes, {
    Map<String, int>? columnMap,
  }) async {
    final progress = ValueNotifier<int>(0);
    showDialog<void>(
      context: context,
      barrierDismissible: false,
      builder: (ctx) => AlertDialog(
        title: const Text('Чтение таблицы'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const CircularProgressIndicator(),
            const SizedBox(height: 12),
            ValueListenableBuilder<int>(
              valueListenable: progress,
              builder: (_, value, __) => Text('Прочитано строк: $value'),
            ),
          ],
        ),
      ),
    );
    try {
      final result = columnMap == null
          ? await DeviceXlsxImportService.parseBytesAsync(
              bytes,
              onProgress: (n) => progress.value = n,
            )
          : await DeviceXlsxImportService.parseBytesAsync(
              bytes,
              columnMap: columnMap,
              onProgress: (n) => progress.value = n,
            );
      if (mounted) {
        Navigator.of(context, rootNavigator: true).pop();
      }
      return result;
    } catch (e) {
      if (mounted) {
        Navigator.of(context, rootNavigator: true).pop();
      }
      rethrow;
    } finally {
      progress.dispose();
    }
  }

  Future<XlsxHeaderInfo> _inspectXlsxWithProgress(Uint8List bytes) async {
    final progress = ValueNotifier<int>(0);
    showDialog<void>(
      context: context,
      barrierDismissible: false,
      builder: (ctx) => AlertDialog(
        title: const Text('Чтение заголовков'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const CircularProgressIndicator(),
            const SizedBox(height: 12),
            ValueListenableBuilder<int>(
              valueListenable: progress,
              builder: (_, value, __) => Text('Прочитано строк: $value'),
            ),
          ],
        ),
      ),
    );
    try {
      final result = await DeviceXlsxImportService.inspectAsync(
        bytes,
        onProgress: (n) => progress.value = n,
      );
      if (mounted) {
        Navigator.of(context, rootNavigator: true).pop();
      }
      return result;
    } catch (e) {
      if (mounted) {
        Navigator.of(context, rootNavigator: true).pop();
      }
      rethrow;
    } finally {
      progress.dispose();
    }
  }

  Future<Map<String, int>?> _showXlsxColumnMapping(
    List<String> headers,
    Map<String, int> autoMapping,
  ) async {
    final selected = <String, int?>{};
    for (final f in DeviceXlsxImportService.fields) {
      selected[f] = autoMapping[f];
    }
    return showDialog<Map<String, int>>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setState) => AlertDialog(
          title: const Text('Сопоставление колонок Excel'),
          content: SizedBox(
            width: double.maxFinite,
            child: SingleChildScrollView(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Text('Заголовки файла:'),
                  const SizedBox(height: 4),
                  for (int i = 0; i < headers.length; i++)
                    Text('${i + 1}. ${headers[i].isEmpty ? '(пусто)' : headers[i]}'),
                  const Divider(),
                  for (final f in DeviceXlsxImportService.fields)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 8),
                      child: DropdownButtonFormField<int?>(
                        value: selected[f],
                        decoration: InputDecoration(
                          labelText: DeviceXlsxImportService.fieldLabels[f],
                          border: const OutlineInputBorder(),
                        ),
                        items: [
                          const DropdownMenuItem<int?>(value: null, child: Text('— не использовать —')),
                          for (int i = 0; i < headers.length; i++)
                            DropdownMenuItem<int?>(
                              value: i,
                              child: Text('${i + 1}. ${headers[i].isEmpty ? '(пусто)' : headers[i]}'),
                            ),
                        ],
                        onChanged: (v) => setState(() => selected[f] = v),
                      ),
                    ),
                ],
              ),
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text('Отмена'),
            ),
            FilledButton(
              onPressed: () {
                if (selected.values.every((v) => v == null)) {
                  ScaffoldMessenger.of(context).showSnackBar(
                    const SnackBar(content: Text('Выберите хотя бы одну колонку')),
                  );
                  return;
                }
                final map = <String, int>{};
                selected.forEach((k, v) {
                  if (v != null) map[k] = v;
                });
                Navigator.pop(ctx, map);
              },
              child: const Text('Загрузить'),
            ),
          ],
        ),
      ),
    );
  }

  void _snack(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(message), duration: const Duration(seconds: 5)),
    );
  }

  Future<T> _runWithProgress<T>(String message, Future<T> Function() task) async {
    showDialog<void>(
      context: context,
      barrierDismissible: false,
      builder: (_) => AlertDialog(
        content: Row(
          children: [
            const CircularProgressIndicator(),
            const SizedBox(width: 16),
            Expanded(child: Text(message)),
          ],
        ),
      ),
    );
    try {
      return await task();
    } finally {
      if (mounted) Navigator.of(context, rootNavigator: true).pop();
    }
  }

  Future<void> _exportCmdb() async {
    final devices = await DatabaseHelper.instance.getDevices();
    if (devices.isEmpty) {
      _snack('Нет устройств для выгрузки');
      return;
    }
    final now = DateTime.now();
    try {
      final json = await _runWithProgress(
        'Формирование файла…',
        () => Isolate.run(() => DeviceExportService.buildExportJson(devices, now)),
      );
      final result = await ExportFileService.saveBytes(
        fileName: ExportFileService.cmdbFileName(now),
        bytes: Uint8List.fromList(utf8.encode(json)),
        mimeType: ExportFileService.mimeJson,
        dialogTitle: 'Сохранить выгрузку для CMDB',
      );
      _snack(result.userMessage);
      if (result.isSuccess) {
        await DatabaseHelper.instance.markDevicesExported(
          devices.where((d) => d.id != null).map((d) => d.id!).toList(),
        );
        if (!mounted) return;
        _load();
      }
    } catch (e) {
      _snack('Не удалось выгрузить для CMDB: $e');
    }
  }

  Future<void> _exportCsv() async {
    final devices = await DatabaseHelper.instance.getDevices();
    if (devices.isEmpty) {
      _snack('Нет устройств для экспорта');
      return;
    }
    final now = DateTime.now();
    try {
      final csv = await _runWithProgress(
        'Формирование файла…',
        () => Isolate.run(() => ExportService.generateCsvDevices(devices)),
      );
      final result = await ExportFileService.saveBytes(
        fileName: ExportFileService.deviceFileName(now, 'csv'),
        bytes: Uint8List.fromList(utf8.encode(csv)),
        mimeType: ExportFileService.mimeCsv,
        dialogTitle: 'Сохранить CSV',
      );
      _snack(result.userMessage);
    } catch (e) {
      _snack('Не удалось экспортировать CSV: $e');
    }
  }

  Future<void> _exportXlsx() async {
    final devices = await DatabaseHelper.instance.getDevices();
    if (devices.isEmpty) {
      _snack('Нет устройств для экспорта');
      return;
    }
    final now = DateTime.now();
    try {
      final raw = await _runWithProgress(
        'Формирование файла…',
        () => Isolate.run(() => ExportService.generateXlsxDevices(devices)),
      );
      final result = await ExportFileService.saveBytes(
        fileName: ExportFileService.deviceFileName(now, 'xlsx'),
        bytes: Uint8List.fromList(raw),
        mimeType: ExportFileService.mimeXlsx,
        dialogTitle: 'Сохранить XLSX',
      );
      _snack(result.userMessage);
    } catch (e) {
      _snack('Не удалось экспортировать XLSX: $e');
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final hasFilter = _query.trim().isNotEmpty || _type != 'ALL';
    return Scaffold(
      appBar: AppBar(
        title: const Text('Техника'),
        actions: [
          IconButton(icon: const Icon(Icons.qr_code_scanner), onPressed: _scan, tooltip: 'Сканировать'),
          IconButton(icon: const Icon(Icons.add), onPressed: _add, tooltip: 'Добавить'),
          PopupMenuButton<String>(
            onSelected: (v) {
              if (v == 'import') _importCmdb();
              if (v == 'import_xlsx') _importExcel();
              if (v == 'export_cmdb') _exportCmdb();
              if (v == 'export_csv') _exportCsv();
              if (v == 'export_xlsx') _exportXlsx();
            },
            itemBuilder: (ctx) => const [
              PopupMenuItem(value: 'import', child: Text('Загрузить из CMDB')),
              PopupMenuItem(value: 'import_xlsx', child: Text('Загрузить из Excel')),
              PopupMenuItem(value: 'export_cmdb', child: Text('Выгрузить для CMDB')),
              PopupMenuItem(value: 'export_csv', child: Text('Экспорт CSV')),
              PopupMenuItem(value: 'export_xlsx', child: Text('Экспорт XLSX')),
            ],
          ),
        ],
      ),
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
            child: Row(
              children: [
                Container(
                  width: 44,
                  height: 44,
                  decoration: BoxDecoration(
                    color: scheme.primaryContainer,
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: Icon(
                    Icons.inventory_2_outlined,
                    color: scheme.onPrimaryContainer,
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        'Мини-CMDB',
                        style: Theme.of(context)
                            .textTheme
                            .titleLarge
                            ?.copyWith(fontWeight: FontWeight.w700),
                      ),
                      Text(
                        hasFilter
                            ? 'Найдено: ${_devices.length}'
                            : 'Всего устройств: ${_devices.length}',
                        style: Theme.of(context)
                            .textTheme
                            .bodySmall
                            ?.copyWith(color: scheme.onSurfaceVariant),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
            child: TextField(
              controller: _searchCtrl,
              textInputAction: TextInputAction.search,
              decoration: InputDecoration(
                hintText: 'Модель, серийный номер, кабинет…',
                prefixIcon: const Icon(Icons.search),
                suffixIcon: _query.trim().isEmpty
                    ? null
                    : IconButton(
                        icon: const Icon(Icons.clear),
                        tooltip: 'Очистить',
                        onPressed: () {
                          _searchCtrl.clear();
                          setState(() => _query = '');
                          _load();
                        },
                      ),
                filled: true,
                border: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(14),
                  borderSide: BorderSide.none,
                ),
              ),
              onChanged: (v) {
                setState(() => _query = v);
                _load();
              },
            ),
          ),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 4),
            child: Row(
              children: [
                for (final t in const ['ALL', 'PC', 'LT', 'MON', 'PH', 'PRN'])
                  Padding(
                    padding: const EdgeInsets.only(right: 8),
                    child: ChoiceChip(
                      avatar: Icon(
                        t == 'ALL' ? Icons.apps : DeviceCard.iconForType(t),
                        size: 18,
                      ),
                      label: Text(_typeLabel(t)),
                      selected: _type == t,
                      onSelected: (_) {
                        setState(() => _type = t);
                        _load();
                      },
                    ),
                  ),
              ],
            ),
          ),
          Expanded(
            child: _devices.isEmpty
                ? Center(
                    child: Padding(
                      padding: const EdgeInsets.all(24),
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(
                            hasFilter
                                ? Icons.search_off
                                : Icons.inventory_2_outlined,
                            size: 56,
                            color: scheme.onSurfaceVariant,
                          ),
                          const SizedBox(height: 12),
                          Text(
                            hasFilter ? 'Ничего не найдено' : 'Нет устройств',
                            style: Theme.of(context).textTheme.titleMedium,
                          ),
                          const SizedBox(height: 4),
                          Text(
                            hasFilter
                                ? 'Измените запрос или выберите другой тип.'
                                : 'Нажмите +, чтобы добавить устройство, или загрузите базу.',
                            textAlign: TextAlign.center,
                            style: Theme.of(context)
                                .textTheme
                                .bodySmall
                                ?.copyWith(color: scheme.onSurfaceVariant),
                          ),
                        ],
                      ),
                    ),
                  )
                : ListView.builder(
                    padding: const EdgeInsets.only(top: 4, bottom: 16),
                    itemCount: _devices.length,
                    itemBuilder: (ctx, i) {
                      final d = _devices[i];
                      return DeviceCard(
                        device: d,
                        onTap: () async {
                          await Navigator.push(
                            context,
                            MaterialPageRoute(
                              builder: (_) => DeviceDetailScreen(device: d),
                            ),
                          );
                          _load();
                        },
                      );
                    },
                  ),
          ),
        ],
      ),
    );
  }

  String _typeLabel(String t) {
    switch (t) {
      case 'ALL':
        return 'Все';
      case 'PC':
        return 'ПК';
      case 'LT':
        return 'Ноутбук';
      case 'MON':
        return 'Монитор';
      case 'PH':
        return 'Телефон';
      case 'PRN':
        return 'Принтер';
      default:
        return t;
    }
  }
}