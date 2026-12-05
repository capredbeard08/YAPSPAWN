import 'package:flutter/material.dart';

const studioLime = Color(0xFFB8FF00);
const studioPurple = Color(0xFF8B35FF);
const studioPanel = Color(0xFF17191F);
const studioMuted = Color(0xFF9A9DA8);

class AnalyticsPage extends StatefulWidget {
  const AnalyticsPage({required this.jobs, required this.creators, super.key});
  final List<dynamic> jobs;
  final List<dynamic> creators;
  @override
  State<AnalyticsPage> createState() => _AnalyticsPageState();
}

class _AnalyticsPageState extends State<AnalyticsPage> {
  int range = 30;
  DateTime? dateOf(dynamic value) => value is String ? DateTime.tryParse(value) : null;
  List<dynamic> get filtered {
    final cutoff = DateTime.now().subtract(Duration(days: range));
    return widget.jobs.where((j) { final d = dateOf(j['created_at']); return d != null && d.isAfter(cutoff); }).toList();
  }

  @override
  Widget build(BuildContext context) {
    final jobs = filtered;
    final completed = jobs.where((j) => j['status'] == 'completed').length;
    final failed = jobs.where((j) => j['status'] == 'failed').length;
    final success = jobs.isEmpty ? 0 : (completed * 100 / jobs.length).round();
    final platforms = <String, int>{};
    for (final job in jobs) {
      final p = (job['source_platform'] ?? 'other').toString().toUpperCase();
      platforms[p] = (platforms[p] ?? 0) + 1;
    }
    final days = List<int>.filled(7, 0);
    final now = DateTime.now();
    for (final job in jobs) {
      final d = dateOf(job['created_at']);
      if (d == null) continue;
      final age = now.difference(d).inDays;
      if (age >= 0 && age < 7) days[6 - age]++;
    }
    final maxDay = days.fold<int>(1, (a, b) => a > b ? a : b);
    return ListView(padding: const EdgeInsets.fromLTRB(18, 12, 18, 30), children: [
      Row(children: [
        const Expanded(child: Text('Analytics', style: TextStyle(fontSize: 28, fontWeight: FontWeight.w900))),
        Container(padding: const EdgeInsets.symmetric(horizontal: 12), decoration: BoxDecoration(color: studioPanel, borderRadius: BorderRadius.circular(12)),
          child: DropdownButtonHideUnderline(child: DropdownButton<int>(
            value: range, dropdownColor: studioPanel, style: const TextStyle(color: Colors.white),
            items: const [7, 30, 90].map((v) => DropdownMenuItem(value: v, child: Text('$v days'))).toList(),
            onChanged: (v) => setState(() => range = v ?? 30),
          )),
        ),
      ]),
      const SizedBox(height: 6),
      const Text('Your clipping operation, measured from real job activity.', style: TextStyle(color: studioMuted)),
      const SizedBox(height: 20),
      GridView.count(crossAxisCount: 2, shrinkWrap: true, physics: const NeverScrollableScrollPhysics(), crossAxisSpacing: 10, mainAxisSpacing: 10, childAspectRatio: 1.55,
        children: [
          _metric('CLIPS CREATED', completed.toString(), Icons.movie_creation_outlined, studioLime),
          _metric('SUCCESS RATE', '$success%', Icons.task_alt, studioPurple),
          _metric('INCOMING JOBS', jobs.length.toString(), Icons.input_rounded, Colors.white),
          _metric('FAILED JOBS', failed.toString(), Icons.error_outline, const Color(0xFFFF765E)),
        ],
      ),
      const SizedBox(height: 18),
      _panel(
        title: 'Processing activity',
        subtitle: 'Jobs created over the last seven days',
        child: SizedBox(
          height: 150,
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: List.generate(7, (i) {
              return Expanded(
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 5),
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.end,
                    children: [
                      Text(days[i].toString(),
                          style: const TextStyle(color: studioMuted, fontSize: 11)),
                      const SizedBox(height: 7),
                      AnimatedContainer(
                        duration: const Duration(milliseconds: 250),
                        height: 90 * days[i] / maxDay + 4,
                        decoration: BoxDecoration(
                          color: i == 6 ? studioLime : studioPurple.withOpacity(.8),
                          borderRadius: BorderRadius.circular(7),
                        ),
                      ),
                      const SizedBox(height: 8),
                      Text(
                        ['-6d', '-5d', '-4d', '-3d', '-2d', '-1d', 'Today'][i],
                        style: const TextStyle(color: studioMuted, fontSize: 9),
                      ),
                    ],
                  ),
                ),
              );
            }),
          ),
        ),
      ),
      const SizedBox(height: 14),
      _panel(title: 'Source platforms', subtitle: 'Where queued videos came from',
        child: platforms.isEmpty ? const _empty('No source activity in this period yet.') : Column(children: platforms.entries.map((e) => Padding(
          padding: const EdgeInsets.symmetric(vertical: 7), child: Row(children: [
            Expanded(child: Text(e.key, style: const TextStyle(fontWeight: FontWeight.w700))),
            Text(e.value.toString(), style: const TextStyle(color: studioLime, fontWeight: FontWeight.w800)),
          ]),
        )).toList())),
      const SizedBox(height: 14),
      _panel(title: 'Creator network', subtitle: 'Current creator monitoring',
        child: Row(children: [
          Expanded(child: _miniMetric('Tracked creators', widget.creators.length.toString())),
          Expanded(child: _miniMetric('Monitoring', widget.creators.where((c) => c['monitor_enabled'] == true).length.toString())),
        ])),
      const SizedBox(height: 14),
      Container(padding: const EdgeInsets.all(15), decoration: BoxDecoration(color: const Color(0xFF25202F), borderRadius: BorderRadius.circular(16), border: Border.all(color: studioPurple.withOpacity(.5))),
        child: const Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [Icon(Icons.insights_rounded, color: studioLime), SizedBox(width: 9), Text('Platform audience insights', style: TextStyle(fontWeight: FontWeight.w800))]),
          SizedBox(height: 8),
          Text('Views, watch time, retention, likes, comments, shares and follower growth will appear when official platform analytics access is connected. These figures are not available from the current clipping backend, so they are deliberately not estimated.', style: TextStyle(color: studioMuted, height: 1.45, fontSize: 12)),
        ]),
      ),
    ]);
  }

  Widget _metric(String label, String value, IconData icon, Color accent) => Container(
    padding: const EdgeInsets.all(14), decoration: BoxDecoration(color: studioPanel, borderRadius: BorderRadius.circular(17), border: Border.all(color: Colors.white.withOpacity(.06))),
    child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisAlignment: MainAxisAlignment.spaceBetween, children: [
      Icon(icon, color: accent, size: 21), Text(value, style: const TextStyle(fontSize: 27, fontWeight: FontWeight.w900)),
      Text(label, style: const TextStyle(color: studioMuted, fontSize: 9, letterSpacing: 1, fontWeight: FontWeight.w800)),
    ]),
  );
  Widget _panel({required String title, required String subtitle, required Widget child}) => Container(
    padding: const EdgeInsets.all(16), decoration: BoxDecoration(color: studioPanel, borderRadius: BorderRadius.circular(18), border: Border.all(color: Colors.white.withOpacity(.06))),
    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(title, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w900)), const SizedBox(height: 3),
      Text(subtitle, style: const TextStyle(color: studioMuted, fontSize: 11)), const SizedBox(height: 16), child,
    ]),
  );
  Widget _miniMetric(String label, String value) => Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
    Text(value, style: const TextStyle(fontSize: 25, fontWeight: FontWeight.w900, color: studioLime)),
    Text(label, style: const TextStyle(color: studioMuted, fontSize: 11)),
  ]);
  Widget _empty(String text) => Padding(padding: const EdgeInsets.symmetric(vertical: 12), child: Text(text, style: const TextStyle(color: studioMuted)));
}

class PublishingPage extends StatelessWidget {
  const PublishingPage({required this.jobs, required this.onReview, super.key});
  final List<dynamic> jobs;
  final ValueChanged<Map<String, dynamic>> onReview;
  @override
  Widget build(BuildContext context) {
    final ready = jobs.where((j) => j['status'] == 'completed').toList();
    return ListView(padding: const EdgeInsets.all(18), children: [
      const Text('Publishing', style: TextStyle(fontSize: 28, fontWeight: FontWeight.w900)),
      const SizedBox(height: 5),
      const Text('Review completed clips and send them to connected channels.', style: TextStyle(color: studioMuted)),
      const SizedBox(height: 18),
      Container(padding: const EdgeInsets.all(16), decoration: BoxDecoration(color: studioPanel, borderRadius: BorderRadius.circular(17)),
        child: Row(children: [
          const Icon(Icons.calendar_month_rounded, color: studioLime, size: 28), const SizedBox(width: 12),
          Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            const Text('Publishing workflow', style: TextStyle(fontWeight: FontWeight.w800)),
            Text(ready.length.toString() + ' completed clips ready for review', style: const TextStyle(color: studioMuted, fontSize: 12)),
          ])),
        ]),
      ),
      const SizedBox(height: 14),
      if (ready.isEmpty) const Padding(padding: EdgeInsets.all(20), child: Text('Completed clips will appear here when processing finishes.', style: TextStyle(color: studioMuted))),
      for (final raw in ready) Container(margin: const EdgeInsets.only(bottom: 10), padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(color: studioPanel, borderRadius: BorderRadius.circular(15)),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(raw['metadata_json']?['title'] ?? raw['source_url'] ?? 'Completed clip', maxLines: 2, overflow: TextOverflow.ellipsis, style: const TextStyle(fontWeight: FontWeight.w800)),
          const SizedBox(height: 10),
          Row(children: [
            const Icon(Icons.check_circle, color: studioLime, size: 17), const SizedBox(width: 6),
            const Text('Ready to publish', style: TextStyle(color: studioMuted, fontSize: 11)), const Spacer(),
            FilledButton(style: FilledButton.styleFrom(backgroundColor: studioLime, foregroundColor: Colors.black),
              onPressed: () => onReview(Map<String, dynamic>.from(raw)), child: const Text('Review & publish')),
          ]),
        ]),
      ),
    ]);
  }
}
