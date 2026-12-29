import 'package:flutter/material.dart';
import '../db/database_helper.dart';
import '../models/entry.dart';
import '../utils/validators.dart';

class DayListScreen extends StatefulWidget {
  const DayListScreen({super.key});

  @override
  State<DayListScreen> createState() => _DayListScreenState();
}

class _DayListScreenState extends State<DayListScreen> {
  List<Entry> _entries = [];
  List<String> _responsibleHints = [];
  List<String> _roomHints = [];
  List<String> _osHints = [];
  List<String> _modelHints = [];
  List<String> _inventoryHints = [];

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final entries = await DatabaseHelper.instance.getEntriesForDay(DateTime.now());
    final resp = await DatabaseHelper.instance.distinctValues('responsible');
    final rooms = await DatabaseHelper.instance.distinctValues('room');
    final oses = await DatabaseHelper.instance.distinctValues('os');
    final models = await DatabaseHelper.instance.distinctValues('model');
    final inventories = await DatabaseHelper.instance.distinctValues('inventory_number');
    final cmdbUsers = await DatabaseHelper.instance.getCmdbUsers();
    final cmdbRooms = await DatabaseHelper.instance.getCmdbRooms();
    final cmdbModels = await DatabaseHelper.instance.getCmdbModelNames();
    if (!mounted) return;
    setState(() {
      _entries = entries;
      _responsibleHints = {...resp, ...cmdbUsers}.toList()..sort();
      _roomHints = {...rooms, ...cmdbRooms}.toList()..sort();
      _osHints = oses;
      _modelHints = {...models, ...cmdbModels}.toList()..sort();
      _inventoryHints = inventories;
    });
  }

  Future<void> _edit(Entry entry) async {
    final changed = await showDialog<bool>(
      context: context,
      builder: (ctx) => _EditEntryDialog(
        entry: entry,
        responsibleHints: _responsibleHints,
        roomHints: _roomHints,
        osHints: _osHints,
        modelHints: _modelHints,
        inventoryHints: _inventoryHints,
      ),
    );
    if (changed == true) _load();
  }

  Future<void> _delete(Entry entry) async {
    if (entry.id == null) return;
    await DatabaseHelper.instance.deleteEntry(entry.id!);
    _load();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Список за день')),
      body: _entries.isEmpty
          ? const Center(child: Text('Нет записей'))
          : ListView.builder(
              itemCount: _entries.length,
              itemBuilder: (ctx, i) {
                final e = _entries[i];
                return ListTile(
                  title: Text('${e.scannedCode}  ${_time(e.createdAt)}'),
                  subtitle: Text(
                    [e.inventoryNumber, e.responsible, e.room, e.os, e.ip, e.hostname]
                        .where((s) => s.trim().isNotEmpty)
                        .join(' • '),
                  ),
                  trailing: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      if (!e.isComplete)
                        const Icon(Icons.warning_amber, color: Colors.orange),
                      IconButton(
                        icon: const Icon(Icons.delete_outline),
                        onPressed: () => _delete(e),
                      ),
                    ],
                  ),
                  onTap: () => _edit(e),
                );
              },
            ),
    );
  }

  String _time(DateTime d) =>
      '${d.hour.toString().padLeft(2, '0')}:${d.minute.toString().padLeft(2, '0')}';
}

class _EditEntryDialog extends StatefulWidget {
  final Entry entry;
  final List<String> responsibleHints;
  final List<String> roomHints;
  final List<String> osHints;
  final List<String> modelHints;
  final List<String> inventoryHints;

  const _EditEntryDialog({
    required this.entry,
    required this.responsibleHints,
    required this.roomHints,
    required this.osHints,
    required this.modelHints,
    required this.inventoryHints,
  });

  @override
  State<_EditEntryDialog> createState() => _EditEntryDialogState();
}

class _EditEntryDialogState extends State<_EditEntryDialog> {
  late String? _prefix;
  late TextEditingController _number;
  late TextEditingController _resp;
  late TextEditingController _room;
  late TextEditingController _os;
  late TextEditingController _model;
  late TextEditingController _ip;
  late TextEditingController _host;
  late TextEditingController _mac;

  @override
  void initState() {
    super.initState();
    final parts = widget.entry.inventoryNumber.split('-');
    if (parts.length == 2 && Validators.inventoryPrefixes.contains(parts[0])) {
      _prefix = parts[0];
      _number = TextEditingController(text: parts[1]);
    } else {
      _prefix = null;
      _number = TextEditingController(text: widget.entry.inventoryNumber);
    }
    _resp = TextEditingController(text: widget.entry.responsible);
    _room = TextEditingController(text: widget.entry.room);
    _os = TextEditingController(text: widget.entry.os);
    _model = TextEditingController(text: widget.entry.model);
    _ip = TextEditingController(text: widget.entry.ip);
    _host = TextEditingController(text: widget.entry.hostname);
    _mac = TextEditingController(text: Validators.formatMac(widget.entry.mac));
  }

  @override
  void dispose() {
    _number.dispose();
    _resp.dispose();
    _room.dispose();
    _os.dispose();
    _model.dispose();
    _ip.dispose();
    _host.dispose();
    _mac.dispose();
    super.dispose();
  }

  List<String> _numberHints() {
    if (_prefix == null) return <String>[];
    final prefix = _prefix!;
    return widget.inventoryHints
        .where((h) => h.startsWith('$prefix-'))
        .map((h) => h.substring(prefix.length + 1))
        .toSet()
        .toList()
      ..sort();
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
    final inventoryNumber = Validators.buildInventoryNumber(prefix ?? '', number);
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
    final updated = widget.entry.copyWith(
      inventoryNumber: inventoryNumber,
      responsible: _resp.text.trim(),
      room: _room.text.trim(),
      os: _os.text.trim(),
      model: _model.text.trim(),
      ip: ip,
      hostname: _host.text.trim(),
      mac: mac,
    );
    if (updated.id == null) return;
    await DatabaseHelper.instance.updateEntry(updated);
    if (!mounted) return;
    Navigator.pop(context, true);
  }

  Future<void> _delete() async {
    if (widget.entry.id == null) return;
    await DatabaseHelper.instance.deleteEntry(widget.entry.id!);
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
        // keep our controller in sync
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
    return AlertDialog(
      title: Text('Запись: ${widget.entry.scannedCode}'),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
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
                  child: Autocomplete<String>(
                    initialValue: TextEditingValue(text: _number.text),
                    optionsBuilder: (value) {
                      final q = value.text.toLowerCase();
                      final hints = _numberHints();
                      return hints.where((h) => h.toLowerCase().contains(q));
                    },
                    onSelected: (v) => _number.text = v,
                    fieldViewBuilder: (ctx, textCtrl, focusNode, onSubmit) {
                      textCtrl.text = _number.text;
                      textCtrl.addListener(() => _number.text = textCtrl.text);
                      return TextField(
                        controller: textCtrl,
                        focusNode: focusNode,
                        keyboardType: TextInputType.number,
                        decoration: const InputDecoration(labelText: 'Номер'),
                      );
                    },
                  ),
                ),
              ],
            ),
            _autoField('Ответственный', _resp, widget.responsibleHints),
            _autoField('Кабинет', _room, widget.roomHints),
            _autoField('ОС', _os, widget.osHints),
            _autoField('Модель', _model, widget.modelHints),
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
          ],
        ),
      ),
      actions: [
        TextButton(onPressed: _delete, child: const Text('Удалить')),
        TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Отмена')),
        FilledButton(onPressed: _save, child: const Text('Сохранить')),
      ],
    );
  }
}
