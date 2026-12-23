import 'dart:convert';

class CmdbEquippedType {
  final String code;
  final String label;
  CmdbEquippedType({required this.code, required this.label});

  factory CmdbEquippedType.fromMap(Map<String, dynamic> m) =>
      CmdbEquippedType(code: m['code']?.toString() ?? '', label: m['label']?.toString() ?? '');

  Map<String, dynamic> toMap() => {'code': code, 'label': label};
}

class CmdbModel {
  final String id;
  final String model;
  final String deviceType;
  final String? diagonal;
  final String? cpu;
  final int? diskGb;
  final String? manufactureDate;
  final int? warrantyMonths;
  final String? warrantyUntil;
  final List<String> cartridges;
  final String? comment;

  CmdbModel({
    required this.id,
    required this.model,
    required this.deviceType,
    this.diagonal,
    this.cpu,
    this.diskGb,
    this.manufactureDate,
    this.warrantyMonths,
    this.warrantyUntil,
    this.cartridges = const [],
    this.comment,
  });

  factory CmdbModel.fromMap(Map<String, dynamic> m) => CmdbModel(
        id: m['id']?.toString() ?? '',
        model: m['model']?.toString() ?? '',
        deviceType: m['device_type']?.toString() ?? '',
        diagonal: m['diagonal']?.toString(),
        cpu: m['cpu']?.toString(),
        diskGb: _toInt(m['disk_gb']),
        manufactureDate: m['manufacture_date']?.toString(),
        warrantyMonths: _toInt(m['warranty_months']),
        warrantyUntil: m['warranty_until']?.toString(),
        cartridges: (m['cartridges'] is List)
            ? (m['cartridges'] as List).map((e) => e.toString()).toList()
            : const [],
        comment: m['comment']?.toString(),
      );

  Map<String, dynamic> toMap() => {
        'id': id,
        if (model.isNotEmpty) 'model': model,
        if (deviceType.isNotEmpty) 'device_type': deviceType,
        if (diagonal != null && diagonal!.isNotEmpty) 'diagonal': diagonal,
        if (cpu != null && cpu!.isNotEmpty) 'cpu': cpu,
        if (diskGb != null) 'disk_gb': diskGb,
        if (manufactureDate != null && manufactureDate!.isNotEmpty) 'manufacture_date': manufactureDate,
        if (warrantyMonths != null) 'warranty_months': warrantyMonths,
        if (warrantyUntil != null && warrantyUntil!.isNotEmpty) 'warranty_until': warrantyUntil,
        if (cartridges.isNotEmpty) 'cartridges': cartridges,
        if (comment != null && comment!.isNotEmpty) 'comment': comment,
      };
}

class CmdbDevice {
  final String id;
  final String entity;
  final String deviceType;
  final String? validFrom;
  final String? inventoryNo;
  final String? name;
  final String? model;
  final String? cpu;
  final int? ramGb;
  final int? diskGb;
  final String? os;
  final String? ip;
  final String? mac;
  final String? serialNo;
  final String? owner;
  final String? cabinet;
  final String? location;
  final String? manufactureDate;
  final String? warrantyUntil;
  final String? status;
  final String? comment;

  CmdbDevice({
    required this.id,
    required this.entity,
    required this.deviceType,
    this.validFrom,
    this.inventoryNo,
    this.name,
    this.model,
    this.cpu,
    this.ramGb,
    this.diskGb,
    this.os,
    this.ip,
    this.mac,
    this.serialNo,
    this.owner,
    this.cabinet,
    this.location,
    this.manufactureDate,
    this.warrantyUntil,
    this.status,
    this.comment,
  });

  factory CmdbDevice.fromMap(Map<String, dynamic> m) => CmdbDevice(
        id: m['id']?.toString() ?? '',
        entity: m['entity']?.toString() ?? '',
        deviceType: m['device_type']?.toString() ?? '',
        validFrom: m['valid_from']?.toString(),
        inventoryNo: m['inventory_no']?.toString(),
        name: m['name']?.toString(),
        model: m['model']?.toString(),
        cpu: m['cpu']?.toString(),
        ramGb: _toInt(m['ram_gb']),
        diskGb: _toInt(m['disk_gb']),
        os: m['os']?.toString(),
        ip: m['ip']?.toString(),
        mac: m['mac']?.toString(),
        serialNo: m['serial_no']?.toString(),
        owner: m['owner']?.toString(),
        cabinet: m['cabinet']?.toString(),
        location: m['location']?.toString(),
        manufactureDate: m['manufacture_date']?.toString(),
        warrantyUntil: m['warranty_until']?.toString(),
        status: m['status']?.toString(),
        comment: m['comment']?.toString(),
      );

  Map<String, dynamic> toMap() => {
        'id': id,
        if (entity.isNotEmpty) 'entity': entity,
        if (deviceType.isNotEmpty) 'device_type': deviceType,
        if (validFrom != null && validFrom!.isNotEmpty) 'valid_from': validFrom,
        if (inventoryNo != null && inventoryNo!.isNotEmpty) 'inventory_no': inventoryNo,
        if (name != null && name!.isNotEmpty) 'name': name,
        if (model != null && model!.isNotEmpty) 'model': model,
        if (cpu != null && cpu!.isNotEmpty) 'cpu': cpu,
        if (ramGb != null) 'ram_gb': ramGb,
        if (diskGb != null) 'disk_gb': diskGb,
        if (os != null && os!.isNotEmpty) 'os': os,
        if (ip != null && ip!.isNotEmpty) 'ip': ip,
        'mac': mac,
        if (serialNo != null && serialNo!.isNotEmpty) 'serial_no': serialNo,
        if (owner != null && owner!.isNotEmpty) 'owner': owner,
        if (cabinet != null && cabinet!.isNotEmpty) 'cabinet': cabinet,
        if (location != null && location!.isNotEmpty) 'location': location,
        if (manufactureDate != null && manufactureDate!.isNotEmpty) 'manufacture_date': manufactureDate,
        if (warrantyUntil != null && warrantyUntil!.isNotEmpty) 'warranty_until': warrantyUntil,
        if (status != null && status!.isNotEmpty) 'status': status,
        if (comment != null && comment!.isNotEmpty) 'comment': comment,
      };
}

class CmdbDictionaries {
  final List<CmdbEquippedType> equipmentTypes;
  final List<CmdbModel> models;
  final List<String> users;
  final List<String> rooms;
  final List<String> departments;

  const CmdbDictionaries({
    this.equipmentTypes = const [],
    this.models = const [],
    this.users = const [],
    this.rooms = const [],
    this.departments = const [],
  });

  factory CmdbDictionaries.fromMap(Map<String, dynamic>? m) {
    if (m == null) return CmdbDictionaries();
    final et = (m['equipment_types'] is List)
        ? (m['equipment_types'] as List).map((e) => CmdbEquippedType.fromMap(Map<String, dynamic>.from(e as Map))).toList()
        : <CmdbEquippedType>[];
    final models = (m['models'] is List)
        ? (m['models'] as List).map((e) => CmdbModel.fromMap(Map<String, dynamic>.from(e as Map))).toList()
        : <CmdbModel>[];
    final users = (m['users'] is List) ? (m['users'] as List).map((e) => e.toString()).toList() : <String>[];
    final rooms = (m['rooms'] is List) ? (m['rooms'] as List).map((e) => e.toString()).toList() : <String>[];
    final depts = (m['departments'] is List) ? (m['departments'] as List).map((e) => e.toString()).toList() : <String>[];
    return CmdbDictionaries(equipmentTypes: et, models: models, users: users, rooms: rooms, departments: depts);
  }

  Map<String, dynamic> toMap() => {
        'equipment_types': equipmentTypes.map((e) => e.toMap()).toList(),
        'models': models.map((e) => e.toMap()).toList(),
        'users': users,
        'rooms': rooms,
        'departments': departments,
      };
}

class CmdbExchangeFile {
  final String format;
  final int version;
  final String exportedAt;
  final CmdbDictionaries dictionaries;
  final List<CmdbDevice> devices;

  const CmdbExchangeFile({
    this.format = 'cmdb-scanner-exchange',
    this.version = 1,
    required this.exportedAt,
    this.dictionaries = const CmdbDictionaries(),
    this.devices = const [],
  });

  factory CmdbExchangeFile.fromMap(Map<String, dynamic> m) {
    if (m['format'] != null && m['format'].toString() != 'cmdb-scanner-exchange') {
      throw FormatException('Unsupported format: ${m['format']}');
    }
    final v = m['version'];
    if (v != null && v != 1) {
      throw FormatException('Unsupported version: $v');
    }
    final devices = (m['devices'] is List)
        ? (m['devices'] as List).map((e) => CmdbDevice.fromMap(Map<String, dynamic>.from(e as Map))).toList()
        : <CmdbDevice>[];
    return CmdbExchangeFile(
      format: m['format']?.toString() ?? 'cmdb-scanner-exchange',
      version: v is int ? v : 1,
      exportedAt: m['exported_at']?.toString() ?? '',
      dictionaries: CmdbDictionaries.fromMap(m['dictionaries'] is Map ? Map<String, dynamic>.from(m['dictionaries']) : null),
      devices: devices,
    );
  }

  static CmdbExchangeFile parse(String text) {
    final decoded = jsonDecode(text);
    if (decoded is! Map<String, dynamic>) {
      throw const FormatException('Root must be a JSON object');
    }
    return CmdbExchangeFile.fromMap(decoded);
  }

  Map<String, dynamic> toMap() => {
        'format': format,
        'version': version,
        'exported_at': exportedAt,
        'dictionaries': dictionaries.toMap(),
        'devices': devices.map((d) => d.toMap()).toList(),
      };

  String toJson() => const JsonEncoder.withIndent('  ').convert(toMap());
}

int? _toInt(dynamic v) {
  if (v == null) return null;
  if (v is int) return v;
  if (v is double) return v.toInt();
  return int.tryParse(v.toString());
}
