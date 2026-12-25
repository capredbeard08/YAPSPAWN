import 'dart:async';

import 'package:flutter/material.dart';

import 'studio_pages.dart' show studioLime, studioMuted, studioPanel;

typedef Engine2Call = Future<dynamic> Function(String path, {Map<String, dynamic>? body, Duration timeout});

/// A week of Engine 2 films: write the scripts, read them once, approve them
/// together, and the server renders and uploads them one after another.
class Engine2BatchPage extends StatefulWidget {
  const Engine2BatchPage({required this.api, required this.channels, super.key});
  final Engine2Call api;
  final List<Map<String, dynamic>> channels;
  @override
  State<Engine2BatchPage> createState() => _Engine2BatchPageState();
}

class _Engine2BatchPageState extends State<Engine2BatchPage> {
  List<Map<String, dynamic>> jobs = [];
  Timer? refresher;
  int count = 7, perDay = 1, written = 0;
  String release = 'private';
  TimeOfDay startTime = const TimeOfDay(hour: 9, minute: 0);
  DateTime startDay = DateTime.now().add(const Duration(days: 1));
  bool writing = false, busy = false, stopRequested = false;
  String? error, notice, selectedChannel;

  String message(Object e) => e.toString().replaceFirst('Exception: ', '');

  @override
  void initState() {
    super.initState();
    if (widget.channels.isNotEmpty) selectedChannel = widget.channels.first['channel_id'].toString();
    load();
    tickQueue();
    refresher = Timer.periodic(const Duration(seconds: 30), (_) {
      load();
      tickQueue();
    });
  }

  @override
  void dispose() {
    refresher?.cancel();
    super.dispose();
  }

  Future<void> load() async {
    try {
      final data = await widget.api('/v1/engine2/queue');
      final loaded = List<Map<String, dynamic>>.from((data as List).map((item) => Map<String, dynamic>.from(item as Map)));
      if (mounted) setState(() { jobs = loaded; notice = null; });
    } catch (e) {
      if (mounted) setState(() => notice = 'Could not refresh: ${message(e)}');
    }
  }

  Future<void> tickQueue() async {
    try {
      await widget.api('/v1/engine2/queue/tick', body: <String, dynamic>{});
    } catch (_) {
      // The next refresh reports a connection problem if there is one.
    }
  }

  Future<bool> confirm(String heading, String body, String action) async {
    final result = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(heading),
        content: Text(body),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialogContext, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(dialogContext, true), child: Text(action)),
        ],
      ),
    );
    return result ?? false;
  }

  Future<void> writeDrafts() async {
    setState(() { writing = true; stopRequested = false; written = 0; error = null; });
    try {
      for (var i = 0; i < count && !stopRequested; i++) {
        await widget.api('/v1/engine2/queue/draft', body: <String, dynamic>{}, timeout: const Duration(seconds: 170));
        if (!mounted) return;
        setState(() => written = i + 1);
        await load();
      }
    } catch (e) {
      if (mounted) setState(() => error = 'Stopped after $written script(s): ${message(e)}');
    } finally {
      if (mounted) setState(() => writing = false);
    }
  }

  Future<void> act(String id, String action, {Duration timeout = const Duration(seconds: 45)}) async {
    setState(() { busy = true; error = null; });
    try {
      await widget.api('/v1/engine2/queue/$id/$action', body: <String, dynamic>{}, timeout: timeout);
      await load();
    } catch (e) {
      if (mounted) setState(() => error = message(e));
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  DateTime get firstRelease => DateTime(startDay.year, startDay.month, startDay.day, startTime.hour, startTime.minute);

  Future<void> approveAll() async {
    final drafts = jobs.where((j) => j['status'] == 'draft').length;
    if (drafts == 0) return;
    if (release != 'private' && widget.channels.isEmpty) {
      setState(() => error = 'Connect a YouTube channel in the Publish tab first.');
      return;
    }
    final summary = release == 'scheduled'
        ? 'The first film is released ${firstRelease.toString().substring(0, 16)}, then $perDay a day.'
        : release == 'private'
            ? 'Each film is uploaded as private. You publish them yourself.'
            : 'Each film is uploaded as $release as soon as it is rendered.';
    final ok = await confirm('Approve $drafts film(s)?', '$summary\n\nThey render one after another and upload automatically.', 'Approve and start');
    if (!ok) return;
    setState(() { busy = true; error = null; });
    try {
      await widget.api('/v1/engine2/queue/approve-all', body: {
        'release': release,
        'per_day': perDay,
        'start_at': firstRelease.toUtc().toIso8601String(),
        if (selectedChannel != null) 'channel_id': selectedChannel,
      });
      await widget.api('/v1/engine2/queue/tick', body: <String, dynamic>{});
      await load();
    } catch (e) {
      if (mounted) setState(() => error = message(e));
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> pickDay() async {
    final picked = await showDatePicker(
      context: context,
      initialDate: startDay,
      firstDate: DateTime.now(),
      lastDate: DateTime.now().add(const Duration(days: 60)),
    );
    if (picked != null && mounted) setState(() => startDay = picked);
  }

  Future<void> pickTime() async {
    final picked = await showTimePicker(context: context, initialTime: startTime);
    if (picked != null && mounted) setState(() => startTime = picked);
  }

  BoxDecoration get cardDecoration => BoxDecoration(
        color: studioPanel,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: Colors.white12),
      );

  String statusLabel(String status) {
    switch (status) {
      case 'draft':
        return 'Draft';
      case 'queued':
        return 'Waiting to render';
      case 'rendering':
        return 'Rendering';
      case 'rendered':
        return 'Uploading';
      case 'published':
        return 'Uploaded';
      case 'failed':
        return 'Failed';
      case 'skipped':
        return 'Skipped';
      default:
        return status;
    }
  }

  Color statusColor(String status) {
    if (status == 'published') return studioLime;
    if (status == 'failed') return const Color(0xFFFF765E);
    return studioMuted;
  }

  String releaseLabel(Map<String, dynamic> job) {
    final at = DateTime.tryParse(job['publish_at']?.toString() ?? '')?.toLocal();
    if (job['privacy'] == 'scheduled' && at != null) return 'Releases ${at.toString().substring(0, 16)}';
    return 'Visibility: ${job['privacy']}';
  }

  Widget draftTile(Map<String, dynamic> job) {
    final scenes = job['scenes'] is List ? job['scenes'] as List : const [];
    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      decoration: cardDecoration,
      child: Theme(
        data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
        child: ExpansionTile(
          title: Text(job['title']?.toString() ?? '', style: const TextStyle(fontWeight: FontWeight.w800)),
          subtitle: Text(job['topic']?.toString() ?? '', style: const TextStyle(color: studioMuted)),
          childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 14),
          expandedCrossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(job['narration']?.toString() ?? '', style: const TextStyle(height: 1.45)),
            const SizedBox(height: 8),
            Text('Scenes: ${scenes.map((s) => (s as Map)['title']).join(' > ')}', style: const TextStyle(color: studioMuted, fontSize: 12)),
            const SizedBox(height: 10),
            Row(children: [
              OutlinedButton.icon(
                onPressed: busy || writing ? null : () => act(job['id'].toString(), 'swap', timeout: const Duration(seconds: 170)),
                icon: const Icon(Icons.swap_horiz_rounded),
                label: const Text('Swap topic'),
              ),
              const SizedBox(width: 10),
              OutlinedButton.icon(
                onPressed: busy || writing ? null : () => act(job['id'].toString(), 'skip'),
                icon: const Icon(Icons.close_rounded),
                label: const Text('Skip'),
              ),
            ]),
          ],
        ),
      ),
    );
  }

  Widget queueTile(Map<String, dynamic> job) {
    final status = job['status']?.toString() ?? '';
    final lines = <String>[releaseLabel(job)];
    if (job['video_url'] != null) lines.add(job['video_url'].toString());
    if (job['applied_privacy'] != null) lines.add('YouTube applied: ${job['applied_privacy']}');
    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.all(14),
      decoration: cardDecoration,
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Expanded(child: Text(job['title']?.toString() ?? '', style: const TextStyle(fontWeight: FontWeight.w800))),
          Text(statusLabel(status), style: TextStyle(color: statusColor(status), fontWeight: FontWeight.w800)),
        ]),
        const SizedBox(height: 4),
        Text(lines.join('\n'), style: const TextStyle(color: studioMuted, fontSize: 12, height: 1.4)),
        if (job['error'] != null) Padding(padding: const EdgeInsets.only(top: 6), child: Text(job['error'].toString(), style: const TextStyle(color: Color(0xFFFF765E), fontSize: 12))),
        if (status == 'failed' || status == 'queued')
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Row(children: [
              if (status == 'failed') OutlinedButton(onPressed: busy ? null : () => act(job['id'].toString(), 'retry'), child: const Text('Retry')),
              if (status == 'failed') const SizedBox(width: 10),
              OutlinedButton(onPressed: busy ? null : () => act(job['id'].toString(), 'skip'), child: const Text('Skip')),
            ]),
          ),
      ]),
    );
  }

  Widget planCard() => Container(
        padding: const EdgeInsets.all(16),
        decoration: cardDecoration,
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Text('Plan a week', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
          const SizedBox(height: 6),
          const Text(
            'Write several scripts, read them once, and approve them together. The server renders them one after another and uploads each one.',
            style: TextStyle(color: studioMuted, height: 1.4),
          ),
          const SizedBox(height: 12),
          Text('Films: $count', style: const TextStyle(fontWeight: FontWeight.w700)),
          Slider(
            value: count.toDouble(),
            min: 1,
            max: 7,
            divisions: 6,
            label: '$count',
            activeColor: studioLime,
            onChanged: writing ? null : (value) => setState(() => count = value.round()),
          ),
          DropdownButtonFormField<String>(
            value: release,
            decoration: const InputDecoration(labelText: 'When they go out'),
            items: const [
              DropdownMenuItem(value: 'private', child: Text('Upload as private (I publish them)')),
              DropdownMenuItem(value: 'scheduled', child: Text('Release on a schedule')),
              DropdownMenuItem(value: 'unlisted', child: Text('Upload as unlisted')),
              DropdownMenuItem(value: 'public', child: Text('Publish as soon as ready')),
            ],
            onChanged: (value) => setState(() => release = value ?? 'private'),
          ),
          if (release == 'scheduled') ...[
            const SizedBox(height: 10),
            Row(children: [
              Expanded(child: OutlinedButton.icon(onPressed: pickDay, icon: const Icon(Icons.event_outlined), label: Text(startDay.toString().substring(0, 10)))),
              const SizedBox(width: 10),
              Expanded(child: OutlinedButton.icon(onPressed: pickTime, icon: const Icon(Icons.schedule_outlined), label: Text(startTime.format(context)))),
            ]),
            const SizedBox(height: 10),
            DropdownButtonFormField<int>(
              value: perDay,
              decoration: const InputDecoration(labelText: 'Films per day'),
              items: const [
                DropdownMenuItem(value: 1, child: Text('1 a day')),
                DropdownMenuItem(value: 2, child: Text('2 a day')),
                DropdownMenuItem(value: 3, child: Text('3 a day')),
                DropdownMenuItem(value: 4, child: Text('4 a day')),
              ],
              onChanged: (value) => setState(() => perDay = value ?? 1),
            ),
          ],
          const SizedBox(height: 14),
          FilledButton.icon(
            onPressed: writing || busy ? null : writeDrafts,
            icon: writing ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)) : const Icon(Icons.auto_awesome),
            label: Text(writing ? 'Writing script $written of $count...' : 'Write $count script${count == 1 ? '' : 's'}'),
            style: FilledButton.styleFrom(backgroundColor: studioLime, foregroundColor: Colors.black, padding: const EdgeInsets.symmetric(vertical: 15)),
          ),
          if (writing)
            TextButton(onPressed: () => setState(() => stopRequested = true), child: const Text('Stop after this one')),
        ]),
      );

  @override
  Widget build(BuildContext context) {
    final drafts = jobs.where((j) => j['status'] == 'draft').toList();
    final others = jobs.where((j) => j['status'] != 'draft' && j['status'] != 'skipped').toList();
    return Scaffold(
      appBar: AppBar(
        title: const Text('Weekly batch'),
        actions: [IconButton(tooltip: 'Refresh', onPressed: () { load(); tickQueue(); }, icon: const Icon(Icons.refresh_rounded))],
      ),
      body: ListView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 40), children: [
        planCard(),
        if (error != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(error!, style: const TextStyle(color: Color(0xFFFF765E)))),
        if (notice != null) Padding(padding: const EdgeInsets.only(top: 8), child: Text(notice!, style: const TextStyle(color: studioMuted, fontSize: 12))),
        if (drafts.isNotEmpty) ...[
          const Padding(padding: EdgeInsets.only(top: 22, bottom: 8), child: Text('SCRIPTS TO REVIEW', style: TextStyle(color: studioMuted, fontSize: 11, letterSpacing: 1.2, fontWeight: FontWeight.w800))),
          for (final job in drafts) draftTile(job),
          FilledButton.icon(
            onPressed: busy || writing ? null : approveAll,
            icon: const Icon(Icons.check_circle_outline),
            label: Text('Approve all ${drafts.length} and start'),
            style: FilledButton.styleFrom(backgroundColor: studioLime, foregroundColor: Colors.black, padding: const EdgeInsets.symmetric(vertical: 15)),
          ),
        ],
        if (others.isNotEmpty) ...[
          const Padding(padding: EdgeInsets.only(top: 22, bottom: 8), child: Text('QUEUE', style: TextStyle(color: studioMuted, fontSize: 11, letterSpacing: 1.2, fontWeight: FontWeight.w800))),
          for (final job in others) queueTile(job),
        ],
        const Padding(
          padding: EdgeInsets.only(top: 18),
          child: Text(
            'The queue moves forward whenever the app is open. To keep it moving overnight, the server can also be nudged by a free external timer.',
            style: TextStyle(color: studioMuted, fontSize: 12, height: 1.4),
          ),
        ),
      ]),
    );
  }
}
