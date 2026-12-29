class Device {
  final int? id;
  final String type; // PC, LT, MON, PH, PRN
  final String model;
  final String serialNumber;
  final String inventoryNumber;
  final String responsible;
  final String room;
  final String os;
  final String ip;
  final String hostname;
  final String mac;
  final String manufactureDate;
  final String comment;
  final String? cmdbDeviceId;
  final String? validFrom;
  final bool exported;
  final DateTime createdAt;

  Device({
    this.id,
    this.type = 'PC',
    this.model = '',
    this.serialNumber = '',
    this.inventoryNumber = '',
    this.responsible = '',
    this.room = '',
    this.os = '',
    this.ip = '',
    this.hostname = '',
    this.mac = '',
    this.manufactureDate = '',
    this.comment = '',
    this.cmdbDeviceId,
    this.validFrom,
    this.exported = false,
    DateTime? createdAt,
  }) : createdAt = createdAt ?? DateTime.now();

  Device copyWith({
    int? id,
    String? type,
    String? model,
    String? serialNumber,
    String? inventoryNumber,
    String? responsible,
    String? room,
    String? os,
    String? ip,
    String? hostname,
    String? mac,
    String? manufactureDate,
    String? comment,
    String? cmdbDeviceId,
    String? validFrom,
    bool? exported,
    DateTime? createdAt,
  }) {
    return Device(
      id: id ?? this.id,
      type: type ?? this.type,
      model: model ?? this.model,
      serialNumber: serialNumber ?? this.serialNumber,
      inventoryNumber: inventoryNumber ?? this.inventoryNumber,
      responsible: responsible ?? this.responsible,
      room: room ?? this.room,
      os: os ?? this.os,
      ip: ip ?? this.ip,
      hostname: hostname ?? this.hostname,
      mac: mac ?? this.mac,
      manufactureDate: manufactureDate ?? this.manufactureDate,
      comment: comment ?? this.comment,
      cmdbDeviceId: cmdbDeviceId ?? this.cmdbDeviceId,
      validFrom: validFrom ?? this.validFrom,
      exported: exported ?? this.exported,
      createdAt: createdAt ?? this.createdAt,
    );
  }

  Map<String, dynamic> toMap() {
    return {
      'id': id,
      'type': type,
      'model': model,
      'serial_number': serialNumber,
      'inventory_number': inventoryNumber,
      'responsible': responsible,
      'room': room,
      'os': os,
      'ip': ip,
      'hostname': hostname,
      'mac': mac,
      'manufacture_date': manufactureDate,
      'comment': comment,
      'cmdb_device_id': cmdbDeviceId,
      'valid_from': validFrom,
      'exported': exported ? 1 : 0,
      'created_at': createdAt.toIso8601String(),
    };
  }

  factory Device.fromMap(Map<String, dynamic> map) {
    return Device(
      id: map['id'] as int?,
      type: (map['type'] as String?) ?? 'PC',
      model: (map['model'] as String?) ?? '',
      serialNumber: (map['serial_number'] as String?) ?? '',
      inventoryNumber: (map['inventory_number'] as String?) ?? '',
      responsible: (map['responsible'] as String?) ?? '',
      room: (map['room'] as String?) ?? '',
      os: (map['os'] as String?) ?? '',
      ip: (map['ip'] as String?) ?? '',
      hostname: (map['hostname'] as String?) ?? '',
      mac: (map['mac'] as String?) ?? '',
      manufactureDate: (map['manufacture_date'] as String?) ?? '',
      comment: (map['comment'] as String?) ?? '',
      cmdbDeviceId: map['cmdb_device_id'] as String?,
      validFrom: map['valid_from'] as String?,
      exported: (map['exported'] as int?) == 1,
      createdAt: DateTime.parse(map['created_at'] as String),
    );
  }
}