import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

import '../db/database_helper.dart';
import '../models/entry.dart';
import '../models/cmdb_exchange.dart';
import '../services/model_autofill.dart';
import '../utils/code_parser.dart';
import '../utils/validators.dart';
import 'day_list_screen.dart';
import 'summary_screen.dart';
import 'about_screen.dart';

class ScannerScreen extends StatefulWidget {
  const ScannerScreen({super.key});

  @override
  State<ScannerScreen> createState() => _ScannerScreenState();
}

class _ScannerScreenState extends State<ScannerScreen> {
  final MobileScannerController _controller = MobileScannerController(
    detectionSpeed: DetectionSpeed.normal,
    facing: CameraFacing.back,
  );

  String? _lastCode;
  bool _processing = false;
  bool _torchOn = false;

  Future<void> _handleCode(String code) async {
    if (_processing) return;
    final trimmed = code.trim();
    if (trimmed.isEmpty) return;
    if (Validators.isDuplicateConsecutive(_lastCode, trimmed)) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Уже в списке')),
        );
      }
      return;
    }

    _processing = true;
    try {
      final parsed = CodeParser.parse(trimmed);
      CmdbDevice? cmdb;
      try {
        cmdb = await DatabaseHelper.instance.findCmdbDevice(parsed.serialNumber);
        if (cmdb == null) {
          cmdb = await DatabaseHelper.instance.findCmdbDevice(trimmed);
        }
      } catch (_) {}
      final saved = await showDialog<bool>(
        context: context,
        barrierDismissible: false,
        builder: (ctx) => _ReviewEntryDialog(parsed: parsed, cmdbDevice: cmdb),
      );
      if (saved == true) {
        _lastCode = trimmed;
        HapticFeedback.lightImpact();
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text('Добавлено: $trimmed')),
          );
        }
      }
    } finally {
      await Future.delayed(const Duration(milliseconds: 800));
      _processing = false;
    }
  }

  Future<void> _manualInput() async {
    final controller = TextEditingController();
    final result = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Ввести код вручную'),
        content: TextField(
          controller: controller,
          autofocus: true,
          decoration: const InputDecoration(hintText: 'Серийный номер / код / ссылка'),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Отмена')),
          FilledButton(onPressed: () => Navigator.pop(ctx, controller.text), child: const Text('Разобрать')),
        ],
      ),
    );
    if (result != null && result.trim().isNotEmpty) {
      await _handleCode(result);
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Сканер'),
        actions: [
          IconButton(
            icon: Icon(_torchOn ? Icons.flash_on : Icons.flash_off),
            onPressed: () async {
              await _controller.toggleTorch();
              setState(() => _torchOn = !_torchOn);
            },
          ),
          PopupMenuButton<String>(
            onSelected: (v) {
              if (v == 'list') Navigator.push(context, MaterialPageRoute(builder: (_) => const DayListScreen()));
              if (v == 'summary') Navigator.push(context, MaterialPageRoute(builder: (_) => const SummaryScreen()));
              if (v == 'about') Navigator.push(context, MaterialPageRoute(builder: (_) => const AboutScreen()));
            },
            itemBuilder: (ctx) => const [
              PopupMenuItem(value: 'list', child: Text('Список за день')),
              PopupMenuItem(value: 'summary', child: Text('Итог')),
              PopupMenuItem(value: 'about', child: Text('О программе')),
            ],
          ),
        ],
      ),
      body: LayoutBuilder(
        builder: (context, constraints) {
          final size = constraints.biggest;
          final windowWidth = size.width * 0.72;
          final windowHeight = size.height * 0.22;
          final scanWindow = Rect.fromCenter(
            center: Offset(size.width / 2, size.height / 2),
            width: windowWidth,
            height: windowHeight,
          );

          return Stack(
            children: [
              MobileScanner(
                controller: _controller,
                scanWindow: scanWindow,
                onDetect: (capture) {
                  final barcodes = capture.barcodes;
                  if (barcodes.isEmpty) return;
                  final code = barcodes.first.rawValue;
                  if (code != null) _handleCode(code);
                },
              ),
              Positioned.fill(
                child: IgnorePointer(
                  child: CustomPaint(
                    painter: _ScanWindowPainter(scanWindow),
                  ),
                ),
              ),
              Positioned(
                top: (size.height / 2) + (windowHeight / 2) + 12,
                left: 0,
                right: 0,
                child: const Center(
                  child: Text(
                    'Наведите рамку на нужный код',
                    style: TextStyle(color: Colors.white, fontSize: 14),
                  ),
                ),
              ),
              Positioned(
                bottom: 24,
                left: 0,
                right: 0,
                child: Center(
                  child: FilledButton.icon(
                    onPressed: _manualInput,
                    icon: const Icon(Icons.keyboard),
                    label: const Text('Ввести вручную'),
                  ),
                ),
              ),
            ],
          );
        },
      ),
    );
  }
}

class _ScanWindowPainter extends CustomPainter {
  final Rect window;

  _ScanWindowPainter(this.window);

  @override
  void paint(Canvas canvas, Size size) {
    final overlay = Path()..addRect(Rect.fromLTWH(0, 0, size.width, size.height));
    final hole = Path()..addRRect(RRect.fromRectAndRadius(window, const Radius.circular(12)));
    final path = Path.combine(PathOperation.difference, overlay, hole);
    canvas.drawPath(path, Paint()..color = Colors.black.withValues(alpha: 0.45));

    final border = Paint()
      ..color = Colors.greenAccent
      ..style = PaintingStyle.stroke
      ..strokeWidth = 3;
    canvas.drawRRect(RRect.fromRectAndRadius(window, const Radius.circular(12)), border);
  }

  @override
  bool shouldRepaint(covariant _ScanWindowPainter oldDelegate) => oldDelegate.window != window;
}

class _ReviewEntryDialog extends StatefulWidget {
  final ParsedCode parsed;
  final CmdbDevice? cmdbDevice;

  const _ReviewEntryDialog({required this.parsed, this.cmdbDevice});

  @override
  State<_ReviewEntryDialog> createState() => _ReviewEntryDialogState();
}

class _ReviewEntryDialogState extends State<_ReviewEntryDialog> {
  late final TextEditingController _scanned;
  late final TextEditingController _serial;
  late final TextEditingController _model;
  late String? _prefix;
  late final TextEditingController _number;
  late final TextEditingController _resp;
  late final TextEditingController _room;
  late final TextEditingController _os;
  late final TextEditingController _ip;
  late final TextEditingController _host;
  late final TextEditingController _mac;

  CmdbDevice? get _cmdb => widget.cmdbDevice;

  @override
  void initState() {
    super.initState();
    _scanned = TextEditingController(text: widget.parsed.scannedCode);
    final cmdb = _cmdb;
    _serial = TextEditingController(text: (cmdb?.serialNo != null && cmdb!.serialNo!.trim().isNotEmpty) ? cmdb.serialNo! : widget.parsed.serialNumber);
    _model = TextEditingController(text: (cmdb?.model != null && cmdb!.model!.trim().isNotEmpty) ? cmdb.model! : widget.parsed.model);
    _prefix = widget.parsed.suggestedPrefix;
    if (_prefix == null && cmdb != null) {
      final inv = cmdb.inventoryNo ?? '';
      if (inv.contains('-')) {
        final p = inv.split('-').first;
        if (Validators.inventoryPrefixes.contains(p)) _prefix = p;
      }
    }
    String numberText = '';
    if (cmdb?.inventoryNo != null && cmdb!.inventoryNo!.contains('-')) {
      numberText = cmdb.inventoryNo!.split('-').last;
    }
    _number = TextEditingController(text: numberText);
    _resp = TextEditingController(text: cmdb?.owner ?? '');
    _room = TextEditingController(text: cmdb?.cabinet ?? '');
    _os = TextEditingController(text: cmdb?.os ?? '');
    _ip = TextEditingController(text: cmdb?.ip ?? '');
    _host = TextEditingController(text: cmdb?.name ?? '');
    _mac = TextEditingController(text: Validators.formatMac(cmdb?.mac ?? ''));
  }

  @override
  void dispose() {
    _scanned.dispose();
    _serial.dispose();
    _model.dispose();
    _number.dispose();
    _resp.dispose();
    _room.dispose();
    _os.dispose();
    _ip.dispose();
    _host.dispose();
    _mac.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    final prefix = _prefix;
    final number = _number.text.trim();
    if (!Validators.isValidInventoryNumber(prefix ?? '', number)) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Неверный инвентарный номер')),
      );
      return;
    }
    final ip = _ip.text.trim();
    if (ip.isNotEmpty && !Validators.isValidIp(ip)) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Неверный формат IP')),
      );
      return;
    }
    final cmdb = _cmdb;
    String cpu = cmdb?.cpu ?? '';
    int? diskGb = cmdb?.diskGb;
    String manufactureDate = cmdb?.manufactureDate ?? '';
    String warrantyUntil = cmdb?.warrantyUntil ?? '';
    final modelName = _model.text.trim();
    if (modelName.isNotEmpty) {
      final m = await DatabaseHelper.instance.getCmdbModelByName(modelName);
      if (m != null) {
        final fields = <String, String?>{
          'cpu': cpu,
          'disk_gb': diskGb?.toString(),
          'manufacture_date': manufactureDate,
          'warranty_until': warrantyUntil,
        };
        final filled = ModelAutofill.apply(m, fields);
        cpu = filled['cpu'] ?? cpu;
        final d = filled['disk_gb'];
        if (d != null && d.trim().isNotEmpty) diskGb = int.tryParse(d);
        manufactureDate = filled['manufacture_date'] ?? manufactureDate;
        warrantyUntil = filled['warranty_until'] ?? warrantyUntil;
      }
    }

    final mac = Validators.formatMac(_mac.text);
    if (!Validators.isValidMac(_mac.text.trim())) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Неверный формат MAC')),
      );
      return;
    }
    final entry = Entry(
      scannedCode: _scanned.text.trim(),
      serialNumber: _serial.text.trim(),
      model: modelName,
      inventoryNumber: Validators.buildInventoryNumber(prefix ?? '', number),
      responsible: _resp.text.trim(),
      room: _room.text.trim(),
      os: _os.text.trim(),
      ip: ip,
      hostname: _host.text.trim(),
      mac: mac,
      cpu: cpu,
      ramGb: cmdb?.ramGb,
      diskGb: diskGb,
      location: cmdb?.location ?? '',
      department: '',
      status: cmdb?.status ?? '',
      comment: cmdb?.comment ?? '',
      manufactureDate: manufactureDate,
      warrantyUntil: warrantyUntil,
      cmdbDeviceId: cmdb?.id,
      validFrom: cmdb?.validFrom,
    );
    await DatabaseHelper.instance.insertEntry(entry);
    if (!mounted) return;
    Navigator.pop(context, true);
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Проверка распознанных данных'),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(
              controller: _scanned,
              readOnly: true,
              decoration: const InputDecoration(labelText: 'Сканированный код'),
            ),
            TextField(
              controller: _serial,
              decoration: const InputDecoration(labelText: 'Серийный номер'),
            ),
            TextField(
              controller: _model,
              decoration: const InputDecoration(labelText: 'Модель'),
            ),
            Row(
              children: [
                Expanded(
                  child: DropdownButtonFormField<String>(
                    initialValue: _prefix,
                    decoration: const InputDecoration(labelText: 'Префикс'),
                    items: Validators.inventoryPrefixes
                        .map((p) => DropdownMenuItem(value: p, child: Text(p)))
                        .toList(),
                    onChanged: (v) => setState(() => _prefix = v),
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: TextField(
                    controller: _number,
                    keyboardType: TextInputType.number,
                    decoration: const InputDecoration(labelText: 'Инвентарный номер'),
                  ),
                ),
              ],
            ),
            TextField(controller: _resp, decoration: const InputDecoration(labelText: 'Ответственный')),
            TextField(controller: _room, decoration: const InputDecoration(labelText: 'Кабинет')),
            TextField(controller: _os, decoration: const InputDecoration(labelText: 'ОС')),
            TextField(
              controller: _ip,
              decoration: const InputDecoration(labelText: 'IP'),
              onChanged: (v) {
                final f = Validators.formatIp(v);
                if (f != v) {
                  _ip.value = TextEditingValue(
                    text: f,
                    selection: TextSelection.collapsed(offset: f.length),
                  );
                }
              },
            ),
            TextField(controller: _host, decoration: const InputDecoration(labelText: 'Имя хоста')),
            TextField(
              controller: _mac,
              keyboardType: TextInputType.visiblePassword,
              autocorrect: false,
              enableSuggestions: false,
              textCapitalization: TextCapitalization.characters,
              decoration: const InputDecoration(labelText: 'MAC', hintText: 'AA:BB:CC:DD:EE:FF'),
              onChanged: (v) {
                final f = Validators.formatMac(v);
                if (f != v) {
                  _mac.value = TextEditingValue(
                    text: f,
                    selection: TextSelection.collapsed(offset: f.length),
                  );
                }
              },
            ),
            if (_cmdb != null)
              const Padding(
                padding: EdgeInsets.only(top: 8),
                child: Text('Найдено в базе CMDB', style: TextStyle(color: Colors.green)),
              ),
          ],
        ),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Отмена')),
        FilledButton(onPressed: _save, child: const Text('Сохранить')),
      ],
    );
  }
}