import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:syncral/main.dart';
import 'package:syncral/studio_pages.dart';
import 'package:syncral/dashboard.dart';
import 'package:syncral/engine3_page.dart';

import 'package:syncral/studio_theme.dart';

void main() {
  testWidgets('Syncral login screen renders', (tester) async {
    await tester.pumpWidget(MaterialApp(home: LoginPage(onConnected: (_) {})));
    expect(find.text('Syncral'), findsOneWidget);
    expect(find.text('Continue with Google'), findsOneWidget);
    expect(find.textContaining('authorised Google account'), findsOneWidget);
    expect(find.byType(TextField), findsNothing);
  });

  testWidgets('analytics displays real operational metrics without inventing audience data', (tester) async {
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: AnalyticsPage(
          jobs: [
            {'status': 'completed', 'created_at': DateTime.now().toIso8601String(), 'source_platform': 'youtube'},
            {'status': 'failed', 'created_at': DateTime.now().toIso8601String(), 'source_platform': 'twitch'},
          ],
          creators: [
            {'monitor_enabled': true},
            {'monitor_enabled': false},
          ],
        ),
      ),
    ));
    expect(find.text('CLIPS CREATED'), findsOneWidget);
    expect(find.text('1'), findsWidgets);
    // Analytics is a lazy ListView; build each off-screen section before
    // asserting its content is present in the widget tree.
    await tester.scrollUntilVisible(
      find.text('YOUTUBE'),
      300,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.text('YOUTUBE'), findsOneWidget);
    expect(find.text('TWITCH'), findsOneWidget);

    await tester.scrollUntilVisible(
      find.text('Platform audience insights'),
      300,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.text('Platform audience insights'), findsOneWidget);
    expect(find.textContaining('not estimated'), findsOneWidget);
  });

  testWidgets('analytics empty state renders safely', (tester) async {
    await tester.pumpWidget(const MaterialApp(
      home: Scaffold(body: AnalyticsPage(jobs: [], creators: [])),
    ));
    expect(find.text('0%'), findsOneWidget);
    await tester.scrollUntilVisible(
      find.text('No source activity in this period yet.'),
      300,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.text('No source activity in this period yet.'), findsOneWidget);
  });

  testWidgets('engine switcher swaps the whole studio', (tester) async {
    await tester.pumpWidget(const MaterialApp(home: Dashboard(token: 'test-token', onLogout: _noop)));
    await tester.pump();
    expect(find.text('ENGINE 1'), findsOneWidget);
    expect(find.text('ENGINE 2'), findsOneWidget);
    expect(find.text('ENGINE 3'), findsOneWidget);
    expect(find.text('Clipping'), findsWidgets);
    await tester.tap(find.text('Stick studio'));
    await tester.pump();
    expect(find.text('Stick Studio'), findsOneWidget);
    expect(find.text("Make today's batch"), findsOneWidget);
    await tester.tap(find.text('Film'));
    await tester.pump();
    expect(find.text('Make a film'), findsWidgets);
  });

  testWidgets('stick studio shows niche, count and the make button', (tester) async {
    await tester.pumpWidget(const MaterialApp(
      home: Scaffold(body: Engine3Studio(apiBase: 'https://example.invalid', token: 'test-token')),
    ));
    await tester.pump();
    expect(find.text('Stick Studio'), findsOneWidget);
    expect(find.text("Make today's batch"), findsOneWidget);
    expect(find.byType(FloatingPillBar), findsOneWidget);
    await tester.tap(find.byIcon(Icons.movie_filter_outlined));
    await tester.pump();
    expect(find.text('Batch studio'), findsOneWidget);
    expect(find.byType(Slider), findsOneWidget);
    await tester.tap(find.byIcon(Icons.payments_outlined));
    await tester.pump();
    expect(find.text('Earnings estimate'), findsOneWidget);
    expect(find.textContaining('estimate'), findsWidgets);
  });
}

void _noop() {}
