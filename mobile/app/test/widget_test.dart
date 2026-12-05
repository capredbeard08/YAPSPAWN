import 'package:flutter_test/flutter_test.dart';
import 'package:yapspawn/main.dart';

void main() {
  testWidgets('YAPSPAWN app starts', (tester) async {
    await tester.pumpWidget(const YapspawnApp());
    expect(find.text('YAPSPAWN'), findsOneWidget);
  });
}
