import '../models/device.dart';

class DeviceImportService {
  /// Сливает импортированный список [incoming] в существующий [existing].
  /// Дубли по серийному или инвентарному номеру обновляются, новые добавляются.
  static List<Device> mergeDevices(List<Device> existing, List<Device> incoming) {
    final result = List<Device>.from(existing);
    for (final inc in incoming) {
      final idx = result.indexWhere((d) {
        final serialMatch = inc.serialNumber.trim().isNotEmpty &&
            d.serialNumber.trim() == inc.serialNumber.trim();
        final invMatch = inc.inventoryNumber.trim().isNotEmpty &&
            d.inventoryNumber.trim() == inc.inventoryNumber.trim();
        return serialMatch || invMatch;
      });
      if (idx >= 0) {
        result[idx] = inc.copyWith(id: result[idx].id, createdAt: result[idx].createdAt);
      } else {
        result.add(inc);
      }
    }
    return result;
  }
}