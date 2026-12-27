import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

import '../utils/code_parser.dart';
import '../utils/validators.dart';

class DeviceScanScreen extends StatefulWidget {
  const DeviceScanScreen({super.key});

  @override
  State<DeviceScanScreen> createState() => _DeviceScanScreenState();
}

class _DeviceScanScreenState extends State<DeviceScanScreen> {
  final MobileScannerController _controller = MobileScannerController(
    detectionSpeed: DetectionSpeed.normal,
    facing: CameraFacing.back,
  );

  String? _lastCode;
  bool _processing = false;
  bool _torchOn = false;

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  Future<void> _handleCode(String code) async {
    if (_processing) return;
    final trimmed = code.trim();
    if (trimmed.isEmpty) return;
    if (Validators.isDuplicateConsecutive(_lastCode, trimmed)) return;

    _processing = true;
    try {
      final parsed = CodeParser.parse(trimmed);
      final serial = parsed.serialNumber.isNotEmpty ? parsed.serialNumber : trimmed;
      _lastCode = trimmed;
      if (mounted) {
        Navigator.pop(context, serial);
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
          FilledButton(onPressed: () => Navigator.pop(ctx, controller.text), child: const Text('Разобрать')),
        ],
      ),
    );
    if (result != null && result.trim().isNotEmpty) {
      await _handleCode(result);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Сканирование'),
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
      body: LayoutBuilder(
        builder: (context, constraints) {
          final size = constraints.biggest;
          final windowWidth = size.width * 0.72;
          final windowHeight = size.height * 0.22;
          final scanWindow = Rect.fromCenter(
            center: Offset(size.width / 2, size.height / 2),
            width: windowWidth,
            height: windowHeight,
          );
          return Stack(
            children: [
              MobileScanner(
                controller: _controller,
                scanWindow: scanWindow,
                onDetect: (capture) {
                  final barcodes = capture.barcodes;
                  if (barcodes.isEmpty) return;
                  final code = barcodes.first.rawValue;
                  if (code != null) _handleCode(code);
                },
              ),
              Positioned.fill(
                child: IgnorePointer(
                  child: CustomPaint(painter: _ScanWindowPainter(scanWindow)),
                ),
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
          );
        },
      ),
    );
  }
}

class _ScanWindowPainter extends CustomPainter {
  final Rect window;
  _ScanWindowPainter(this.window);
  @override
  void paint(Canvas canvas, Size size) {
    final overlay = Path()..addRect(Rect.fromLTWH(0, 0, size.width, size.height));
    final hole = Path()..addRRect(RRect.fromRectAndRadius(window, const Radius.circular(12)));
    final path = Path.combine(PathOperation.difference, overlay, hole);
    canvas.drawPath(path, Paint()..color = Colors.black.withValues(alpha: 0.45));
    final border = Paint()
      ..color = Colors.greenAccent
      ..style = PaintingStyle.stroke
      ..strokeWidth = 3;
    canvas.drawRRect(RRect.fromRectAndRadius(window, const Radius.circular(12)), border);
  }

  @override
  bool shouldRepaint(covariant _ScanWindowPainter oldDelegate) => oldDelegate.window != window;
}