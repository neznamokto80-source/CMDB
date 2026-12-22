import 'package:path/path.dart';
import 'package:sqflite/sqflite.dart';
import '../models/entry.dart';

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
      version: 4,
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
        created_at TEXT NOT NULL
      )
    ''');
  }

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
  }

  Future<void> close() async {
    final db = _database;
    if (db != null) {
      await db.close();
      _database = null;
    }
  }
}
