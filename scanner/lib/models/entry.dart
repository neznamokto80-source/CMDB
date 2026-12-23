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

  // CMDB exchange fields
  final String mac;
  final String cpu;
  final int? ramGb;
  final int? diskGb;
  final String location;
  final String department;
  final String status;
  final String comment;
  final String manufactureDate;
  final String warrantyUntil;
  final String? cmdbDeviceId;
  final String? validFrom;
  final bool exported;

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
    String? mac,
    String? cpu,
    this.ramGb,
    this.diskGb,
    String? location,
    String? department,
    String? status,
    String? comment,
    String? manufactureDate,
    String? warrantyUntil,
    this.cmdbDeviceId,
    this.validFrom,
    this.exported = false,
  })  : serialNumber = (serialNumber == null || serialNumber.isEmpty)
            ? scannedCode
            : serialNumber,
        model = (model == null) ? '' : model,
        inventoryNumber = (inventoryNumber == null) ? '' : inventoryNumber,
        createdAt = createdAt ?? DateTime.now(),
        mac = (mac == null) ? '' : mac,
        cpu = (cpu == null) ? '' : cpu,
        location = (location == null) ? '' : location,
        department = (department == null) ? '' : department,
        status = (status == null) ? '' : status,
        comment = (comment == null) ? '' : comment,
        manufactureDate = (manufactureDate == null) ? '' : manufactureDate,
        warrantyUntil = (warrantyUntil == null) ? '' : warrantyUntil;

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
    String? mac,
    String? cpu,
    int? ramGb,
    int? diskGb,
    String? location,
    String? department,
    String? status,
    String? comment,
    String? manufactureDate,
    String? warrantyUntil,
    String? cmdbDeviceId,
    String? validFrom,
    bool? exported,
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
      mac: mac ?? this.mac,
      cpu: cpu ?? this.cpu,
      ramGb: ramGb ?? this.ramGb,
      diskGb: diskGb ?? this.diskGb,
      location: location ?? this.location,
      department: department ?? this.department,
      status: status ?? this.status,
      comment: comment ?? this.comment,
      manufactureDate: manufactureDate ?? this.manufactureDate,
      warrantyUntil: warrantyUntil ?? this.warrantyUntil,
      cmdbDeviceId: cmdbDeviceId ?? this.cmdbDeviceId,
      validFrom: validFrom ?? this.validFrom,
      exported: exported ?? this.exported,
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
      'mac': mac,
      'cpu': cpu,
      'ram_gb': ramGb,
      'disk_gb': diskGb,
      'location': location,
      'department': department,
      'status': status,
      'comment': comment,
      'manufacture_date': manufactureDate,
      'warranty_until': warrantyUntil,
      'cmdb_device_id': cmdbDeviceId,
      'valid_from': validFrom,
      'exported': exported ? 1 : 0,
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
      mac: map['mac'] as String?,
      cpu: map['cpu'] as String?,
      ramGb: map['ram_gb'] as int?,
      diskGb: map['disk_gb'] as int?,
      location: map['location'] as String?,
      department: map['department'] as String?,
      status: map['status'] as String?,
      comment: map['comment'] as String?,
      manufactureDate: map['manufacture_date'] as String?,
      warrantyUntil: map['warranty_until'] as String?,
      cmdbDeviceId: map['cmdb_device_id'] as String?,
      validFrom: map['valid_from'] as String?,
      exported: (map['exported'] as int?) == 1,
    );
  }
}
