class ParsedCode {
  final String scannedCode;
  final String serialNumber;
  final String model;
  final String? suggestedPrefix;

  const ParsedCode({
    required this.scannedCode,
    this.serialNumber = '',
    this.model = '',
    this.suggestedPrefix,
  });
}

class CodeParser {
  static const Map<String, String> _prefixKeywords = {
    'PC': 'PC',
    'COMPUTER': 'PC',
    'DESKTOP': 'PC',
    'LT': 'LT',
    'LAPTOP': 'LT',
    'NOTEBOOK': 'LT',
    'MON': 'MON',
    'MONITOR': 'MON',
    'PH': 'PH',
    'PHONE': 'PH',
    'MOBILE': 'PH',
    'PRN': 'PRN',
    'PRINTER': 'PRN',
    'MFP': 'PRN',
    'MFU': 'PRN',
    'SCANNER': 'PRN',
  };

  static ParsedCode parse(String raw) {
    final code = raw.trim();
    if (code.isEmpty) {
      return const ParsedCode(scannedCode: '');
    }

    String serial = '';
    String model = '';
    String? prefix;

    // Try URL first.
    final uri = Uri.tryParse(code);
    final isUrl = uri != null && uri.hasScheme && uri.host.isNotEmpty;
    if (isUrl) {
      final query = uri.queryParameters;
      serial = _firstValue(query, const [
        'serial',
        'serial_number',
        'serialnumber',
        'sn',
        's_n',
        'serialno',
      ]);
      model = _firstValue(query, const [
        'model',
        'model_name',
        'modelname',
        'device_model',
        'product',
        'product_name',
        'name',
        'device',
      ]);
      final typeValue = _firstValue(query, const [
        'type',
        'device_type',
        'category',
        'prefix',
        'kind',
      ]);
      prefix = _prefixFromText('$typeValue ${uri.path} $code');

      final segments = uri.pathSegments
          .where((s) => s.trim().isNotEmpty)
          .toList();
      if (model.isEmpty && segments.length >= 2) {
        model = _clean(segments[segments.length - 2]);
      }
      if (serial.isEmpty && segments.isNotEmpty) {
        serial = _clean(segments.last);
      }
    } else {
      // Key=value pairs separated by common delimiters.
      final pairs = _extractPairs(code);
      serial = _valueFromPairs(pairs, const [
        'serial',
        'serial_number',
        'serialnumber',
        'sn',
        's_n',
        'serialno',
      ]);
      model = _valueFromPairs(pairs, const [
        'model',
        'model_name',
        'modelname',
        'device_model',
        'product',
        'product_name',
        'name',
        'device',
      ]);
      final typeValue = _valueFromPairs(pairs, const [
        'type',
        'device_type',
        'category',
        'prefix',
        'kind',
      ]);
      prefix = _prefixFromText('$typeValue $code');
    }

    if (prefix == null) {
      prefix = _prefixFromText(code);
    }

    // Monitor-style path: model/serial already handled above.
    if (serial.isEmpty) {
      serial = code;
    }
    if (model.isEmpty) {
      model = _modelFromCode(code, prefix);
    }

    return ParsedCode(
      scannedCode: code,
      serialNumber: serial,
      model: model,
      suggestedPrefix: prefix,
    );
  }

  static Map<String, String> _extractPairs(String code) {
    final result = <String, String>{};
    final regex = RegExp(r'([A-Za-z_]+)\s*[:=]\s*([^,\s;]+)');
    for (final m in regex.allMatches(code)) {
      result[m.group(1)!.toLowerCase()] = _clean(m.group(2)!);
    }
    return result;
  }

  static String _valueFromPairs(Map<String, String> pairs, List<String> keys) {
    for (final key in keys) {
      final value = pairs[key];
      if (value != null && value.isNotEmpty) return value;
    }
    return '';
  }

  static String _firstValue(Map<String, String> query, List<String> keys) {
    for (final key in keys) {
      final value = query[key];
      if (value != null && value.trim().isNotEmpty) {
        return _clean(value);
      }
    }
    return '';
  }

  static String? _prefixFromText(String text) {
    final upper = text.toUpperCase();
    final tokens = upper.split(RegExp(r'[^A-Z0-9]'));
    final tokenSet = tokens.where((t) => t.isNotEmpty).toSet();

    for (final p in const ['PRN', 'MON', 'LT', 'PH', 'PC']) {
      if (tokenSet.contains(p) ||
          upper.startsWith('$p-') ||
          upper.startsWith('$p ') ||
          upper.contains('/$p/') ||
          upper.contains('$p-')) {
        return p;
      }
    }
    for (final entry in _prefixKeywords.entries) {
      if (tokenSet.contains(entry.key)) {
        return entry.value;
      }
    }
    return null;
  }

  static String _modelFromCode(String code, String? prefix) {
    if (prefix != null && code.toUpperCase().startsWith('$prefix-')) {
      final rest = code.substring(prefix.length + 1).trim();
      // If the rest looks like a serial number, do not treat it as a model.
      if (RegExp(r'^[A-Za-z0-9]+$').hasMatch(rest) && rest.length > 6) {
        return '';
      }
      return rest;
    }
    return '';
  }

  static String _clean(String value) {
    return value.trim().replaceAll(RegExp(r'^["\x27]+|["\x27]+$'), '');
  }
}
