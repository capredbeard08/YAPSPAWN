import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:yapspawn/main.dart';

void main() {
  testWidgets('YAPSPAWN login screen renders', (tester) async {
    await tester.pumpWidget(
      MaterialApp(home: LoginPage(onConnected: (_) {})),
    );
    expect(find.text('YAPSPAWN'), findsOneWidget);
    expect(find.text('Connect securely'), findsOneWidget);
  });
}
