import 'dart:convert';
import '../models/entry.dart';
import '../models/cmdb_exchange.dart';
import '../utils/validators.dart';

class CmdbExportService {
  static const Map<String, String> prefixToEntity = {
    'PC': 'computers',
    'LT': 'laptops',
    'MON': 'monitors',
    'PH': 'phones',
    'PRN': 'printers',
  };

  static const Map<String, String> prefixToDeviceType = {
    'PC': 'pc',
    'LT': 'laptop',
    'MON': 'monitor',
    'PH': 'phone',
    'PRN': 'printer',
  };

  static String entityForInventory(String inventoryNumber) {
    final prefix = inventoryNumber.split('-').first;
    return prefixToEntity[prefix] ?? 'computers';
  }

  static String deviceTypeForInventory(String inventoryNumber) {
    final prefix = inventoryNumber.split('-').first;
    return prefixToDeviceType[prefix] ?? 'pc';
  }

  static CmdbDevice deviceFromEntry(Entry e) {
    final inv = e.inventoryNumber.trim();
    return CmdbDevice(
      id: e.cmdbDeviceId ?? '',
      entity: inv.isEmpty ? 'computers' : entityForInventory(inv),
      deviceType: inv.isEmpty ? 'pc' : deviceTypeForInventory(inv),
      validFrom: e.validFrom,
      inventoryNo: inv.isEmpty ? null : inv,
      name: e.hostname.trim().isEmpty ? null : e.hostname.trim(),
      model: e.model.trim().isEmpty ? null : e.model.trim(),
      cpu: e.cpu.trim().isEmpty ? null : e.cpu.trim(),
      ramGb: e.ramGb,
      diskGb: e.diskGb,
      os: e.os.trim().isEmpty ? null : e.os.trim(),
      ip: e.ip.trim().isEmpty ? null : e.ip.trim(),
      mac: Validators.formatMac(e.mac).isEmpty ? null : Validators.formatMac(e.mac),
      serialNo: e.serialNumber.trim().isEmpty ? null : e.serialNumber.trim(),
      owner: e.responsible.trim().isEmpty ? null : e.responsible.trim(),
      cabinet: e.room.trim().isEmpty ? null : e.room.trim(),
      location: e.location.trim().isEmpty ? null : e.location.trim(),
      manufactureDate: e.manufactureDate.trim().isEmpty ? null : e.manufactureDate.trim(),
      warrantyUntil: e.warrantyUntil.trim().isEmpty ? null : e.warrantyUntil.trim(),
      status: e.status.trim().isEmpty ? null : e.status.trim(),
      comment: e.comment.trim().isEmpty ? null : e.comment.trim(),
    );
  }

  static Map<String, dynamic> buildExportMap(List<Entry> entries, DateTime now) {
    final devices = entries.map(deviceFromEntry).toList();
    final file = CmdbExchangeFile(
      exportedAt: now.toUtc().toIso8601String(),
      dictionaries: CmdbDictionaries(),
      devices: devices,
    );
    return file.toMap();
  }

  static String buildExportJson(List<Entry> entries, DateTime now) {
    return const JsonEncoder.withIndent('  ').convert(buildExportMap(entries, now));
  }
}
