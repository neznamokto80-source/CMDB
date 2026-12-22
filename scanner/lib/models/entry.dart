class Entry {
  final int? id;
  final String scannedCode;
  final String serialNumber;
  final String model;
  final String inventoryNumber;
  final String responsible;
  final String room;
  final String os;
  final String ip;
  final String hostname;
  final DateTime createdAt;

  Entry({
    this.id,
    required this.scannedCode,
    String? serialNumber,
    String? model,
    String? inventoryNumber,
    this.responsible = '',
    this.room = '',
    this.os = '',
    this.ip = '',
    this.hostname = '',
    DateTime? createdAt,
  })  : serialNumber = (serialNumber == null || serialNumber.isEmpty)
            ? scannedCode
            : serialNumber,
        model = (model == null) ? '' : model,
        inventoryNumber = (inventoryNumber == null) ? '' : inventoryNumber,
        createdAt = createdAt ?? DateTime.now();

  bool get isComplete =>
      responsible.trim().isNotEmpty && room.trim().isNotEmpty;

  Entry copyWith({
    int? id,
    String? scannedCode,
    String? serialNumber,
    String? model,
    String? inventoryNumber,
    String? responsible,
    String? room,
    String? os,
    String? ip,
    String? hostname,
    DateTime? createdAt,
  }) {
    return Entry(
      id: id ?? this.id,
      scannedCode: scannedCode ?? this.scannedCode,
      serialNumber: serialNumber ?? this.serialNumber,
      model: model ?? this.model,
      inventoryNumber: inventoryNumber ?? this.inventoryNumber,
      responsible: responsible ?? this.responsible,
      room: room ?? this.room,
      os: os ?? this.os,
      ip: ip ?? this.ip,
      hostname: hostname ?? this.hostname,
      createdAt: createdAt ?? this.createdAt,
    );
  }

  Map<String, dynamic> toMap() {
    return {
      'id': id,
      'scanned_code': scannedCode,
      'serial_number': serialNumber,
      'model': model,
      'inventory_number': inventoryNumber,
      'responsible': responsible,
      'room': room,
      'os': os,
      'ip': ip,
      'hostname': hostname,
      'created_at': createdAt.toIso8601String(),
    };
  }

  factory Entry.fromMap(Map<String, dynamic> map) {
    return Entry(
      id: map['id'] as int?,
      scannedCode: map['scanned_code'] as String,
      serialNumber: map['serial_number'] as String?,
      model: (map['model'] as String?) ?? '',
      inventoryNumber: (map['inventory_number'] as String?) ?? '',
      responsible: (map['responsible'] as String?) ?? '',
      room: (map['room'] as String?) ?? '',
      os: (map['os'] as String?) ?? '',
      ip: (map['ip'] as String?) ?? '',
      hostname: (map['hostname'] as String?) ?? '',
      createdAt: DateTime.parse(map['created_at'] as String),
    );
  }
}
