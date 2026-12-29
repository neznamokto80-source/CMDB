import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:cmdb_scanner/models/device.dart';
import 'package:cmdb_scanner/widgets/device_card.dart';

void main() {
  testWidgets('device card shows model, fields, type and reacts to tap',
      (tester) async {
    var tapped = false;
    final device = Device(
      type: 'PC',
      model: 'HP ProDesk 400',
      serialNumber: 'SN-001',
      inventoryNumber: 'PC-0001',
      responsible: 'Иванов',
      room: '101',
      hostname: 'pc-101',
      ip: '10.0.0.5',
      mac: 'AA:BB:CC:DD:EE:FF',
    );
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: DeviceCard(device: device, onTap: () => tapped = true),
        ),
      ),
    );
    expect(find.text('HP ProDesk 400'), findsOneWidget);
    expect(find.text('ПК'), findsOneWidget);
    expect(find.text('PC-0001'), findsOneWidget);
    expect(find.text('SN-001'), findsOneWidget);
    expect(find.text('Иванов'), findsOneWidget);
    expect(find.text('Каб. 101'), findsOneWidget);
    expect(find.text('pc-101'), findsOneWidget);
    expect(find.text('10.0.0.5'), findsOneWidget);
    expect(find.text('AA:BB:CC:DD:EE:FF'), findsOneWidget);
    expect(find.byIcon(Icons.desktop_windows_outlined), findsOneWidget);
    await tester.tap(find.byType(InkWell));
    expect(tapped, true);
  });

  test('device card maps type to icon and label', () {
    expect(DeviceCard.iconForType('PC'), Icons.desktop_windows_outlined);
    expect(DeviceCard.iconForType('LT'), Icons.laptop);
    expect(DeviceCard.iconForType('MON'), Icons.monitor);
    expect(DeviceCard.iconForType('PH'), Icons.smartphone);
    expect(DeviceCard.iconForType('PRN'), Icons.print_outlined);
    expect(DeviceCard.labelForType('ALL'), 'Все');
    expect(DeviceCard.labelForType('LT'), 'Ноутбук');
    expect(DeviceCard.labelForType('PRN'), 'Принтер');
  });
}
