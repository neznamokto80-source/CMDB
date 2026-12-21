import 'package:flutter/material.dart';
import 'screens/scanner_screen.dart';
import 'screens/day_list_screen.dart';
import 'screens/summary_screen.dart';
import 'screens/about_screen.dart';

void main() {
  runApp(const CmdbScannerApp());
}

class CmdbScannerApp extends StatelessWidget {
  const CmdbScannerApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'CMDB Сканер',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(seedColor: Colors.blue),
        useMaterial3: true,
      ),
      home: const HomeShell(),
    );
  }
}

class HomeShell extends StatefulWidget {
  const HomeShell({super.key});

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> {
  int _index = 0;

  final _screens = const [
    ScannerScreen(),
    DayListScreen(),
    SummaryScreen(),
    AboutScreen(),
  ];

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: _screens[_index],
      bottomNavigationBar: NavigationBar(
        selectedIndex: _index,
        onDestinationSelected: (i) => setState(() => _index = i),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.qr_code_scanner), label: 'Сканер'),
          NavigationDestination(icon: Icon(Icons.list), label: 'Список'),
          NavigationDestination(icon: Icon(Icons.summarize), label: 'Итог'),
          NavigationDestination(icon: Icon(Icons.info_outline), label: 'О программе'),
        ],
      ),
    );
  }
}
