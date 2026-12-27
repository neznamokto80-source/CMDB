import 'package:flutter_test/flutter_test.dart';
import 'package:cmdb_scanner/models/device.dart';
import 'package:cmdb_scanner/services/device_import_service.dart';
import 'package:cmdb_scanner/services/device_cmdb_mapper.dart';
import 'package:cmdb_scanner/models/cmdb_exchange.dart';

void main() {
  test('device import merges by serial without duplicates', () {
    final existing = [
      Device(id: 1, serialNumber: 'SN1', model: 'old'),
    ];
    final incoming = [
      Device(serialNumber: 'SN1', model: 'new'),
      Device(serialNumber: 'SN2', model: 'two'),
    ];
    final merged = DeviceImportService.mergeDevices(existing, incoming);
    expect(merged.length, 2);
    final d1 = merged.firstWhere((d) => d.serialNumber == 'SN1');
    expect(d1.model, 'new');
    expect(d1.id, 1);
  });

  test('device import merges by inventory without duplicates', () {
    final existing = [
      Device(id: 2, inventoryNumber: 'PC-0001', model: 'old'),
    ];
    final incoming = [
      Device(inventoryNumber: 'PC-0001', model: 'new'),
    ];
    final merged = DeviceImportService.mergeDevices(existing, incoming);
    expect(merged.length, 1);
    expect(merged.first.model, 'new');
    expect(merged.first.id, 2);
  });

  test('device search filters by query', () {
    final devices = [
      Device(id: 1, model: 'HP', serialNumber: 'SN1', inventoryNumber: 'PC-0001', responsible: 'Ivan', room: '101', hostname: 'host1', ip: '10.0.0.1'),
      Device(id: 2, model: 'Dell', serialNumber: 'SN2', inventoryNumber: 'LT-0002', responsible: 'Petr', room: '102', hostname: 'host2', ip: '10.0.0.2'),
    ];
    final q = 'ivan';
    final filtered = devices.where((d) =>
        d.inventoryNumber.toLowerCase().contains(q) ||
        d.serialNumber.toLowerCase().contains(q) ||
        d.model.toLowerCase().contains(q) ||
        d.responsible.toLowerCase().contains(q) ||
        d.room.toLowerCase().contains(q) ||
        d.hostname.toLowerCase().contains(q) ||
        d.ip.toLowerCase().contains(q)).toList();
    expect(filtered.length, 1);
    expect(filtered.first.responsible, 'Ivan');
  });

  test('cmdb device maps to device and back', () {
    final cmdb = CmdbDevice(
      id: 'd1',
      entity: 'computers',
      deviceType: 'pc',
      inventoryNo: 'PC-0001',
      serialNo: 'SN1',
      model: 'HP',
      owner: 'Ivan',
      cabinet: '101',
      name: 'host1',
      ip: '10.0.0.1',
      mac: 'AA:BB',
      manufactureDate: '2025-01',
    );
    final dev = DeviceCmdbMapper.fromCmdbDevice(cmdb);
    expect(dev.type, 'PC');
    expect(dev.serialNumber, 'SN1');
    expect(dev.inventoryNumber, 'PC-0001');
    final back = DeviceCmdbMapper.toCmdbDevice(dev);
    expect(back.id, 'd1');
    expect(back.serialNo, 'SN1');
    expect(back.mac, 'AA:BB');
  });
}