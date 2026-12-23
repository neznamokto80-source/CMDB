import '../models/cmdb_exchange.dart';

class CmdbImportService {
  /// Сливает импортированный список [incoming] в существующий [existing].
  /// Записи с одинаковым id заменяются импортированными; новые добавляются.
  /// Возвращает объединённый список.
  static List<CmdbDevice> mergeDevices(List<CmdbDevice> existing, List<CmdbDevice> incoming) {
    final map = <String, CmdbDevice>{};
    for (final d in existing) {
      map[d.id] = d;
    }
    for (final d in incoming) {
      map[d.id] = d;
    }
    return map.values.toList();
  }

  /// Сливает справочники: объединяет уникальные значения.
  static List<String> mergeStrings(List<String> existing, List<String> incoming) {
    final set = <String>{...existing, ...incoming};
    return set.toList()..sort();
  }
}
