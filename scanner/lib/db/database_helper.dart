import 'package:path/path.dart';
import 'package:sqflite/sqflite.dart';
import '../models/entry.dart';
import '../models/device.dart';
import '../models/cmdb_exchange.dart';

class DatabaseHelper {
  static final DatabaseHelper instance = DatabaseHelper._init();
  static Database? _database;

  DatabaseHelper._init();

  Future<Database> get database async {
    if (_database != null) return _database!;
    _database = await _initDB('cmdb_scanner.db');
    return _database!;
  }

  Future<Database> _initDB(String filePath) async {
    final dbPath = await getDatabasesPath();
    final path = join(dbPath, filePath);
    return await openDatabase(
      path,
      version: 6,
      onCreate: _createDB,
      onUpgrade: _upgradeDB,
    );
  }

  Future<void> _createDB(Database db, int version) async {
    await db.execute('''
      CREATE TABLE entries (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        scanned_code TEXT NOT NULL,
        serial_number TEXT NOT NULL,
        model TEXT NOT NULL,
        inventory_number TEXT NOT NULL,
        responsible TEXT NOT NULL,
        room TEXT NOT NULL,
        os TEXT NOT NULL,
        ip TEXT NOT NULL,
        hostname TEXT NOT NULL,
        created_at TEXT NOT NULL,
        mac TEXT NOT NULL DEFAULT '',
        cpu TEXT NOT NULL DEFAULT '',
        ram_gb INTEGER,
        disk_gb INTEGER,
        location TEXT NOT NULL DEFAULT '',
        department TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT '',
        comment TEXT NOT NULL DEFAULT '',
        manufacture_date TEXT NOT NULL DEFAULT '',
        warranty_until TEXT NOT NULL DEFAULT '',
        cmdb_device_id TEXT,
        valid_from TEXT,
        exported INTEGER NOT NULL DEFAULT 0
      )
    ''');
    await _createCmdbTables(db);
    await _createDeviceTable(db);
  }

  Future<void> _createDeviceTable(Database db) async {
    await db.execute('''
      CREATE TABLE IF NOT EXISTS devices (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        type TEXT NOT NULL DEFAULT 'PC',
        model TEXT NOT NULL DEFAULT '',
        serial_number TEXT NOT NULL DEFAULT '',
        inventory_number TEXT NOT NULL DEFAULT '',
        responsible TEXT NOT NULL DEFAULT '',
        room TEXT NOT NULL DEFAULT '',
        os TEXT NOT NULL DEFAULT '',
        ip TEXT NOT NULL DEFAULT '',
        hostname TEXT NOT NULL DEFAULT '',
        mac TEXT NOT NULL DEFAULT '',
        manufacture_date TEXT NOT NULL DEFAULT '',
        comment TEXT NOT NULL DEFAULT '',
        cmdb_device_id TEXT,
        valid_from TEXT,
        exported INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
      )
    ''');
  }

  Future<void> _createCmdbTables(Database db) async {
    await db.execute('''
      CREATE TABLE IF NOT EXISTS cmdb_devices (
        id TEXT PRIMARY KEY,
        entity TEXT NOT NULL DEFAULT '',
        device_type TEXT NOT NULL DEFAULT '',
        valid_from TEXT,
        inventory_no TEXT,
        name TEXT,
        model TEXT,
        cpu TEXT,
        ram_gb INTEGER,
        disk_gb INTEGER,
        os TEXT,
        ip TEXT,
        mac TEXT,
        serial_no TEXT,
        owner TEXT,
        cabinet TEXT,
        location TEXT,
        manufacture_date TEXT,
        warranty_until TEXT,
        status TEXT,
        comment TEXT
      )
    ''');
    await db.execute('''
      CREATE TABLE IF NOT EXISTS cmdb_models (
        id TEXT PRIMARY KEY,
        model TEXT NOT NULL DEFAULT '',
        device_type TEXT NOT NULL DEFAULT '',
        diagonal TEXT,
        cpu TEXT,
        disk_gb INTEGER,
        manufacture_date TEXT,
        warranty_months INTEGER,
        warranty_until TEXT,
        cartridges TEXT,
        comment TEXT
      )
    ''');
    await db.execute('''
      CREATE TABLE IF NOT EXISTS cmdb_users (name TEXT PRIMARY KEY)
    ''');
    await db.execute('''
      CREATE TABLE IF NOT EXISTS cmdb_rooms (name TEXT PRIMARY KEY)
    ''');
    await db.execute('''
      CREATE TABLE IF NOT EXISTS cmdb_departments (name TEXT PRIMARY KEY)
    ''');
    await db.execute('''
      CREATE TABLE IF NOT EXISTS cmdb_equipment_types (
        code TEXT PRIMARY KEY,
        label TEXT NOT NULL DEFAULT ''
      )
    ''');
  }

  Future<void> _upgradeDB(Database db, int oldVersion, int newVersion) async {
    if (oldVersion < 2) {
      await db.execute('ALTER TABLE entries ADD COLUMN serial_number TEXT');
      await db.execute('UPDATE entries SET serial_number = scanned_code WHERE serial_number IS NULL OR serial_number = ""');
      await db.execute('UPDATE entries SET inventory_number = "" WHERE inventory_number = scanned_code');
    }
    if (oldVersion < 3) {
      // Inventory numbers introduced prefix format; old values without prefix are kept as-is.
    }
    if (oldVersion < 4) {
      await db.execute('ALTER TABLE entries ADD COLUMN model TEXT');
      await db.execute("UPDATE entries SET model = '' WHERE model IS NULL");
    }
    if (oldVersion < 5) {
      final cols = [
        'mac TEXT NOT NULL DEFAULT \'\'',
        'cpu TEXT NOT NULL DEFAULT \'\'',
        'ram_gb INTEGER',
        'disk_gb INTEGER',
        'location TEXT NOT NULL DEFAULT \'\'',
        'department TEXT NOT NULL DEFAULT \'\'',
        'status TEXT NOT NULL DEFAULT \'\'',
        'comment TEXT NOT NULL DEFAULT \'\'',
        'manufacture_date TEXT NOT NULL DEFAULT \'\'',
        'warranty_until TEXT NOT NULL DEFAULT \'\'',
        'cmdb_device_id TEXT',
        'valid_from TEXT',
        'exported INTEGER NOT NULL DEFAULT 0',
      ];
      for (final c in cols) {
        try {
          await db.execute('ALTER TABLE entries ADD COLUMN ${c.split(' ').first} ${c.substring(c.indexOf(' ') + 1)}');
        } catch (_) {
          // column may already exist
        }
      }
      await _createCmdbTables(db);
    }
    if (oldVersion < 6) {
      await _createDeviceTable(db);
    }
  }

  // --- entries ---

  Future<int> insertEntry(Entry entry) async {
    final db = await database;
    return await db.insert('entries', entry.toMap()..remove('id'));
  }

  Future<int> updateEntry(Entry entry) async {
    final db = await database;
    return await db.update(
      'entries',
      entry.toMap()..remove('id'),
      where: 'id = ?',
      whereArgs: [entry.id],
    );
  }

  Future<int> deleteEntry(int id) async {
    final db = await database;
    return await db.delete('entries', where: 'id = ?', whereArgs: [id]);
  }

  Future<List<Entry>> getEntriesForDay(DateTime day) async {
    final db = await database;
    final start = DateTime(day.year, day.month, day.day);
    final end = start.add(const Duration(days: 1));
    final maps = await db.query(
      'entries',
      where: 'created_at >= ? AND created_at < ?',
      whereArgs: [start.toIso8601String(), end.toIso8601String()],
      orderBy: 'created_at ASC',
    );
    return maps.map(Entry.fromMap).toList();
  }

  Future<List<String>> distinctValues(String column) async {
    final db = await database;
    final maps = await db.rawQuery(
      'SELECT DISTINCT $column FROM entries WHERE $column IS NOT NULL AND $column != "" ORDER BY $column',
    );
    return maps.map((m) => m[column] as String).toList();
  }

  // --- devices (mini-CMDB) ---

  Future<int> insertDevice(Device device) async {
    final db = await database;
    return await db.insert('devices', device.toMap()..remove('id'));
  }

  Future<int> updateDevice(Device device) async {
    final db = await database;
    return await db.update(
      'devices',
      device.toMap()..remove('id'),
      where: 'id = ?',
      whereArgs: [device.id],
    );
  }

  Future<int> deleteDevice(int id) async {
    final db = await database;
    return await db.delete('devices', where: 'id = ?', whereArgs: [id]);
  }

  Future<Device?> getDevice(int id) async {
    final db = await database;
    final maps = await db.query('devices', where: 'id = ?', whereArgs: [id]);
    if (maps.isEmpty) return null;
    return Device.fromMap(maps.first);
  }

  Future<List<Device>> getDevices({String query = '', String type = ''}) async {
    final db = await database;
    final maps = await db.query('devices', orderBy: 'created_at DESC');
    var list = maps.map(Device.fromMap).toList();
    if (type.isNotEmpty && type != 'ALL') {
      list = list.where((d) => d.type == type).toList();
    }
    final q = query.trim().toLowerCase();
    if (q.isNotEmpty) {
      list = list.where((d) {
        return d.inventoryNumber.toLowerCase().contains(q) ||
            d.serialNumber.toLowerCase().contains(q) ||
            d.model.toLowerCase().contains(q) ||
            d.responsible.toLowerCase().contains(q) ||
            d.room.toLowerCase().contains(q) ||
            d.hostname.toLowerCase().contains(q) ||
            d.ip.toLowerCase().contains(q);
      }).toList();
    }
    return list;
  }

  Future<Device?> findDeviceBySerialOrInventory(String query) async {
    final db = await database;
    final q = query.trim().toLowerCase();
    if (q.isEmpty) return null;
    final maps = await db.query('devices');
    for (final m in maps) {
      final d = Device.fromMap(m);
      if (d.serialNumber.toLowerCase() == q || d.inventoryNumber.toLowerCase() == q) {
        return d;
      }
    }
    return null;
  }

  Future<Device?> findDeviceBySerialOrInventoryOrMac(String query) async {
    final db = await database;
    final q = query.trim().toLowerCase();
    if (q.isEmpty) return null;
    final maps = await db.query('devices');
    for (final m in maps) {
      final d = Device.fromMap(m);
      if (d.serialNumber.toLowerCase() == q ||
          d.inventoryNumber.toLowerCase() == q ||
          d.mac.toLowerCase() == q) {
        return d;
      }
    }
    return null;
  }

  Future<List<String>> distinctDeviceValues(String column) async {
    final db = await database;
    final maps = await db.rawQuery(
      'SELECT DISTINCT $column FROM devices WHERE $column IS NOT NULL AND $column != "" ORDER BY $column',
    );
    return maps.map((m) => m[column] as String).toList();
  }

  // --- CMDB base ---

  Future<void> replaceCmdbBase(CmdbDictionaries dict, List<CmdbDevice> devices) async {
    final db = await database;
    await db.transaction((txn) async {
      await txn.delete('cmdb_equipment_types');
      await txn.delete('cmdb_models');
      await txn.delete('cmdb_users');
      await txn.delete('cmdb_rooms');
      await txn.delete('cmdb_departments');
      await txn.delete('cmdb_devices');
      for (final e in dict.equipmentTypes) {
        await txn.insert('cmdb_equipment_types', {'code': e.code, 'label': e.label});
      }
      for (final m in dict.models) {
        await txn.insert('cmdb_models', {
          'id': m.id,
          'model': m.model,
          'device_type': m.deviceType,
          'diagonal': m.diagonal,
          'cpu': m.cpu,
          'disk_gb': m.diskGb,
          'manufacture_date': m.manufactureDate,
          'warranty_months': m.warrantyMonths,
          'warranty_until': m.warrantyUntil,
          'cartridges': m.cartridges.isEmpty ? null : m.cartridges.join(','),
          'comment': m.comment,
        });
      }
      for (final u in dict.users) {
        await txn.insert('cmdb_users', {'name': u});
      }
      for (final r in dict.rooms) {
        await txn.insert('cmdb_rooms', {'name': r});
      }
      for (final d in dict.departments) {
        await txn.insert('cmdb_departments', {'name': d});
      }
      for (final dev in devices) {
        await txn.insert('cmdb_devices', {
          'id': dev.id,
          'entity': dev.entity,
          'device_type': dev.deviceType,
          'valid_from': dev.validFrom,
          'inventory_no': dev.inventoryNo,
          'name': dev.name,
          'model': dev.model,
          'cpu': dev.cpu,
          'ram_gb': dev.ramGb,
          'disk_gb': dev.diskGb,
          'os': dev.os,
          'ip': dev.ip,
          'mac': dev.mac,
          'serial_no': dev.serialNo,
          'owner': dev.owner,
          'cabinet': dev.cabinet,
          'location': dev.location,
          'manufacture_date': dev.manufactureDate,
          'warranty_until': dev.warrantyUntil,
          'status': dev.status,
          'comment': dev.comment,
        });
      }
    });
  }

  Future<List<CmdbDevice>> getCmdbDevices() async {
    final db = await database;
    final maps = await db.query('cmdb_devices');
    return maps.map((m) => CmdbDevice(
      id: m['id']?.toString() ?? '',
      entity: (m['entity'] as String?) ?? '',
      deviceType: (m['device_type'] as String?) ?? '',
      validFrom: m['valid_from'] as String?,
      inventoryNo: m['inventory_no'] as String?,
      name: m['name'] as String?,
      model: m['model'] as String?,
      cpu: m['cpu'] as String?,
      ramGb: m['ram_gb'] as int?,
      diskGb: m['disk_gb'] as int?,
      os: m['os'] as String?,
      ip: m['ip'] as String?,
      mac: m['mac'] as String?,
      serialNo: m['serial_no'] as String?,
      owner: m['owner'] as String?,
      cabinet: m['cabinet'] as String?,
      location: m['location'] as String?,
      manufactureDate: m['manufacture_date'] as String?,
      warrantyUntil: m['warranty_until'] as String?,
      status: m['status'] as String?,
      comment: m['comment'] as String?,
    )).toList();
  }

  Future<CmdbDevice?> findCmdbDevice(String query) async {
    final db = await database;
    final q = query.trim().toLowerCase();
    if (q.isEmpty) return null;
    final maps = await db.query('cmdb_devices');
    for (final m in maps) {
      final serial = (m['serial_no'] as String?)?.toLowerCase() ?? '';
      final inv = (m['inventory_no'] as String?)?.toLowerCase() ?? '';
      final name = (m['name'] as String?)?.toLowerCase() ?? '';
      final mac = (m['mac'] as String?)?.toLowerCase() ?? '';
      if (serial == q || inv == q || name == q || mac == q) {
        return CmdbDevice(
          id: m['id']?.toString() ?? '',
          entity: (m['entity'] as String?) ?? '',
          deviceType: (m['device_type'] as String?) ?? '',
          validFrom: m['valid_from'] as String?,
          inventoryNo: m['inventory_no'] as String?,
          name: m['name'] as String?,
          model: m['model'] as String?,
          cpu: m['cpu'] as String?,
          ramGb: m['ram_gb'] as int?,
          diskGb: m['disk_gb'] as int?,
          os: m['os'] as String?,
          ip: m['ip'] as String?,
          mac: m['mac'] as String?,
          serialNo: m['serial_no'] as String?,
          owner: m['owner'] as String?,
          cabinet: m['cabinet'] as String?,
          location: m['location'] as String?,
          manufactureDate: m['manufacture_date'] as String?,
          warrantyUntil: m['warranty_until'] as String?,
          status: m['status'] as String?,
          comment: m['comment'] as String?,
        );
      }
    }
    return null;
  }

  Future<List<String>> getCmdbModelNames() async {
    final db = await database;
    final maps = await db.query('cmdb_models', columns: ['model']);
    return maps.map((m) => m['model'] as String).where((s) => s.trim().isNotEmpty).toSet().toList()..sort();
  }

  Future<CmdbModel?> getCmdbModelByName(String name) async {
    final db = await database;
    final maps = await db.query('cmdb_models', where: 'model = ?', whereArgs: [name]);
    if (maps.isEmpty) return null;
    final m = maps.first;
    return CmdbModel(
      id: m['id']?.toString() ?? '',
      model: m['model'] as String,
      deviceType: (m['device_type'] as String?) ?? '',
      diagonal: m['diagonal'] as String?,
      cpu: m['cpu'] as String?,
      diskGb: m['disk_gb'] as int?,
      manufactureDate: m['manufacture_date'] as String?,
      warrantyMonths: m['warranty_months'] as int?,
      warrantyUntil: m['warranty_until'] as String?,
      cartridges: (m['cartridges'] as String?)?.split(',') ?? const [],
      comment: m['comment'] as String?,
    );
  }

  Future<List<String>> getCmdbUsers() async {
    final db = await database;
    final maps = await db.query('cmdb_users');
    return maps.map((m) => m['name'] as String).toList()..sort();
  }

  Future<List<String>> getCmdbRooms() async {
    final db = await database;
    final maps = await db.query('cmdb_rooms');
    return maps.map((m) => m['name'] as String).toList()..sort();
  }

  Future<List<String>> getCmdbDepartments() async {
    final db = await database;
    final maps = await db.query('cmdb_departments');
    return maps.map((m) => m['name'] as String).toList()..sort();
  }

  /// SQLite limits the number of bound variables in one statement (999 on
  /// Android 11), so large exports must update ids in small batches.
  static const int exportChunkSize = 500;

  static List<List<int>> chunkIds(List<int> ids, {int size = exportChunkSize}) {
    if (size <= 0) throw ArgumentError.value(size, 'size');
    final chunks = <List<int>>[];
    for (var i = 0; i < ids.length; i += size) {
      final end = i + size < ids.length ? i + size : ids.length;
      chunks.add(ids.sublist(i, end));
    }
    return chunks;
  }

  Future<void> markEntriesExported(List<int> ids) async {
    if (ids.isEmpty) return;
    final db = await database;
    await db.transaction((txn) async {
      for (final chunk in chunkIds(ids)) {
        await txn.update(
          'entries',
          {'exported': 1},
          where: 'id IN (${chunk.map((_) => '?').join(',')})',
          whereArgs: chunk,
        );
      }
    });
  }

  Future<void> markDevicesExported(List<int> ids) async {
    if (ids.isEmpty) return;
    final db = await database;
    await db.transaction((txn) async {
      for (final chunk in chunkIds(ids)) {
        await txn.update(
          'devices',
          {'exported': 1},
          where: 'id IN (${chunk.map((_) => '?').join(',')})',
          whereArgs: chunk,
        );
      }
    });
  }

  Future<void> close() async {
    final db = _database;
    if (db != null) {
      await db.close();
      _database = null;
    }
  }
}