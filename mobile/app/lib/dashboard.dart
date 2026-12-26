import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

import 'clip_review.dart';
import 'engine2_page.dart';
import 'engine3_page.dart';
import 'main.dart' show Api, apiBase;
import 'studio_pages.dart' show AnalyticsPage, AutonomyPage, PublishingPage;
import 'studio_theme.dart';

/// Syncral shell: a top engine switcher (Engine 1 clipping, Engine 2 film,
/// Engine 3 stick studio). Each studio has its own accent, its own tabs and
/// its own home screen with renders and a big Make button.
class Dashboard extends StatefulWidget {
  const Dashboard({required this.token, required this.onLogout, super.key});
  final String token;
  final VoidCallback onLogout;
  @override
  State<Dashboard> createState() => _DashboardState();
}

class _DashboardState extends State<Dashboard> {
  int engine = 0;

  Future<void> openSettings() async {
    await showModalBottomSheet<void>(
      context: context,
      backgroundColor: studioPanelSoft,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(24))),
      builder: (sheetContext) => SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(20, 16, 20, 20),
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
            Center(
              child: Container(width: 44, height: 4, decoration: BoxDecoration(color: studioBorder, borderRadius: BorderRadius.circular(4))),
            ),
            const SizedBox(height: 16),
            const Text('Settings', style: TextStyle(fontSize: 20, fontWeight: FontWeight.w900)),
            const SizedBox(height: 6),
            const Text('Shared across all three studios: YouTube connection, publishing and your sign-in session.',
                style: TextStyle(color: studioMuted, height: 1.4)),
            const SizedBox(height: 14),
            ListTile(
              contentPadding: EdgeInsets.zero,
              leading: const Icon(Icons.lock_outline, color: studioMuted),
              title: const Text('Sign out'),
              subtitle: const Text('Forget this device session', style: TextStyle(color: studioMuted, fontSize: 12)),
              onTap: () {
                Navigator.pop(sheetContext);
                widget.onLogout();
              },
            ),
            const SizedBox(height: 6),
            const Text('STUDIOS', style: TextStyle(color: studioMuted, fontSize: 10, letterSpacing: 1.2, fontWeight: FontWeight.w800)),
            const SizedBox(height: 8),
            const Text('1 Clipping · existing clip pipeline\n2 Film · narrated map films\n3 Stick studio · faceless stick-figure videos',
                style: TextStyle(color: studioMuted, height: 1.5, fontSize: 12)),
          ]),
        ),
      ),
    );
  }

  Widget engineTab(int index, String label, String short, Color accent, IconData icon) {
    final selected = engine == index;
    return Padding(
      padding: const EdgeInsets.only(right: 8),
      child: Material(
        color: studioPanel,
        borderRadius: BorderRadius.circular(18),
        elevation: 0,
        child: Container(
          decoration: BoxDecoration(
            color: selected ? accent.withOpacity(.14) : studioPanel,
            borderRadius: BorderRadius.circular(18),
            border: Border.all(color: selected ? accent : studioBorder, width: selected ? 1.6 : 1),
            boxShadow: studioShadow,
          ),
          child: InkWell(
            borderRadius: BorderRadius.circular(18),
            onTap: () => setState(() => engine = index),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 9),
              child: Row(mainAxisSize: MainAxisSize.min, children: [
                Icon(icon, size: 16, color: selected ? accent : studioMuted),
                const SizedBox(width: 7),
                Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
                  Text('ENGINE ${index + 1}', style: const TextStyle(fontSize: 8, letterSpacing: 1, fontWeight: FontWeight.w900, color: studioMuted)),
                  Text(label, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w900, color: studioInk)),
                ]),
              ]),
            ),
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: studioBg,
      appBar: AppBar(
        backgroundColor: studioBg,
        title: const Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('Syncral', style: TextStyle(fontWeight: FontWeight.w900, letterSpacing: 2)),
          Text('CREATOR STUDIO', style: TextStyle(fontSize: 10, color: studioMuted, letterSpacing: 1.4)),
        ]),
        actions: [
          IconButton(tooltip: 'Settings', onPressed: openSettings, icon: const Icon(Icons.settings_outlined)),
        ],
      ),
      body: Column(children: [
        SizedBox(
          height: 74,
          child: ListView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.fromLTRB(16, 8, 8, 8),
            children: [
              engineTab(0, 'Clipping', 'CLIP', studioLime, Icons.content_cut_rounded),
              engineTab(1, 'Film', 'FILM', studioBlue, Icons.public_rounded),
              engineTab(2, 'Stick studio', 'STICK', studioYellow, Icons.draw_rounded),
            ],
          ),
        ),
        Expanded(
          child: engine == 0
              ? Engine1Studio(key: const ValueKey('engine1'), apiBase: apiBase, token: widget.token, onSettings: openSettings)
              : (engine == 1
                  ? Engine2Studio(key: const ValueKey('engine2'), apiBase: apiBase, token: widget.token, onSettings: openSettings)
                  : Engine3Studio(key: const ValueKey('engine3'), apiBase: apiBase, token: widget.token, onSettings: openSettings)),
        ),
      ]),
    );
  }
}

/// Engine 1 · Clipping: the original Syncral studio, re-homed with its own
/// tabs, lime accent, render thumbnails and a big Make button on home.
class Engine1Studio extends StatefulWidget {
  const Engine1Studio({required this.apiBase, required this.token, this.onSettings, super.key});
  final String apiBase;
  final VoidCallback? onSettings;
  final String token;
  @override
  State<Engine1Studio> createState() => _Engine1StudioState();
}

class _Engine1StudioState extends State<Engine1Studio> {
  static const accent = studioLime;
  late final Api api = Api(widget.apiBase);
  int tab = 0;
  bool loading = false, discovering = false;
  String? error;
  Map<String, dynamic> overview = {};
  Map<String, dynamic> capabilities = {};
  Map<String, dynamic> workerStatus = {};
  List<dynamic> creators = [];
  List<dynamic> jobs = [];

  @override
  void initState() {
    super.initState();
    refresh();
  }

  Future<void> refresh() async {
    setState(() {
      loading = true;
      error = null;
    });
    try {
      final core = await Future.wait([
        api.request('/v1/overview'),
        api.request('/v1/creators'),
        api.request('/v1/jobs'),
      ]);
      final optional = await Future.wait([
        api.request('/v1/worker/status').catchError((_) => <String, dynamic>{'online': false}),
        api.request('/v1/capabilities').catchError((_) => <String, dynamic>{}),
      ]);
      if (!mounted) return;
      setState(() {
        overview = Map<String, dynamic>.from(core[0]);
        creators = List<dynamic>.from(core[1]);
        jobs = List<dynamic>.from(core[2]);
        workerStatus = Map<String, dynamic>.from(optional[0]);
        capabilities = Map<String, dynamic>.from(optional[1]);
      });
    } catch (e) {
      if (mounted) setState(() => error = e.toString().replaceFirst('Exception: ', ''));
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  String platformFromUrl(String value) {
    final host = Uri.tryParse(value)?.host.toLowerCase() ?? '';
    if (host.contains('youtube') || host.contains('youtu.be')) return 'youtube';
    if (host.contains('twitch')) return 'twitch';
    if (host.contains('kick')) return 'kick';
    if (host.contains('facebook') || host.contains('fb.watch')) return 'facebook';
    return 'unknown';
  }

  Future<void> queueVideo(String url, String creatorId) async {
    await api.request('/v1/jobs', method: 'POST', body: {
      'source_platform': platformFromUrl(url),
      'source_url': url,
      if (creatorId.isNotEmpty) 'creator_id': creatorId,
    });
    await refresh();
  }

  Future<void> addCreator(String name, String url) async {
    await api.request('/v1/creators/manual', method: 'POST', body: {'display_name': name, 'profile_url': url});
    await refresh();
  }

  Future<void> retry(String id) async {
    await api.request('/v1/jobs/$id/retry', method: 'POST');
    await refresh();
  }

  Future<void> toggleMonitoring(Map<String, dynamic> creator) async {
    final enabled = creator['monitor_enabled'] == true;
    await api.request('/v1/creators/${creator['id']}/follow?record=${!enabled}', method: 'POST');
    await refresh();
  }

  Future<void> expandDiscoveryPool() async {
    if (discovering) return;
    setState(() => discovering = true);
    final messenger = ScaffoldMessenger.of(context);
    messenger.clearSnackBars();
    messenger.showSnackBar(const SnackBar(duration: Duration(minutes: 2), content: Text('Scanning YouTube creator categories. This can take a little while…')));
    try {
      final result = await api.request('/v1/discovery/expand', method: 'POST').timeout(const Duration(seconds: 120));
      await refresh();
      if (!mounted) return;
      final added = result is Map ? result['added'] ?? 0 : 0;
      messenger.clearSnackBars();
      messenger.showSnackBar(SnackBar(content: Text('Discovery finished. Added $added new creators.')));
    } catch (e) {
      if (!mounted) return;
      messenger.clearSnackBars();
      messenger.showSnackBar(SnackBar(content: Text('Creator discovery failed: ${e.toString().replaceFirst('Exception: ', '')}')));
    } finally {
      if (mounted) setState(() => discovering = false);
    }
  }

  Future<void> searchCreators(String query) async {
    final results = await api.request('/v1/discovery/search?q=${Uri.encodeQueryComponent(query)}', method: 'POST') as List<dynamic>;
    if (!mounted) return;
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: studioPanelSoft,
      builder: (context) => SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(18),
          children: [
            const Text('Discovery results', style: TextStyle(fontSize: 20, fontWeight: FontWeight.w900)),
            for (final result in results)
              ListTile(
                title: Text(result['candidate']['display_name'] ?? 'Creator'),
                subtitle: Text(result['candidate']['profile_url'] ?? '', maxLines: 1, overflow: TextOverflow.ellipsis),
                trailing: result['already_added'] == true
                    ? const Chip(label: Text('Added'))
                    : IconButton(
                        icon: const Icon(Icons.person_add_alt_1),
                        onPressed: () async {
                          Navigator.pop(context);
                          await api.request('/v1/discovery/import', method: 'POST', body: Map<String, dynamic>.from(result['candidate']));
                          await refresh();
                        },
                      ),
              ),
          ],
        ),
      ),
    );
  }

  Future<void> showQueueDialog() async {
    final url = TextEditingController();
    String creatorId = '';
    await showDialog(
      context: context,
      builder: (dialogContext) => StatefulBuilder(
        builder: (dialogContext, setDialog) => AlertDialog(
          backgroundColor: studioPanel,
          title: const Text('Make a clip'),
          content: Column(mainAxisSize: MainAxisSize.min, children: [
            TextField(controller: url, decoration: const InputDecoration(labelText: 'Video URL', hintText: 'Paste a video link')),
            const SizedBox(height: 12),
            DropdownButtonFormField<String>(
              value: creatorId,
              decoration: const InputDecoration(labelText: 'Creator (optional)'),
              items: [
                const DropdownMenuItem(value: '', child: Text('No creator linked')),
                ...creators.map((c) => DropdownMenuItem<String>(value: c['id'].toString(), child: Text(c['display_name'] ?? 'Creator', overflow: TextOverflow.ellipsis))),
              ],
              onChanged: (value) => setDialog(() => creatorId = value ?? ''),
            ),
          ]),
          actions: [
            TextButton(onPressed: () => Navigator.pop(dialogContext), child: const Text('Cancel')),
            FilledButton(
              style: FilledButton.styleFrom(backgroundColor: accent, foregroundColor: Colors.black),
              onPressed: () async {
                try {
                  await queueVideo(url.text.trim(), creatorId);
                  if (dialogContext.mounted) Navigator.pop(dialogContext);
                } catch (e) {
                  if (mounted) {
                    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.toString())));
                  }
                }
              },
              child: const Text('Add to queue'),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> showAddCreatorDialog() async {
    final name = TextEditingController();
    final url = TextEditingController();
    await showDialog(
      context: context,
      builder: (dialogContext) => AlertDialog(
        backgroundColor: studioPanel,
        title: const Text('Add creator'),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          TextField(controller: name, decoration: const InputDecoration(labelText: 'Creator name')),
          const SizedBox(height: 10),
          TextField(controller: url, decoration: const InputDecoration(labelText: 'YouTube / Twitch / Kick URL')),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialogContext), child: const Text('Cancel')),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: accent, foregroundColor: Colors.black),
            onPressed: () async {
              try {
                await addCreator(name.text.trim(), url.text.trim());
                if (dialogContext.mounted) Navigator.pop(dialogContext);
              } catch (e) {
                if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.toString())));
              }
            },
            child: const Text('Save creator'),
          ),
        ],
      ),
    );
  }

  Widget _errorCard(String message) => Container(
        margin: const EdgeInsets.only(bottom: 12),
        padding: const EdgeInsets.all(13),
        decoration: BoxDecoration(
          color: studioDangerSoft,
          borderRadius: BorderRadius.circular(14),
          border: Border.all(color: studioDanger.withOpacity(.35)),
        ),
        child: Text(message, style: const TextStyle(color: studioInk, height: 1.4)),
      );

  Widget stat(String label, String value, IconData icon) => Container(
        padding: const EdgeInsets.all(15),
        decoration: studioCard(),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Icon(icon, color: accent),
          const SizedBox(height: 10),
          Text(value, style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w900)),
          Text(label, style: const TextStyle(color: studioMuted, fontSize: 11)),
        ]),
      );

  String _jobTitle(Map<String, dynamic> raw) {
    final meta = raw['metadata_json'];
    final result = raw['result_json'];
    final title = (meta is Map ? meta['title'] : null) ?? (result is Map ? result['hook'] : null) ?? raw['source_url'] ?? 'Video job';
    return title.toString();
  }

  Widget overviewPage() => RefreshIndicator(
        onRefresh: refresh,
        color: accent,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(18, 8, 18, 30),
          children: [
            const Text('Clipping', style: TextStyle(fontSize: 28, fontWeight: FontWeight.w900)),
            const SizedBox(height: 4),
            const Text('Turn source videos into ready-to-post vertical clips.', style: TextStyle(color: studioMuted, fontSize: 12)),
            const SizedBox(height: 14),
            BigMakeButton(label: 'Make a clip', icon: Icons.content_cut_rounded, accent: accent, onPressed: showQueueDialog),
            byHomeStatus(),
            if (error != null) _errorCard(error!),
            const SizedBox(height: 16),
            Container(
              padding: const EdgeInsets.all(15),
              decoration: studioCard(),
              child: Row(children: [
                Container(
                  width: 42,
                  height: 42,
                  decoration: BoxDecoration(color: accent.withOpacity(.12), borderRadius: BorderRadius.circular(13)),
                  child: const Icon(Icons.cloud_done_rounded, color: accent),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    const Text('WORKSPACE STATUS', style: TextStyle(fontSize: 9, letterSpacing: 1.2, color: studioMuted, fontWeight: FontWeight.w800)),
                    const SizedBox(height: 4),
                    Text(workerStatus['online'] == true ? 'Cloud worker online' : 'Cloud worker not detected', style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 14)),
                    Text('${workerStatus['count'] ?? 0} worker instance(s) · Remote processing', style: const TextStyle(color: studioMuted, fontSize: 11)),
                  ]),
                ),
                Icon(Icons.circle, size: 9, color: workerStatus['online'] == true ? accent : studioDanger),
              ]),
            ),
            const SizedBox(height: 14),
            GridView.count(
              crossAxisCount: 2,
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              crossAxisSpacing: 10,
              mainAxisSpacing: 10,
              childAspectRatio: 1.6,
              children: [
                stat('Creators tracked', '${overview['creators'] ?? '—'}', Icons.groups_rounded),
                stat('Monitoring', '${overview['monitored_creators'] ?? '—'}', Icons.radar_rounded),
                stat('Queued clips', '${overview['queued'] ?? '—'}', Icons.queue_rounded),
                stat('Completed', '${overview['completed'] ?? '—'}', Icons.check_circle_outline_rounded),
              ],
            ),
            const SizedBox(height: 18),
            Row(children: [
              const Expanded(child: Text('Discover creators', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w900))),
              TextButton(onPressed: () => setState(() => tab = 2), child: const Text('All creators')),
            ]),
            const Text('Search YouTube creators across the categories you actually watch.', style: TextStyle(color: studioMuted, fontSize: 12)),
            const SizedBox(height: 10),
            Wrap(spacing: 8, runSpacing: 8, children: [
              for (final category in const ['Comedy', 'Podcasts', 'Reactions', 'Lifestyle', 'Sports', 'Music', 'Interviews', 'Gaming', 'Food', 'Pop culture', 'News & commentary', 'Education'])
                ActionChip(
                  label: Text(category),
                  backgroundColor: studioPanel,
                  side: const BorderSide(color: studioBorder),
                  labelStyle: const TextStyle(color: studioInk, fontSize: 11, fontWeight: FontWeight.w600),
                  onPressed: () => searchCreators('$category creators'),
                ),
            ]),
            const SizedBox(height: 16),
            Container(
              padding: const EdgeInsets.all(16),
              decoration: studioCard(),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                const Text('Service readiness', style: TextStyle(fontWeight: FontWeight.w800)),
                const SizedBox(height: 10),
                for (final entry in capabilities.entries)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 4),
                    child: Row(children: [
                      Icon(entry.value == true ? Icons.check_circle : Icons.radio_button_unchecked, size: 15, color: entry.value == true ? accent : const Color(0xFF9A948A)),
                      const SizedBox(width: 8),
                      Expanded(child: Text(entry.key.replaceAll('_', ' '), style: const TextStyle(fontSize: 11, color: studioInk))),
                      Text(entry.value == true ? 'Ready' : 'Not configured', style: const TextStyle(fontSize: 10, color: studioMuted)),
                    ]),
                  ),
                const SizedBox(height: 5),
                const Text('Configuration indicators are not live provider tests.', style: TextStyle(fontSize: 10, color: studioMuted)),
              ]),
            ),
          ],
        ),
      );

  Widget byHomeStatus() {
    final recent = jobs.take(6).toList();
    if (recent.isEmpty) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(top: 20),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        const Text('YOUR RENDERS', style: TextStyle(color: studioMuted, fontSize: 11, letterSpacing: 1.2, fontWeight: FontWeight.w800)),
        const SizedBox(height: 10),
        GridView.builder(
          shrinkWrap: true,
          physics: const NeverScrollableScrollPhysics(),
          itemCount: recent.length,
          gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(crossAxisCount: 2, crossAxisSpacing: 12, mainAxisSpacing: 12, childAspectRatio: 0.58),
          itemBuilder: (context, i) {
            final raw = Map<String, dynamic>.from(recent[i] as Map);
            final status = (raw['status'] ?? 'queued').toString();
            return RenderThumb(
              title: _jobTitle(raw),
              subtitle: (raw['source_platform'] ?? '').toString().toUpperCase(),
              status: status == 'processing' ? 'rendering' : status,
              accent: accent,
              onTap: raw['status'] == 'completed'
                  ? () => Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (_) => ClipReviewScreen(apiBase: widget.apiBase, token: widget.token, job: raw),
                      ),
                    )
                  : null,
            );
          },
        ),
      ]),
    );
  }

  Widget creatorsPage() => RefreshIndicator(
        onRefresh: refresh,
        color: accent,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(18, 8, 18, 30),
          children: [
            Row(children: [
              const Expanded(child: Text('Creators', style: TextStyle(fontSize: 26, fontWeight: FontWeight.w900))),
              IconButton(tooltip: 'Add a creator manually', onPressed: showAddCreatorDialog, icon: const Icon(Icons.person_add_alt_1)),
            ]),
            SizedBox(
              width: double.infinity,
              child: FilledButton.icon(
                style: FilledButton.styleFrom(backgroundColor: accent, foregroundColor: Colors.black, padding: const EdgeInsets.symmetric(vertical: 14)),
                onPressed: discovering ? null : expandDiscoveryPool,
                icon: discovering ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)) : const Icon(Icons.auto_awesome_rounded),
                label: Text(discovering ? 'Scanning creator network…' : 'Expand creator discovery'),
              ),
            ),
            const SizedBox(height: 12),
            CreatorSearch(onSearch: searchCreators),
            const SizedBox(height: 12),
            if (creators.isEmpty)
              Container(
                padding: const EdgeInsets.all(18),
                decoration: studioCard(),
                child: const Text('No creators yet. Expand discovery, search by topic, or add one manually.', style: TextStyle(color: studioMuted)),
              ),
            for (final raw in creators)
              Container(
                margin: const EdgeInsets.only(bottom: 10),
                decoration: studioCard(),
                child: ListTile(
                  title: Text(raw['display_name'] ?? 'Creator', style: const TextStyle(fontWeight: FontWeight.w700)),
                  subtitle: Text('${raw['platform']} · ${raw['monitor_enabled'] == true ? 'Monitoring' : 'Paused'}', style: const TextStyle(color: studioMuted)),
                  trailing: IconButton(
                    tooltip: raw['monitor_enabled'] == true ? 'Pause monitoring' : 'Resume monitoring',
                    icon: Icon(raw['monitor_enabled'] == true ? Icons.pause_circle_outline : Icons.play_circle_outline, color: accent),
                    onPressed: raw['monitor_supported'] == true || raw['monitor_enabled'] == true ? () => toggleMonitoring(Map<String, dynamic>.from(raw)) : null,
                  ),
                ),
              ),
          ],
        ),
      );

  Widget jobsPage() => RefreshIndicator(
        onRefresh: refresh,
        color: accent,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(18, 8, 18, 30),
          children: [
            Row(children: [
              const Expanded(child: Text('Content library', style: TextStyle(fontSize: 26, fontWeight: FontWeight.w900))),
              TextButton.icon(onPressed: showQueueDialog, icon: const Icon(Icons.link_rounded, size: 18), label: const Text('Add manually')),
            ]),
            if (jobs.isEmpty)
              Container(
                padding: const EdgeInsets.all(18),
                decoration: studioCard(),
                child: const Text('No clips yet. Discover creators to build your incoming feed. Adding a video link remains optional.', style: TextStyle(color: studioMuted, height: 1.4)),
              ),
            for (final raw in jobs)
              Container(
                margin: const EdgeInsets.only(bottom: 12),
                padding: const EdgeInsets.all(15),
                decoration: studioCard(),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(_jobTitle(Map<String, dynamic>.from(raw as Map)), maxLines: 2, overflow: TextOverflow.ellipsis, style: const TextStyle(fontWeight: FontWeight.w800)),
                  const SizedBox(height: 8),
                  Row(children: [
                    Container(
                      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
                      decoration: BoxDecoration(color: studioCoralSoft, borderRadius: BorderRadius.circular(8)),
                      child: Text((raw['status'] ?? 'unknown').toString().toUpperCase(), style: const TextStyle(color: studioInk, fontSize: 10, fontWeight: FontWeight.w800, letterSpacing: 0.8)),
                    ),
                    const Spacer(),
                    if (raw['status'] == 'failed')
                      TextButton.icon(onPressed: () => retry(raw['id']), icon: const Icon(Icons.refresh), label: const Text('Retry')),
                  ]),
                  if (raw['failure_reason'] != null) Text(raw['failure_reason'].toString(), style: const TextStyle(color: studioDanger, fontSize: 12)),
                  if (raw['status'] == 'completed')
                    Padding(
                      padding: const EdgeInsets.only(top: 8),
                      child: SizedBox(
                        width: double.infinity,
                        child: OutlinedButton.icon(
                          onPressed: () => Navigator.push(
                            context,
                            MaterialPageRoute(builder: (_) => ClipReviewScreen(apiBase: widget.apiBase, token: widget.token, job: Map<String, dynamic>.from(raw))),
                          ),
                          icon: const Icon(Icons.play_circle_outline),
                          label: const Text('Review clip & publish'),
                        ),
                      ),
                    ),
                ]),
              ),
          ],
        ),
      );

  Widget body() {
    switch (tab) {
      case 1:
        return AnalyticsPage(jobs: jobs, creators: creators);
      case 2:
        return creatorsPage();
      case 3:
        return jobsPage();
      case 4:
        return PublishingPage(
          jobs: jobs,
          onReview: (job) => Navigator.push(
            context,
            MaterialPageRoute(builder: (_) => ClipReviewScreen(apiBase: widget.apiBase, token: widget.token, job: job)),
          ),
        );
      case 5:
        return AutonomyPage(apiBase: widget.apiBase, token: widget.token);
      default:
        return overviewPage();
    }
  }

  int get pillIndex => tab == 0 ? 0 : (tab == 3 ? 1 : (tab == 1 ? 2 : 3));

  Future<void> openMore() async {
    await showModalBottomSheet<void>(
      context: context,
      backgroundColor: studioPanelSoft,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(28))),
      builder: (sheetContext) => SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 16),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Center(child: Container(width: 44, height: 4, decoration: BoxDecoration(color: studioBorder, borderRadius: BorderRadius.circular(4)))),
            const SizedBox(height: 10),
            ListTile(leading: const Icon(Icons.people_outline), title: const Text('Creators'), onTap: () { Navigator.pop(sheetContext); setState(() => tab = 2); }),
            ListTile(leading: const Icon(Icons.send_outlined), title: const Text('Publish'), onTap: () { Navigator.pop(sheetContext); setState(() => tab = 4); }),
            ListTile(leading: const Icon(Icons.smart_toy_outlined), title: const Text('Autonomy'), onTap: () { Navigator.pop(sheetContext); setState(() => tab = 5); }),
            const Divider(color: studioBorder),
            ListTile(leading: const Icon(Icons.settings_outlined), title: const Text('Settings'), onTap: () { Navigator.pop(sheetContext); widget.onSettings?.call(); }),
          ]),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        backgroundColor: Colors.transparent,
        body: loading && overview.isEmpty
            ? const Center(child: CircularProgressIndicator(color: studioCoral))
            : SafeArea(bottom: false, child: body()),
        bottomNavigationBar: FloatingPillBar(
          icons: const [Icons.home_outlined, Icons.video_library_outlined, Icons.query_stats_outlined, Icons.more_horiz],
          labels: const ['Home', 'Library', 'Insights', 'More'],
          activeIndex: pillIndex,
          onTap: (i) {
            if (i == 0) setState(() => tab = 0);
            if (i == 1) setState(() => tab = 3);
            if (i == 2) setState(() => tab = 1);
            if (i == 3) openMore();
          },
        ),
      );
}

/// Engine 2 · Film: home with recent film renders and a big Make button, plus
/// the existing film studio (script, render, review, publish) under its own tab.
class Engine2Studio extends StatefulWidget {
  const Engine2Studio({required this.apiBase, required this.token, this.onSettings, super.key});
  final String apiBase;
  final String token;
  final VoidCallback? onSettings;
  @override
  State<Engine2Studio> createState() => _Engine2StudioState();
}

class _Engine2StudioState extends State<Engine2Studio> {
  static const accent = studioBlue;
  int tab = 0;
  bool loading = false;
  String? error;
  List<Map<String, dynamic>> runs = [];

  Map<String, String> get headers => {'Accept': 'application/json', 'Authorization': 'Bearer ${widget.token}'};

  @override
  void initState() {
    super.initState();
    loadRuns();
  }

  Future<void> loadRuns() async {
    setState(() => loading = true);
    try {
      final response = await http.get(Uri.parse('${widget.apiBase}/v1/engine2/runs'), headers: headers).timeout(const Duration(seconds: 30));
      final data = response.body.isEmpty ? [] : jsonDecode(response.body);
      if (!mounted) return;
      if (response.statusCode >= 200 && response.statusCode < 300 && data is List) {
        setState(() {
          runs = List<Map<String, dynamic>>.from(data.map((e) => Map<String, dynamic>.from(e as Map)));
          error = null;
        });
      } else {
        final detail = data is Map ? data['detail'] : null;
        setState(() => error = detail is String ? detail : 'Could not load film renders (HTTP ${response.statusCode}).');
      }
    } catch (e) {
      if (mounted) setState(() => error = e.toString().replaceFirst('Exception: ', ''));
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  String statusLabel(Map<String, dynamic> item) {
    final status = item['status']?.toString();
    if (status == 'completed') {
      switch (item['conclusion']?.toString()) {
        case 'success':
          return 'Ready';
        case 'cancelled':
          return 'Cancelled';
        default:
          return 'Failed';
      }
    }
    return status == 'queued' ? 'Queued' : 'Rendering';
  }

  String whenLabel(Map<String, dynamic> item) {
    final time = DateTime.tryParse(item['created_at']?.toString() ?? '')?.toLocal();
    if (time == null) return 'Film render';
    final hh = time.hour.toString().padLeft(2, '0');
    final mm = time.minute.toString().padLeft(2, '0');
    return '${time.day}/${time.month}  $hh:$mm';
  }

  Widget homeTab() => RefreshIndicator(
        onRefresh: loadRuns,
        color: accent,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(18, 8, 18, 30),
          children: [
            const Text('Film', style: TextStyle(fontSize: 28, fontWeight: FontWeight.w900)),
            const SizedBox(height: 4),
            const Text('Documentary map films with narration, written and rendered in the cloud.', style: TextStyle(color: studioMuted, fontSize: 12)),
            const SizedBox(height: 14),
            BigMakeButton(
              label: 'Make a film',
              icon: Icons.movie_creation_rounded,
              accent: accent,
              onPressed: () => setState(() => tab = 1),
            ),
            if (error != null)
              Container(
                margin: const EdgeInsets.only(top: 12),
                padding: const EdgeInsets.all(13),
                decoration: BoxDecoration(color: studioDangerSoft, borderRadius: BorderRadius.circular(14), border: Border.all(color: studioDanger.withOpacity(.35))),
                child: Text(error!, style: const TextStyle(color: studioInk, height: 1.4)),
              ),
            const SizedBox(height: 20),
            const Text('YOUR FILMS', style: TextStyle(color: studioMuted, fontSize: 11, letterSpacing: 1.2, fontWeight: FontWeight.w800)),
            const SizedBox(height: 10),
            if (loading && runs.isEmpty)
              const Padding(padding: EdgeInsets.all(18), child: Center(child: CircularProgressIndicator(color: accent)))
            else if (runs.isEmpty)
              Container(
                padding: const EdgeInsets.all(18),
                decoration: studioCard(),
                child: const Text('No film renders yet. Tap "Make a film" to write and render one.', style: TextStyle(color: studioMuted, height: 1.4)),
              )
            else
              GridView.builder(
                shrinkWrap: true,
                physics: const NeverScrollableScrollPhysics(),
                itemCount: runs.length > 8 ? 8 : runs.length,
                gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(crossAxisCount: 2, crossAxisSpacing: 12, mainAxisSpacing: 12, childAspectRatio: 0.62),
                itemBuilder: (context, i) {
                  final item = runs[i];
                  return RenderThumb(
                    title: whenLabel(item),
                    subtitle: (item['branch'] ?? '').toString(),
                    status: statusLabel(item),
                    accent: accent,
                    onTap: () => setState(() => tab = 1),
                  );
                },
              ),
          ],
        ),
      );

  Widget recentTab() => RefreshIndicator(
        onRefresh: loadRuns,
        color: studioCoral,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(18, 8, 18, 30),
          children: [
            const Text('Recent films', style: TextStyle(fontSize: 28, fontWeight: FontWeight.w900)),
            const SizedBox(height: 4),
            const Text('Every film render in this workspace, newest first.', style: TextStyle(color: studioMuted, fontSize: 12)),
            const SizedBox(height: 14),
            if (error != null)
              Container(
                margin: const EdgeInsets.only(bottom: 12),
                padding: const EdgeInsets.all(13),
                decoration: BoxDecoration(color: studioDangerSoft, borderRadius: BorderRadius.circular(14), border: Border.all(color: studioDanger.withOpacity(.35))),
                child: Text(error!, style: const TextStyle(color: studioInk, height: 1.4)),
              ),
            if (loading && runs.isEmpty)
              const Padding(padding: EdgeInsets.all(18), child: Center(child: CircularProgressIndicator(color: studioCoral)))
            else if (runs.isEmpty)
              Container(
                padding: const EdgeInsets.all(18),
                decoration: studioCard(),
                child: const Text('No film renders yet. Tap the plus on Home to write and render one.', style: TextStyle(color: studioMuted, height: 1.4)),
              )
            else
              for (final item in runs)
                Padding(
                  padding: const EdgeInsets.only(bottom: 10),
                  child: Material(
                    color: studioPanel,
                    borderRadius: BorderRadius.circular(20),
                    child: InkWell(
                      borderRadius: BorderRadius.circular(20),
                      onTap: () => setState(() => tab = 1),
                      child: Container(
                        padding: const EdgeInsets.all(14),
                        decoration: studioCard(),
                        child: Row(children: [
                          Container(
                            width: 44,
                            height: 44,
                            decoration: BoxDecoration(color: studioBlueSoft, borderRadius: BorderRadius.circular(14)),
                            child: const Icon(Icons.movie_creation_outlined, color: studioBlue),
                          ),
                          const SizedBox(width: 12),
                          Expanded(
                            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                              Text(whenLabel(item), style: const TextStyle(fontWeight: FontWeight.w900, color: studioInk)),
                              const SizedBox(height: 3),
                              Text((item['branch'] ?? '').toString(), style: const TextStyle(color: studioMuted, fontSize: 12), maxLines: 1, overflow: TextOverflow.ellipsis),
                            ]),
                          ),
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
                            decoration: BoxDecoration(color: studioCoralSoft, borderRadius: BorderRadius.circular(10)),
                            child: Text(statusLabel(item).toUpperCase(), style: const TextStyle(fontSize: 10, fontWeight: FontWeight.w900, color: studioInk)),
                          ),
                        ]),
                      ),
                    ),
                  ),
                ),
          ],
        ),
      );

  Future<void> openMore() async {
    await showModalBottomSheet<void>(
      context: context,
      backgroundColor: studioPanelSoft,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(28))),
      builder: (sheetContext) => SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 16),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Center(child: Container(width: 44, height: 4, decoration: BoxDecoration(color: studioBorder, borderRadius: BorderRadius.circular(4)))),
            const SizedBox(height: 10),
            ListTile(leading: const Icon(Icons.settings_outlined), title: const Text('Settings'), onTap: () { Navigator.pop(sheetContext); widget.onSettings?.call(); }),
          ]),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        backgroundColor: Colors.transparent,
        body: SafeArea(
          bottom: false,
          child: tab == 0
              ? homeTab()
              : (tab == 1
                  ? Engine2Page(apiBase: widget.apiBase, token: widget.token, accent: studioCoral)
                  : recentTab()),
        ),
        bottomNavigationBar: FloatingPillBar(
          icons: const [Icons.home_outlined, Icons.movie_creation_outlined, Icons.video_library_outlined, Icons.more_horiz],
          labels: const ['Home', 'Film studio', 'Recent', 'More'],
          activeIndex: tab,
          onTap: (value) {
            if (value == 3) {
              openMore();
              return;
            }
            setState(() => tab = value);
            if (value == 0) loadRuns();
          },
        ),
      );
}

class CreatorSearch extends StatefulWidget {
  const CreatorSearch({required this.onSearch, super.key});
  final ValueChanged<String> onSearch;
  @override
  State<CreatorSearch> createState() => _CreatorSearchState();
}

class _CreatorSearchState extends State<CreatorSearch> {
  final controller = TextEditingController();
  @override
  void dispose() {
    controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Row(children: [
        Expanded(
          child: TextField(
            controller: controller,
            decoration: const InputDecoration(hintText: 'Search comedy, podcasts, sports, music…', prefixIcon: Icon(Icons.search), isDense: true),
            onSubmitted: (value) {
              if (value.trim().length >= 2) widget.onSearch(value.trim());
            },
          ),
        ),
        const SizedBox(width: 8),
        FilledButton(
          style: FilledButton.styleFrom(backgroundColor: studioLime, foregroundColor: Colors.black),
          onPressed: () {
            if (controller.text.trim().length >= 2) widget.onSearch(controller.text.trim());
          },
          child: const Text('Find'),
        ),
      ]);
}
