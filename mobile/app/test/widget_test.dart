import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:syncral/main.dart';
import 'package:syncral/studio_pages.dart';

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
}
