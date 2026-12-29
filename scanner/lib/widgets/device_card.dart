import 'package:flutter/material.dart';
import '../models/device.dart';

/// Card for one device on the mini-CMDB («Техника») screen.
class DeviceCard extends StatelessWidget {
  final Device device;
  final VoidCallback onTap;

  const DeviceCard({super.key, required this.device, required this.onTap});

  static IconData iconForType(String type) {
    switch (type) {
      case 'LT':
        return Icons.laptop;
      case 'MON':
        return Icons.monitor;
      case 'PH':
        return Icons.smartphone;
      case 'PRN':
        return Icons.print_outlined;
      case 'PC':
      default:
        return Icons.desktop_windows_outlined;
    }
  }

  static String labelForType(String type) {
    switch (type) {
      case 'ALL':
        return 'Все';
      case 'PC':
        return 'ПК';
      case 'LT':
        return 'Ноутбук';
      case 'MON':
        return 'Монитор';
      case 'PH':
        return 'Телефон';
      case 'PRN':
        return 'Принтер';
      default:
        return type;
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final serial = device.serialNumber.trim();
    final title = device.model.trim().isNotEmpty
        ? device.model.trim()
        : (serial.isNotEmpty ? serial : 'Устройство');

    final details = <(IconData, String)>[
      if (device.inventoryNumber.trim().isNotEmpty)
        (Icons.confirmation_number_outlined, device.inventoryNumber.trim()),
      if (serial.isNotEmpty && serial != title) (Icons.qr_code_2, serial),
      if (device.responsible.trim().isNotEmpty)
        (Icons.person_outline, device.responsible.trim()),
      if (device.room.trim().isNotEmpty)
        (Icons.meeting_room_outlined, 'Каб. ${device.room.trim()}'),
      if (device.hostname.trim().isNotEmpty)
        (Icons.dns_outlined, device.hostname.trim()),
      if (device.ip.trim().isNotEmpty) (Icons.lan_outlined, device.ip.trim()),
      if (device.mac.trim().isNotEmpty)
        (Icons.fingerprint, device.mac.trim()),
    ];

    return Card(
      margin: const EdgeInsets.symmetric(horizontal: 12, vertical: 5),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Container(
                width: 44,
                height: 44,
                decoration: BoxDecoration(
                  color: scheme.primaryContainer,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Icon(
                  iconForType(device.type),
                  color: scheme.onPrimaryContainer,
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Expanded(
                          child: Text(
                            title,
                            style: theme.textTheme.titleMedium
                                ?.copyWith(fontWeight: FontWeight.w600),
                            maxLines: 2,
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                        const SizedBox(width: 8),
                        Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 8,
                            vertical: 2,
                          ),
                          decoration: BoxDecoration(
                            color: scheme.secondaryContainer,
                            borderRadius: BorderRadius.circular(8),
                          ),
                          child: Text(
                            labelForType(device.type),
                            style: theme.textTheme.labelSmall
                                ?.copyWith(color: scheme.onSecondaryContainer),
                          ),
                        ),
                      ],
                    ),
                    if (details.isNotEmpty) const SizedBox(height: 6),
                    for (final item in details)
                      Padding(
                        padding: const EdgeInsets.only(top: 2),
                        child: Row(
                          children: [
                            Icon(
                              item.$1,
                              size: 16,
                              color: scheme.onSurfaceVariant,
                            ),
                            const SizedBox(width: 6),
                            Expanded(
                              child: Text(
                                item.$2,
                                style: theme.textTheme.bodySmall
                                    ?.copyWith(color: scheme.onSurfaceVariant),
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                          ],
                        ),
                      ),
                  ],
                ),
              ),
              Padding(
                padding: const EdgeInsets.only(top: 8, left: 4),
                child: Icon(Icons.chevron_right, color: scheme.onSurfaceVariant),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
