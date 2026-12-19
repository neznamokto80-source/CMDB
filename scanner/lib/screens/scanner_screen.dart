import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:mobile_scanner/mobile_scanner.dart';
import '../db/database_helper.dart';
import '../models/entry.dart';
import '../utils/validators.dart';

class ScannerScreen extends StatefulWidget {
  const ScannerScreen({super.key});

  @override
  State<ScannerScreen> createState() => _ScannerScreenState();
}

class _ScannerScreenState extends State<ScannerScreen> {
  final MobileScannerController _controller = MobileScannerController(
    detectionSpeed: DetectionSpeed.normal,
    facing: CameraFacing.back,
  );

  String? _lastCode;
  bool _processing = false;
  bool _torchOn = false;

  Future<void> _handleCode(String code) async {
    if (_processing) return;
    _processing = true;
    try {
      final trimmed = code.trim();
      if (trimmed.isEmpty) return;
      if (Validators.isDuplicateConsecutive(_lastCode, trimmed)) {
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(content: Text('Уже в списке')),
          );
        }
        return;
      }
      final entry = Entry(scannedCode: trimmed);
      await DatabaseHelper.instance.insertEntry(entry);
      _lastCode = trimmed;
      HapticFeedback.lightImpact();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Добавлено: $trimmed')),
        );
      }
    } finally {
      await Future.delayed(const Duration(milliseconds: 800));
      _processing = false;
    }
  }

  Future<void> _manualInput() async {
    final controller = TextEditingController();
    final result = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Ввести код вручную'),
        content: TextField(
          controller: controller,
          autofocus: true,
          decoration: const InputDecoration(hintText: 'Серийный номер / код'),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Отмена')),
          FilledButton(onPressed: () => Navigator.pop(ctx, controller.text), child: const Text('Добавить')),
        ],
      ),
    );
    if (result != null && result.trim().isNotEmpty) {
      await _handleCode(result);
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Сканер'),
        actions: [
          IconButton(
            icon: Icon(_torchOn ? Icons.flash_on : Icons.flash_off),
            onPressed: () async {
              await _controller.toggleTorch();
              setState(() => _torchOn = !_torchOn);
            },
          ),
        ],
      ),
      body: Stack(
        children: [
          MobileScanner(
            controller: _controller,
            onDetect: (capture) {
              final barcodes = capture.barcodes;
              if (barcodes.isEmpty) return;
              final code = barcodes.first.rawValue;
              if (code != null) _handleCode(code);
            },
          ),
          Positioned(
            bottom: 24,
            left: 0,
            right: 0,
            child: Center(
              child: FilledButton.icon(
                onPressed: _manualInput,
                icon: const Icon(Icons.keyboard),
                label: const Text('Ввести вручную'),
              ),
            ),
          ),
        ],
      ),
    );
  }
}
