import 'package:flutter/material.dart';
import '../db/database_helper.dart';
import '../models/device.dart';
import '../utils/validators.dart';
import 'device_scan_screen.dart';

class DeviceDetailScreen extends StatefulWidget {
  final Device? device;
  final String? initialSerial;

  const DeviceDetailScreen({super.key, this.device, this.initialSerial});

  @override
  State<DeviceDetailScreen> createState() => _DeviceDetailScreenState();
}

class _DeviceDetailScreenState extends State<DeviceDetailScreen> {
  late String _type;
  late final TextEditingController _model;
  late final TextEditingController _serial;
  late String? _prefix;
  late final TextEditingController _number;
  late final TextEditingController _resp;
  late final TextEditingController _room;
  late final TextEditingController _os;
  late final TextEditingController _ip;
  late final TextEditingController _host;
  late final TextEditingController _manufacture;
  late final TextEditingController _comment;
  late final TextEditingController _mac;

  List<String> _modelHints = [];
  List<String> _responsibleHints = [];
  List<String> _roomHints = [];

  @override
  void initState() {
    super.initState();
    final d = widget.device;
    _type = d?.type ?? 'PC';
    _model = TextEditingController(text: d?.model ?? '');
    _serial = TextEditingController(text: d?.serialNumber ?? widget.initialSerial ?? '');
    final inv = d?.inventoryNumber ?? '';
    final parts = inv.split('-');
    if (parts.length == 2 && Validators.inventoryPrefixes.contains(parts[0])) {
      _prefix = parts[0];
      _number = TextEditingController(text: parts[1]);
    } else {
      _prefix = null;
      _number = TextEditingController(text: inv);
    }
    _resp = TextEditingController(text: d?.responsible ?? '');
    _room = TextEditingController(text: d?.room ?? '');
    _os = TextEditingController(text: d?.os ?? '');
    _ip = TextEditingController(text: d?.ip ?? '');
    _host = TextEditingController(text: d?.hostname ?? '');
    _manufacture = TextEditingController(text: d?.manufactureDate ?? '');
    _comment = TextEditingController(text: d?.comment ?? '');
    _mac = TextEditingController(text: Validators.formatMac(d?.mac ?? ''));
    _loadHints();
  }

  Future<void> _loadHints() async {
    final models = await DatabaseHelper.instance.getCmdbModelNames();
    final deviceModels = await DatabaseHelper.instance.distinctDeviceValues('model');
    final users = await DatabaseHelper.instance.getCmdbUsers();
    final deviceUsers = await DatabaseHelper.instance.distinctDeviceValues('responsible');
    final rooms = await DatabaseHelper.instance.getCmdbRooms();
    final deviceRooms = await DatabaseHelper.instance.distinctDeviceValues('room');
    if (!mounted) return;
    setState(() {
      _modelHints = {...models, ...deviceModels}.toList()..sort();
      _responsibleHints = {...users, ...deviceUsers}.toList()..sort();
      _roomHints = {...rooms, ...deviceRooms}.toList()..sort();
    });
  }

  @override
  void dispose() {
    _model.dispose();
    _serial.dispose();
    _number.dispose();
    _resp.dispose();
    _room.dispose();
    _os.dispose();
    _ip.dispose();
    _host.dispose();
    _manufacture.dispose();
    _comment.dispose();
    _mac.dispose();
    super.dispose();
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
      Navigator.pushReplacement(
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
        Navigator.pushReplacement(
          context,
          MaterialPageRoute(builder: (_) => DeviceDetailScreen(initialSerial: code.trim())),
        );
      }
    }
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
    final mac = Validators.formatMac(_mac.text);
    if (!Validators.isValidMac(_mac.text.trim())) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Неверный формат MAC')),
      );
      return;
    }
    final device = (widget.device ?? Device()).copyWith(
      type: _type,
      model: _model.text.trim(),
      serialNumber: _serial.text.trim(),
      inventoryNumber: Validators.buildInventoryNumber(prefix ?? '', number),
      responsible: _resp.text.trim(),
      room: _room.text.trim(),
      os: _os.text.trim(),
      ip: ip,
      hostname: _host.text.trim(),
      mac: mac,
      manufactureDate: _manufacture.text.trim(),
      comment: _comment.text.trim(),
    );
    if (widget.device == null) {
      await DatabaseHelper.instance.insertDevice(device);
    } else {
      await DatabaseHelper.instance.updateDevice(device.copyWith(id: widget.device!.id));
    }
    if (!mounted) return;
    Navigator.pop(context, true);
  }

  Future<void> _delete() async {
    final d = widget.device;
    if (d?.id == null) return;
    final confirm = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Удалить устройство?'),
        content: const Text('Действие нельзя отменить.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Отмена')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Удалить')),
        ],
      ),
    );
    if (confirm != true) return;
    await DatabaseHelper.instance.deleteDevice(d!.id!);
    if (!mounted) return;
    Navigator.pop(context, true);
  }

  Widget _autoField(String label, TextEditingController ctrl, List<String> hints) {
    return Autocomplete<String>(
      initialValue: TextEditingValue(text: ctrl.text),
      optionsBuilder: (value) {
        final q = value.text.toLowerCase();
        return hints.where((h) => h.toLowerCase().contains(q));
      },
      onSelected: (v) => ctrl.text = v,
      fieldViewBuilder: (ctx, textCtrl, focusNode, onSubmit) {
        textCtrl.text = ctrl.text;
        textCtrl.addListener(() => ctrl.text = textCtrl.text);
        return TextField(
          controller: textCtrl,
          focusNode: focusNode,
          decoration: InputDecoration(labelText: label),
        );
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Text(widget.device == null ? 'Новое устройство' : 'Карточка устройства'),
        actions: [
          IconButton(icon: const Icon(Icons.qr_code_scanner), onPressed: _scan, tooltip: 'Сканировать'),
          if (widget.device != null)
            IconButton(icon: const Icon(Icons.delete_outline), onPressed: _delete, tooltip: 'Удалить'),
        ],
      ),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(16),
        child: Column(
          children: [
            DropdownButtonFormField<String>(
              initialValue: _type,
              decoration: const InputDecoration(labelText: 'Тип'),
              items: const [
                DropdownMenuItem(value: 'PC', child: Text('ПК')),
                DropdownMenuItem(value: 'LT', child: Text('Ноутбук')),
                DropdownMenuItem(value: 'MON', child: Text('Монитор')),
                DropdownMenuItem(value: 'PH', child: Text('Телефон')),
                DropdownMenuItem(value: 'PRN', child: Text('Принтер')),
              ],
              onChanged: (v) => setState(() => _type = v ?? _type),
            ),
            const SizedBox(height: 8),
            _autoField('Модель', _model, _modelHints),
            const SizedBox(height: 8),
            TextField(controller: _serial, decoration: const InputDecoration(labelText: 'Серийный номер')),
            const SizedBox(height: 8),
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
            const SizedBox(height: 8),
            _autoField('Ответственный', _resp, _responsibleHints),
            const SizedBox(height: 8),
            _autoField('Кабинет', _room, _roomHints),
            const SizedBox(height: 8),
            TextField(controller: _os, decoration: const InputDecoration(labelText: 'ОС')),
            const SizedBox(height: 8),
            TextField(
              controller: _ip,
              decoration: const InputDecoration(labelText: 'IP'),
              onChanged: (v) {
                final f = Validators.formatIp(v);
                if (f != v) {
                  _ip.value = TextEditingValue(text: f, selection: TextSelection.collapsed(offset: f.length));
                }
              },
            ),
            const SizedBox(height: 8),
            TextField(controller: _host, decoration: const InputDecoration(labelText: 'Имя хоста')),
            const SizedBox(height: 8),
            TextField(
              controller: _mac,
              keyboardType: TextInputType.visiblePassword,
              autocorrect: false,
              enableSuggestions: false,
              textCapitalization: TextCapitalization.characters,
              onChanged: (v) {
                final f = Validators.formatMac(v);
                if (f != v) {
                  _mac.value = TextEditingValue(
                    text: f,
                    selection: TextSelection.collapsed(offset: f.length),
                  );
                }
              },
              decoration: const InputDecoration(labelText: 'MAC', hintText: 'AA:BB:CC:DD:EE:FF'),
            ),
            const SizedBox(height: 8),
            TextField(controller: _manufacture, decoration: const InputDecoration(labelText: 'Дата производства')),
            const SizedBox(height: 8),
            TextField(controller: _comment, decoration: const InputDecoration(labelText: 'Примечание'), maxLines: 3),
            const SizedBox(height: 16),
            Row(
              children: [
                Expanded(
                  child: FilledButton(onPressed: _save, child: const Text('Сохранить')),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}