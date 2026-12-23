import '../models/cmdb_exchange.dart';

class ModelAutofill {
  /// Заполняет пустые поля в [current] значениями из [model].
  /// Заполненные поля не меняются.
  static Map<String, String?> apply(CmdbModel model, Map<String, String?> current) {
    final result = Map<String, String?>.from(current);

    void setIfEmpty(String key, String? value) {
      if ((result[key] ?? '').trim().isEmpty && (value ?? '').trim().isNotEmpty) {
        result[key] = value;
      }
    }

    setIfEmpty('cpu', model.cpu);
    setIfEmpty('disk_gb', model.diskGb?.toString());
    setIfEmpty('manufacture_date', model.manufactureDate);
    setIfEmpty('diagonal', model.diagonal);

    if ((result['warranty_until'] ?? '').trim().isEmpty) {
      final until = computeWarrantyUntil(model.manufactureDate, model.warrantyMonths);
      if (until != null && until.isNotEmpty) {
        result['warranty_until'] = until;
      } else if ((model.warrantyUntil ?? '').trim().isNotEmpty) {
        result['warranty_until'] = model.warrantyUntil;
      }
    }

    return result;
  }

  /// Вычисляет дату окончания гарантии как manufactureDate + warrantyMonths.
  /// manufactureDate в формате "YYYY-MM". Возвращает "YYYY-MM".
  static String? computeWarrantyUntil(String? manufactureDate, int? warrantyMonths) {
    if (manufactureDate == null || manufactureDate.trim().isEmpty) return null;
    if (warrantyMonths == null || warrantyMonths <= 0) return null;
    final parts = manufactureDate.trim().split('-');
    if (parts.length < 2) return null;
    final y = int.tryParse(parts[0]);
    final m = int.tryParse(parts[1]);
    if (y == null || m == null) return null;
    var total = y * 12 + (m - 1) + warrantyMonths;
    final ny = total ~/ 12;
    final nm = (total % 12) + 1;
    return '${ny.toString().padLeft(4, '0')}-${nm.toString().padLeft(2, '0')}';
  }
}
