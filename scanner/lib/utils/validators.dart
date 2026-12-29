import 'dart:math';
import 'code_parser.dart';

class Validators {
  static final RegExp _ipRegex = RegExp(
    r'^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$',
  );

  static bool isValidIp(String value) {
    final match = _ipRegex.firstMatch(value.trim());
    if (match == null) return false;
    for (var i = 1; i <= 4; i++) {
      final octet = int.tryParse(match.group(i)!);
      if (octet == null || octet < 0 || octet > 255) return false;
    }
    return true;
  }

  static String formatIp(String raw) {
    // Keep digits and dots, collapse multiple dots.
    final cleaned = raw.replaceAll(RegExp(r'[^0-9.]'), '');
    final parts = cleaned.split('.');
    final result = <String>[];
    for (var i = 0; i < parts.length && i < 4; i++) {
      var part = parts[i];
      if (part.length > 3) part = part.substring(0, 3);
      result.add(part);
    }
    return result.join('.');
  }

  static List<String> ipSuggestions() => const [];

  static String formatMac(String raw) {
    // Leave only hex digits, uppercase them and split into pairs.
    final hex = raw.toUpperCase().replaceAll(RegExp(r'[^0-9A-F]'), '');
    final limited = hex.length > 12 ? hex.substring(0, 12) : hex;
    final parts = <String>[];
    for (var i = 0; i < limited.length; i += 2) {
      parts.add(i + 2 <= limited.length ? limited.substring(i, i + 2) : limited.substring(i));
    }
    return parts.join(':');
  }

  static bool isValidMac(String value) {
    final trimmed = value.trim();
    if (trimmed.isEmpty) return true;
    if (!RegExp(r'^[0-9A-Fa-f:.\-]+$').hasMatch(trimmed)) return false;
    final hex = trimmed.replaceAll(RegExp(r'[^0-9A-Fa-f]'), '');
    return hex.length == 12;
  }

  static bool isDuplicateConsecutive(String? lastCode, String newCode) {
    if (lastCode == null) return false;
    return lastCode.trim() == newCode.trim() && newCode.trim().isNotEmpty;
  }

  static List<String> distinctNonEmpty(List<String> values) {
    final set = <String>{};
    for (final v in values) {
      final t = v.trim();
      if (t.isNotEmpty) set.add(t);
    }
    return set.toList()..sort();
  }

  static const List<String> inventoryPrefixes = ['PC', 'LT', 'MON', 'PH', 'PRN'];

  static bool isValidInventoryPrefix(String value) {
    return inventoryPrefixes.contains(value);
  }

  static bool isValidInventoryNumber(String prefix, String number) {
    final p = prefix.trim();
    final n = number.trim();
    if (p.isEmpty && n.isEmpty) return true;
    if (p.isEmpty || n.isEmpty) return false;
    if (!inventoryPrefixes.contains(p)) return false;
    return RegExp(r'^[0-9]+$').hasMatch(n);
  }

  static String buildInventoryNumber(String prefix, String number) {
    final p = prefix.trim();
    final n = number.trim();
    if (p.isEmpty || n.isEmpty) return '';
    return '$p-$n';
  }

  static ParsedCode parseCode(String raw) => CodeParser.parse(raw);

  static String? detectInventoryPrefix(String raw) =>
      CodeParser.parse(raw).suggestedPrefix;

  static String extractModel(String raw) => CodeParser.parse(raw).model;

  static String extractSerialNumber(String raw) =>
      CodeParser.parse(raw).serialNumber;

  static String randomSuffix(int length) {
    const chars = 'abcdefghijklmnopqrstuvwxyz0123456789';
    final rnd = Random();
    return List.generate(length, (_) => chars[rnd.nextInt(chars.length)]).join();
  }
}
