import '../models/device.dart';
import '../models/cmdb_exchange.dart';
import '../services/cmdb_export_service.dart';
import '../utils/validators.dart';

class DeviceCmdbMapper {
  static Device fromCmdbDevice(CmdbDevice d) {
    String type = 'PC';
    final inv = d.inventoryNo ?? '';
    if (inv.contains('-')) {
      final p = inv.split('-').first;
      if (Validators.inventoryPrefixes.contains(p)) type = p;
    } else {
      switch (d.entity) {
        case 'laptops':
          type = 'LT';
          break;
        case 'monitors':
          type = 'MON';
          break;
        case 'phones':
          type = 'PH';
          break;
        case 'printers':
          type = 'PRN';
          break;
        default:
          type = 'PC';
      }
    }
    return Device(
      type: type,
      model: d.model ?? '',
      serialNumber: d.serialNo ?? '',
      inventoryNumber: d.inventoryNo ?? '',
      responsible: d.owner ?? '',
      room: d.cabinet ?? '',
      os: d.os ?? '',
      ip: d.ip ?? '',
      hostname: d.name ?? '',
      mac: Validators.formatMac(d.mac ?? ''),
      manufactureDate: d.manufactureDate ?? '',
      comment: d.comment ?? '',
      cmdbDeviceId: (d.id.isEmpty) ? null : d.id,
      validFrom: d.validFrom,
      exported: false,
    );
  }

  static CmdbDevice toCmdbDevice(Device d) {
    final inv = d.inventoryNumber.trim();
    String entity = 'computers';
    String deviceType = 'pc';
    if (inv.isNotEmpty && inv.contains('-')) {
      final p = inv.split('-').first;
      entity = CmdbExportService.prefixToEntity[p] ?? entity;
      deviceType = CmdbExportService.prefixToDeviceType[p] ?? deviceType;
    } else {
      entity = CmdbExportService.prefixToEntity[d.type] ?? entity;
      deviceType = CmdbExportService.prefixToDeviceType[d.type] ?? deviceType;
    }
    return CmdbDevice(
      id: d.cmdbDeviceId ?? '',
      entity: entity,
      deviceType: deviceType,
      validFrom: d.validFrom,
      inventoryNo: inv.isEmpty ? null : inv,
      name: d.hostname.trim().isEmpty ? null : d.hostname.trim(),
      model: d.model.trim().isEmpty ? null : d.model.trim(),
      os: d.os.trim().isEmpty ? null : d.os.trim(),
      ip: d.ip.trim().isEmpty ? null : d.ip.trim(),
      mac: Validators.formatMac(d.mac).isEmpty ? null : Validators.formatMac(d.mac),
      serialNo: d.serialNumber.trim().isEmpty ? null : d.serialNumber.trim(),
      owner: d.responsible.trim().isEmpty ? null : d.responsible.trim(),
      cabinet: d.room.trim().isEmpty ? null : d.room.trim(),
      manufactureDate: d.manufactureDate.trim().isEmpty ? null : d.manufactureDate.trim(),
      comment: d.comment.trim().isEmpty ? null : d.comment.trim(),
    );
  }
}