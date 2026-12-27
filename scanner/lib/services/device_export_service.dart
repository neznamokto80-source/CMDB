import 'dart:convert';
import '../models/device.dart';
import '../models/cmdb_exchange.dart';
import 'device_cmdb_mapper.dart';

class DeviceExportService {
  static Map<String, dynamic> buildExportMap(List<Device> devices, DateTime now) {
    final cmdbDevices = devices.map(DeviceCmdbMapper.toCmdbDevice).toList();
    final file = CmdbExchangeFile(
      exportedAt: now.toUtc().toIso8601String(),
      dictionaries: const CmdbDictionaries(),
      devices: cmdbDevices,
    );
    return file.toMap();
  }

  static String buildExportJson(List<Device> devices, DateTime now) {
    return const JsonEncoder.withIndent('  ').convert(buildExportMap(devices, now));
  }
}