import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';
import 'package:video_player/video_player.dart';

import 'app_events.dart';
import 'studio_theme.dart';
import 'youtube_shorts.dart';

/// Engine 3 · Stick Studio: faceless stick-figure videos (white drawings on
/// black, big title, yellow captions). A batch runs in the background worker;
/// the app shows progress, then each finished video to play, share or upload
/// through the shared YouTube Shorts rules.
class Engine3Studio extends StatefulWidget {
  const Engine3Studio({required this.apiBase, required this.token, this.onSettings, super.key});
  final String apiBase;
  final String token;
  final VoidCallback? onSettings;
  @override
  State<Engine3Studio> createState() => Engine3StudioState();
}

class Engine3StudioState extends State<Engine3Studio> {
  static const accent = studioYellow;
  final niche = TextEditingController(text: 'money, mindset and psychology');
  int count = 3;
  int tab = 0;
  bool busy = false, loaded = false, statusLoading = true;
  String? error, notice;
  Map<String, dynamic> writerStatus = {};
  List<Map<String, dynamic>> batches = [];
  String? activeBatchId;
  Timer? poller;
  int perDay = 3;
  List<int> viewPresets = [500, 5000, 15000];
  Map<String, dynamic>? estimateData;
  bool estimateLoading = false;

  Map<String, String> get headers => {'Accept': 'application/json', 'Authorization': 'Bearer ${widget.token}'};

  String message(Object e) => e.toString().replaceFirst('Exception: ', '');

  Future<dynamic> api(String path, {Map<String, dynamic>? body, String method = '', Duration timeout = const Duration(seconds: 45)}) async {
    final uri = Uri.parse('${widget.apiBase}$path');
    http.Response? response;
    for (var attempt = 0; attempt < 3; attempt++) {
      try {
        response = body == null
            ? (method == 'DELETE' ? await http.delete(uri, headers: headers).timeout(timeout) : await http.get(uri, headers: headers).timeout(timeout))
            : await http.post(uri, headers: {...headers, 'Content-Type': 'application/json'}, body: jsonEncode(body)).timeout(timeout);
        if (!(body == null ? [502, 503, 504] : [503]).contains(response.statusCode)) break;
      } on TimeoutException {
        if (body != null) rethrow;
      } on http.ClientException {
        if (body != null) rethrow;
      }
      await Future<void>.delayed(const Duration(seconds: 4));
    }
    if (response == null) throw Exception('The server did not respond. Try again in a minute.');
    dynamic data;
    try {
      data = response.body.isEmpty ? {} : jsonDecode(response.body);
    } catch (_) {
      data = {'detail': response.body};
    }
    if (response.statusCode < 200 || response.statusCode >= 300) {
      final detail = data is Map ? data['detail'] : null;
      throw Exception(detail is String ? detail : 'Server returned HTTP ${response.statusCode}');
    }
    return data;
  }

  @override
  void initState() {
    super.initState();
    loadAll();
  }

  @override
  void dispose() {
    poller?.cancel();
    niche.dispose();
    super.dispose();
  }

  Future<void> loadAll() async {
    await Future.wait([loadStatus(), loadBatches(), loadEstimate()]);
  }

  Future<void> loadStatus() async {
    try {
      final data = Map<String, dynamic>.from(await api('/v1/engine3/status') as Map);
      if (mounted) setState(() => writerStatus = data);
    } catch (_) {
      // The server reports missing configuration on batch creation.
    } finally {
      if (mounted) setState(() => statusLoading = false);
    }
  }

  Future<void> loadBatches() async {
    try {
      final data = await api('/v1/engine3/batches');
      final loaded = List<Map<String, dynamic>>.from((data as List).map((e) => Map<String, dynamic>.from(e as Map)));
      if (!mounted) return;
      setState(() {
        batches = loaded;
        loaded0 = true;
      });
      final active = activeBatchId != null ? batchById(activeBatchId!) : (loaded.isNotEmpty ? loaded.first : null);
      if (active != null) {
        activeBatchId = active['id']?.toString();
        final status = active['status']?.toString();
        if (status == 'queued' || status == 'processing') {
          startPolling();
        } else {
          poller?.cancel();
        }
      }
    } catch (e) {
      if (mounted) setState(() => error = message(e));
    }
  }

  bool loaded0 = false;
  Map<String, dynamic>? batchById(String id) {
    for (final b in batches) {
      if (b['id']?.toString() == id) return b;
    }
    return null;
  }

  Map<String, dynamic>? get activeBatch => activeBatchId == null ? null : batchById(activeBatchId!);

  void startPolling() {
    if (poller != null && poller!.isActive) return;
    poller = Timer.periodic(const Duration(seconds: 5), (_) => pollActive());
  }

  Future<void> pollActive() async {
    final id = activeBatchId;
    if (id == null) return;
    try {
      final data = Map<String, dynamic>.from(await api('/v1/engine3/batches/$id') as Map);
      if (!mounted) return;
      setState(() {
        final index = batches.indexWhere((b) => b['id']?.toString() == id);
        if (index >= 0) {
          batches[index] = data;
        } else {
          batches.insert(0, data);
        }
      });
      final status = data['status']?.toString();
      if (status == 'completed' || status == 'failed') {
        poller?.cancel();
      }
    } catch (_) {
      // The next poll tries again.
    }
  }

  Future<void> makeBatch() async {
    if (busy) return;
    setState(() {
      busy = true;
      error = null;
      notice = null;
    });
    try {
      final data = Map<String, dynamic>.from(await api('/v1/engine3/batches', body: {
        'niche': niche.text.trim().isEmpty ? 'money, mindset and psychology' : niche.text.trim(),
        'count': count,
      }) as Map);
      if (!mounted) return;
      setState(() {
        batches.insert(0, data);
        activeBatchId = data['id']?.toString();
        tab = 1;
      });
      startPolling();
      pollActive();
    } catch (e) {
      if (mounted) setState(() => error = message(e));
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> loadEstimate() async {
    setState(() => estimateLoading = true);
    try {
      final views = viewPresets.join(',');
      final data = Map<String, dynamic>.from(await api('/v1/engine3/estimate?per_day=$perDay&views=$views') as Map);
      if (mounted) setState(() => estimateData = data);
    } catch (e) {
      if (mounted) setState(() => error = message(e));
    } finally {
      if (mounted) setState(() => estimateLoading = false);
    }
  }

  void openVideo(Map<String, dynamic> video) {
    Navigator.push(
      context,
      MaterialPageRoute(
        builder: (_) => _Engine3PlayerPage(
          apiBase: widget.apiBase,
          token: widget.token,
          video: video,
        ),
      ),
    );
  }

  Future<void> openUpload(Map<String, dynamic> video) async {
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      backgroundColor: studioPanelSoft,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(24))),
      builder: (_) => _Engine3UploadSheet(
        apiBase: widget.apiBase,
        token: widget.token,
        video: video,
        onPublished: () {
          setState(() => notice = 'Upload finished. Check the video status inside the upload panel.');
        },
      ),
    );
    final id = activeBatchId;
    if (id != null) pollActive();
  }

  Future<void> shareVideo(Map<String, dynamic> video) async {
    try {
      final id = video['id']?.toString();
      if (id == null) return;
      final dir = await getTemporaryDirectory();
      final file = File('${dir.path}/syncral_engine3_$id.mp4');
      if (!await file.exists() || await file.length() == 0) {
        final client = http.Client();
        try {
          final request = http.Request('GET', Uri.parse('${widget.apiBase}/v1/engine3/videos/$id/video'))
            ..headers.addAll({'Authorization': 'Bearer ${widget.token}'});
          final response = await client.send(request).timeout(const Duration(seconds: 180));
          if (response.statusCode != 200) throw Exception('Server returned HTTP ${response.statusCode}');
          await response.stream.pipe(file.openWrite());
        } finally {
          client.close();
        }
      }
      final title = (video['title'] is List ? (video['title'] as List).join(' ') : (video['title'] ?? '')).toString();
      final caption = shortsCaption(video['caption']?.toString() ?? title, video['tags']);
      await Share.shareXFiles([XFile(file.path, mimeType: 'video/mp4')], text: caption);
    } catch (e) {
      if (mounted) setState(() => error = 'The video could not be shared: ${message(e)}');
    }
  }

  List<Map<String, dynamic>> get allVideos {
    final out = <Map<String, dynamic>>[];
    for (final b in batches) {
      final videos = b['videos'];
      if (videos is List) {
        for (final v in videos) {
          if (v is Map) out.add({...Map<String, dynamic>.from(v), 'batch_id': b['id']});
        }
      }
    }
    return out;
  }

  Widget homeTab() {
    final videos = allVideos;
    final ready = videos.where((v) => v['status'] == 'ready').toList();
    final active = activeBatch;
    final activeRunning = active != null && (active['status'] == 'queued' || active['status'] == 'processing');
    return ListView(
      padding: const EdgeInsets.fromLTRB(18, 8, 18, 30),
      children: [
        Row(children: [
          const Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('Stick Studio', style: TextStyle(fontSize: 28, fontWeight: FontWeight.w900)),
              SizedBox(height: 4),
              Text('White stick drawings, yellow captions, 64-75 seconds.', style: TextStyle(color: studioMuted, fontSize: 12)),
            ]),
          ),
          IconButton(tooltip: 'Refresh', onPressed: loadAll, icon: const Icon(Icons.refresh_rounded)),
        ]),
        const SizedBox(height: 14),
        BigMakeButton(
          label: activeRunning ? 'Batch is rendering…' : "Make today's batch",
          icon: Icons.video_camera_back_rounded,
          accent: accent,
          busy: busy,
          onPressed: () {
            if (activeRunning) {
              setState(() {
                activeBatchId = active['id']?.toString();
                tab = 1;
              });
            } else {
              setState(() => tab = 1);
              makeBatch();
            }
          },
        ),
        if (error != null) _callout(error!),
        if (activeRunning) ...[
          const SizedBox(height: 14),
          _progressCard(active),
        ],
        const SizedBox(height: 20),
        const Text('YOUR RENDERS', style: TextStyle(color: studioMuted, fontSize: 11, letterSpacing: 1.2, fontWeight: FontWeight.w800)),
        const SizedBox(height: 10),
        if (ready.isEmpty)
          Container(
            padding: const EdgeInsets.all(18),
            decoration: studioCard(),
            child: const Text('No stick videos yet. Tap "Make today\'s batch" and the worker renders them in the background. Nothing is posted until you upload it.',
                style: TextStyle(color: studioMuted, height: 1.45)),
          )
        else
          GridView.builder(
            shrinkWrap: true,
            physics: const NeverScrollableScrollPhysics(),
            itemCount: ready.length,
            gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(crossAxisCount: 2, crossAxisSpacing: 12, mainAxisSpacing: 12, childAspectRatio: 0.58),
            itemBuilder: (context, i) {
              final v = ready[i];
              final title = (v['title'] is List ? (v['title'] as List).join(' ') : (v['title'] ?? 'Stick video')).toString();
              return RenderThumb(
                title: title.isEmpty ? 'Stick video' : title,
                subtitle: v['seconds'] != null ? '${v['seconds']}s · ${v['type'] ?? ''}' : (v['type']?.toString() ?? ''),
                status: v['youtube'] is Map && (v['youtube'] as Map)['video_id'] != null ? 'uploaded' : 'ready',
                accent: accent,
                onTap: () => openVideo(v),
              );
            },
          ),
        if (videos.any((v) => v['status'] == 'failed')) ...[
          const SizedBox(height: 16),
          const Text('FAILED', style: TextStyle(color: studioMuted, fontSize: 11, letterSpacing: 1.2, fontWeight: FontWeight.w800)),
          for (final v in videos.where((v) => v['status'] == 'failed'))
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: _callout((v['error'] ?? 'A video failed.').toString()),
            ),
        ],
      ],
    );
  }

  Widget _callout(String text, {bool bad = true}) => Container(
        margin: const EdgeInsets.only(top: 12),
        padding: const EdgeInsets.all(13),
        decoration: BoxDecoration(
          color: bad ? studioDangerSoft : studioYellowSoft,
          borderRadius: BorderRadius.circular(14),
          border: Border.all(color: (bad ? studioDanger : studioYellow).withOpacity(.45)),
        ),
        child: Text(text, style: const TextStyle(color: studioInk, height: 1.4)),
      );

  Widget _progressCard(Map<String, dynamic> batch) {
    final progress = (batch['progress'] as num?)?.toDouble() ?? 0;
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: studioCard(border: accent.withOpacity(.35)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          const Expanded(child: Text('Batch rendering in the background', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w900))),
          Text('${(progress * 100).round()}%', style: const TextStyle(color: studioInk, fontWeight: FontWeight.w900)),
        ]),
        const SizedBox(height: 10),
        ClipRRect(
          borderRadius: BorderRadius.circular(8),
          child: LinearProgressIndicator(value: progress > 0 ? progress : null, minHeight: 8, color: studioCoral, backgroundColor: studioBorder),
        ),
        const SizedBox(height: 10),
        Text((batch['detail'] ?? 'Starting...').toString(), style: const TextStyle(color: studioMuted, height: 1.4)),
        const SizedBox(height: 4),
        const Text('A batch of 10 takes about 5-7 minutes. You can leave this screen.', style: TextStyle(color: studioMuted, fontSize: 11)),
      ]),
    );
  }

  Widget studioTab() {
    final batch = activeBatch;
    final videos = (batch?['videos'] is List) ? List<Map<String, dynamic>>.from((batch!['videos'] as List).map((e) => Map<String, dynamic>.from(e as Map))) : <Map<String, dynamic>>[];
    final running = batch != null && (batch['status'] == 'queued' || batch['status'] == 'processing');
    final writerReady = writerStatus['writer_ready'] == true;
    return ListView(
      padding: const EdgeInsets.fromLTRB(18, 8, 18, 30),
      children: [
        const Text('Batch studio', style: TextStyle(fontSize: 26, fontWeight: FontWeight.w900)),
        const SizedBox(height: 4),
        const Text('Pick a niche, pick a count, and the worker writes and renders the batch.', style: TextStyle(color: studioMuted, fontSize: 12)),
        const SizedBox(height: 16),
        Container(
          padding: const EdgeInsets.all(16),
          decoration: studioCard(),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            TextField(
              controller: niche,
              enabled: !running,
              decoration: const InputDecoration(labelText: 'Niche', helperText: 'Default: money, mindset and psychology'),
            ),
            const SizedBox(height: 16),
            Row(children: [
              const Expanded(child: Text('Videos in this batch', style: TextStyle(fontWeight: FontWeight.w800))),
              Text('$count', style: const TextStyle(color: studioInk, fontSize: 22, fontWeight: FontWeight.w900)),
            ]),
            Slider(
              value: count.toDouble(),
              min: 1,
              max: 10,
              divisions: 9,
              activeColor: studioCoral,
              label: '$count',
              onChanged: running ? null : (v) => setState(() => count = v.round()),
            ),
            const SizedBox(height: 6),
            BigMakeButton(
              label: running ? 'Rendering…' : "Make today's batch",
              icon: Icons.auto_awesome_rounded,
              accent: accent,
              busy: busy,
              onPressed: running ? null : makeBatch,
            ),
            if (!writerReady && !statusLoading) ...[
              const SizedBox(height: 12),
              _callout('Stick studio writer key is missing (CEREBRAS_API_KEY). Set it on the server, then redeploy.'),
            ],
          ]),
        ),
        if (error != null) _callout(error!),
        if (notice != null) _callout(notice!, bad: false),
        if (batch != null) ...[
          const SizedBox(height: 18),
          if (running) _progressCard(batch),
          if (batch['status'] == 'failed') _callout((batch['error'] ?? 'This batch failed.').toString()),
          for (final v in videos) _videoCard(v),
          if (batch['has_posting_sheet'] == true)
            Padding(
              padding: const EdgeInsets.only(top: 6),
              child: Text('Posting sheet and captions are saved for this batch. Nothing was posted.',
                  style: TextStyle(color: studioMuted.withOpacity(.9), fontSize: 12)),
            ),
        ],
      ],
    );
  }

  Widget _videoCard(Map<String, dynamic> v) {
    final title = (v['title'] is List ? (v['title'] as List).join(' ') : (v['title'] ?? '')).toString();
    final tags = (v['tags'] is List ? (v['tags'] as List).join(' ') : (v['tags'] ?? '')).toString();
    final status = v['status']?.toString() ?? 'queued';
    final ready = status == 'ready';
    final uploaded = v['youtube'] is Map && (v['youtube'] as Map)['video_id'] != null;
    final failed = status == 'failed';
    final pillBg = failed ? studioDangerSoft : (ready ? studioCoralSoft : studioPanelSoft);
    final pillFg = failed ? studioDanger : studioInk;
    return Container(
      margin: const EdgeInsets.only(top: 12),
      padding: const EdgeInsets.all(16),
      decoration: studioCard(border: ready ? accent.withOpacity(.55) : null),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Expanded(
            child: Text(title.isEmpty ? 'Video ${v['position']}' : title,
                style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w900, height: 1.2)),
          ),
          const SizedBox(width: 8),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
            decoration: BoxDecoration(
              color: pillBg,
              borderRadius: BorderRadius.circular(8),
              border: Border.all(color: pillFg.withOpacity(.25)),
            ),
            child: Text(
              uploaded ? 'UPLOADED' : status.toUpperCase(),
              style: TextStyle(fontSize: 9, fontWeight: FontWeight.w900, letterSpacing: 0.8, color: pillFg),
            ),
          ),
        ]),
        if ((v['subtitle'] ?? '').toString().isNotEmpty) ...[
          const SizedBox(height: 4),
          Text(v['subtitle'].toString(), style: const TextStyle(color: studioMuted, fontSize: 11, letterSpacing: 0.6)),
        ],
        const SizedBox(height: 10),
        if (v['type'] != null) Text(v['type'].toString().toUpperCase(), style: const TextStyle(color: studioMuted, fontSize: 10, fontWeight: FontWeight.w800, letterSpacing: 1)),
        if ((v['caption'] ?? '').toString().isNotEmpty) ...[
          const SizedBox(height: 8),
          Text(v['caption'].toString(), style: const TextStyle(height: 1.4)),
        ],
        if (tags.isNotEmpty) ...[
          const SizedBox(height: 6),
          Text(tags, style: const TextStyle(color: studioMuted, fontSize: 12), maxLines: 2, overflow: TextOverflow.ellipsis),
        ],
        const SizedBox(height: 10),
        Row(children: [
          Icon(Icons.timer_outlined, size: 15, color: studioMuted),
          const SizedBox(width: 5),
          Text(v['seconds'] != null ? '${v['seconds']}s' : (status == 'rendering' ? 'Rendering...' : status == 'writing' ? 'Writing script...' : '—'),
              style: const TextStyle(color: studioMuted, fontSize: 12)),
          const Spacer(),
          if (ready && v['seconds'] != null && (v['seconds'] as num) < 61)
            const Text('Under 1 minute', style: TextStyle(color: studioDanger, fontSize: 11, fontWeight: FontWeight.w700)),
        ]),
        if (v['error'] != null) Padding(padding: const EdgeInsets.only(top: 8), child: _callout(v['error'].toString())),
        if (ready) ...[
          const SizedBox(height: 12),
          Row(children: [
            Expanded(
              child: FilledButton.icon(
                onPressed: () => openVideo(v),
                style: FilledButton.styleFrom(backgroundColor: studioCoral, foregroundColor: Colors.black, padding: const EdgeInsets.symmetric(vertical: 13)),
                icon: const Icon(Icons.play_arrow_rounded),
                label: const Text('Play'),
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: OutlinedButton.icon(
                onPressed: () => shareVideo(v),
                style: OutlinedButton.styleFrom(padding: const EdgeInsets.symmetric(vertical: 13)),
                icon: const Icon(Icons.ios_share_rounded, size: 18),
                label: const Text('Share'),
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: OutlinedButton.icon(
                onPressed: uploaded ? null : () => openUpload(v),
                style: OutlinedButton.styleFrom(padding: const EdgeInsets.symmetric(vertical: 13)),
                icon: const Icon(Icons.upload_rounded, size: 18),
                label: Text(uploaded ? 'Uploaded' : 'Upload'),
              ),
            ),
          ]),
          if (uploaded)
            Padding(
              padding: const EdgeInsets.only(top: 10),
              child: SelectableText((v['youtube'] as Map)['url']?.toString() ?? 'Uploaded to YouTube',
                  style: const TextStyle(color: studioMuted, fontSize: 12)),
            ),
        ],
      ]),
    );
  }

  Widget earningsTab() {
    final data = estimateData;
    final rows = data != null && data['rows'] is List ? List<Map<String, dynamic>>.from((data['rows'] as List).map((e) => Map<String, dynamic>.from(e as Map))) : <Map<String, dynamic>>[];
    String money(dynamic value) => '\$${value == null ? '—' : value.toStringAsFixed(0)}';
    return ListView(
      padding: const EdgeInsets.fromLTRB(18, 8, 18, 30),
      children: [
        const Text('Earnings estimate', style: TextStyle(fontSize: 26, fontWeight: FontWeight.w900)),
        const SizedBox(height: 4),
        const Text('Rough monthly ranges from published payout rates. Every number here is an estimate, not a promise.',
            style: TextStyle(color: studioMuted, fontSize: 12, height: 1.4)),
        const SizedBox(height: 16),
        Container(
          padding: const EdgeInsets.all(16),
          decoration: studioCard(),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              const Expanded(child: Text('Videos per day', style: TextStyle(fontWeight: FontWeight.w800))),
              Text('$perDay', style: const TextStyle(color: studioInk, fontSize: 22, fontWeight: FontWeight.w900)),
            ]),
            Slider(
              value: perDay.toDouble(),
              min: 1,
              max: 10,
              divisions: 9,
              activeColor: studioCoral,
              label: '$perDay',
              onChanged: (v) => setState(() => perDay = v.round()),
              onChangeEnd: (_) => loadEstimate(),
            ),
            const SizedBox(height: 8),
            const Text('Median views per video', style: TextStyle(fontWeight: FontWeight.w800)),
            const SizedBox(height: 8),
            Wrap(spacing: 8, runSpacing: 8, children: [
              for (final label in const ['Low (500)', 'Typical (5,000)', 'Strong (15,000)'])
                FilterChip(
                  label: Text(label, style: const TextStyle(fontSize: 12)),
                  selected: false,
                  selectedColor: studioYellowSoft,
                  backgroundColor: studioPanelSoft,
                  side: const BorderSide(color: studioBorder),
                  onSelected: (_) {
                    final value = int.parse(label.replaceAll(RegExp(r'[^0-9]'), ''));
                    setState(() => viewPresets = [value]);
                    loadEstimate();
                  },
                ),
              if (viewPresets.length != 3)
                ActionChip(label: const Text('All three', style: TextStyle(fontSize: 12)), onPressed: () {
                  setState(() => viewPresets = [500, 5000, 15000]);
                  loadEstimate();
                }),
            ]),
            const SizedBox(height: 10),
            const Text('Typical median views on a new faceless channel sit around 500 at the start. Strong is 15,000.',
                style: TextStyle(color: studioMuted, fontSize: 11, height: 1.4)),
          ]),
        ),
        if (estimateLoading) const Padding(padding: EdgeInsets.all(18), child: Center(child: CircularProgressIndicator(color: studioCoral))),
        for (final row in rows) ...[
          const SizedBox(height: 14),
          Container(
            padding: const EdgeInsets.all(16),
            decoration: studioCard(),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                Expanded(
                  child: Text('${(row['median_views'] as num).toInt()} median views',
                      style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w900)),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                  decoration: BoxDecoration(color: studioYellowSoft, borderRadius: BorderRadius.circular(8)),
                  child: const Text('ESTIMATE', style: TextStyle(color: studioInk, fontSize: 9, fontWeight: FontWeight.w900, letterSpacing: 0.8)),
                ),
              ]),
              const SizedBox(height: 4),
              Text('${(row['monthly_views'] as num).toInt()} estimated monthly views', style: const TextStyle(color: studioMuted, fontSize: 11)),
              const SizedBox(height: 12),
              _estimateRow('TikTok Creator Rewards', row['tiktok'], money),
              _estimateRow('YouTube Shorts', row['shorts'], money),
              const Divider(color: studioBorder, height: 22),
              _estimateRow('Both together', row['total'], money, strong: true),
            ]),
          ),
        ],
        if (data != null && data['gates'] is List) ...[
          const SizedBox(height: 16),
          Container(
            padding: const EdgeInsets.all(15),
            decoration: studioCard(),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              const Text('Who can earn', style: TextStyle(fontWeight: FontWeight.w900)),
              const SizedBox(height: 8),
              for (final gate in data['gates'] as List)
                Padding(
                  padding: const EdgeInsets.only(bottom: 6),
                  child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    const Text('• ', style: TextStyle(color: studioAccentText)),
                    Expanded(child: Text(gate.toString(), style: const TextStyle(color: studioMuted, fontSize: 12, height: 1.4))),
                  ]),
                ),
              const SizedBox(height: 4),
              Text((data['note'] ?? '').toString(), style: const TextStyle(color: studioMuted, fontSize: 11, height: 1.4)),
            ]),
          ),
        ],
        if (error != null) _callout(error!),
      ],
    );
  }

  static const studioAccentText = studioCoral;

  Widget _estimateRow(String label, dynamic range, String Function(dynamic) money, {bool strong = false}) {
    final low = range is Map ? range['low'] : null;
    final high = range is Map ? range['high'] : null;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(children: [
        Expanded(child: Text(label, style: TextStyle(fontWeight: strong ? FontWeight.w900 : FontWeight.w700, fontSize: strong ? 15 : 13))),
        Text('${money(low)} – ${money(high)} / mo (estimate)',
            style: TextStyle(color: strong ? studioInk : studioMuted, fontWeight: strong ? FontWeight.w900 : FontWeight.w600, fontSize: strong ? 14 : 12)),
      ]),
    );
  }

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
  Widget build(BuildContext context) {
    final page = tab == 0 ? homeTab() : (tab == 1 ? studioTab() : earningsTab());
    return Scaffold(
      backgroundColor: Colors.transparent,
      body: SafeArea(bottom: false, child: page),
      bottomNavigationBar: FloatingPillBar(
        icons: const [Icons.home_outlined, Icons.movie_filter_outlined, Icons.payments_outlined, Icons.more_horiz],
        labels: const ['Home', 'Studio', 'Earnings', 'More'],
        activeIndex: tab,
        onTap: (i) {
          if (i == 3) {
            openMore();
            return;
          }
          setState(() => tab = i);
          if (i == 2) loadEstimate();
        },
      ),
    );
  }
}

class _Engine3PlayerPage extends StatefulWidget {
  const _Engine3PlayerPage({required this.apiBase, required this.token, required this.video});
  final String apiBase;
  final String token;
  final Map<String, dynamic> video;
  @override
  State<_Engine3PlayerPage> createState() => _Engine3PlayerPageState();
}

class _Engine3PlayerPageState extends State<_Engine3PlayerPage> {
  VideoPlayerController? controller;
  String? error;
  bool loading = true;

  @override
  void initState() {
    super.initState();
    _open();
  }

  Future<void> _open() async {
    try {
      final c = VideoPlayerController.networkUrl(
        Uri.parse('${widget.apiBase}/v1/engine3/videos/${widget.video['id']}/video'),
        httpHeaders: {'Authorization': 'Bearer ${widget.token}'},
      );
      await c.initialize();
      if (!mounted) {
        await c.dispose();
        return;
      }
      await c.play();
      setState(() {
        controller = c;
        loading = false;
      });
    } catch (e) {
      if (mounted) setState(() {
        error = e.toString().replaceFirst('Exception: ', '');
        loading = false;
      });
    }
  }

  @override
  void dispose() {
    controller?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final c = controller;
    final title = (widget.video['title'] is List ? (widget.video['title'] as List).join(' ') : (widget.video['title'] ?? 'Stick video')).toString();
    return Scaffold(
      backgroundColor: studioBg,
      appBar: AppBar(title: Text(title, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w800)), backgroundColor: studioBg),
      body: Padding(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
        child: loading
            ? const Center(child: CircularProgressIndicator(color: studioYellow))
            : error != null
                ? Center(child: Text(error!, style: const TextStyle(color: studioDanger), textAlign: TextAlign.center))
                : Column(children: [
                    Expanded(child: VideoPreview(controller: c!, accent: studioCoral, maxHeight: 640)),
                    const SizedBox(height: 12),
                    Text('${widget.video['seconds'] ?? ''}s · ${widget.video['type'] ?? ''}', style: const TextStyle(color: studioMuted, fontSize: 12)),
                  ]),
      ),
    );
  }
}

class _Engine3UploadSheet extends StatefulWidget {
  const _Engine3UploadSheet({required this.apiBase, required this.token, required this.video, this.onPublished});
  final String apiBase;
  final String token;
  final Map<String, dynamic> video;
  final VoidCallback? onPublished;
  @override
  State<_Engine3UploadSheet> createState() => _Engine3UploadSheetState();
}

class _Engine3UploadSheetState extends State<_Engine3UploadSheet> {
  final title = TextEditingController();
  final description = TextEditingController();
  final tags = TextEditingController();
  List<Map<String, dynamic>> channels = [];
  String? selectedChannel, error;
  String privacy = 'private';
  bool connecting = false, uploading = false, busy = false;
  Map<String, dynamic>? uploaded;

  Map<String, String> get headers => {'Accept': 'application/json', 'Authorization': 'Bearer ${widget.token}'};
  String message(Object e) => e.toString().replaceFirst('Exception: ', '');

  Future<dynamic> api(String path, {Map<String, dynamic>? body, String method = ''}) async {
    final uri = Uri.parse('${widget.apiBase}$path');
    final response = body == null
        ? (method == 'DELETE' ? await http.delete(uri, headers: headers) : await http.get(uri, headers: headers))
        : await http.post(uri, headers: {...headers, 'Content-Type': 'application/json'}, body: jsonEncode(body));
    dynamic data;
    try {
      data = response.body.isEmpty ? {} : jsonDecode(response.body);
    } catch (_) {
      data = {'detail': response.body};
    }
    if (response.statusCode < 200 || response.statusCode >= 300) {
      final detail = data is Map ? data['detail'] : null;
      throw Exception(detail is String ? detail : 'Server returned HTTP ${response.statusCode}');
    }
    return data;
  }

  @override
  void initState() {
    super.initState();
    final v = widget.video;
    final rawTitle = (v['title'] is List ? (v['title'] as List).join(' ') : (v['title'] ?? '')).toString();
    final clean = shortsPublish({
      'title': rawTitle.isEmpty ? 'Stick video' : rawTitle,
      'description': (v['caption'] ?? rawTitle).toString(),
      'tags': v['tags'] ?? const [],
    });
    title.text = clean['title'].toString();
    description.text = clean['description'].toString();
    tags.text = (clean['tags'] as List).join(', ');
    loadChannels();
    youtubeConnectionEvents.addListener(_onYoutubeEvent);
  }

  void _onYoutubeEvent() {
    if (mounted) loadChannels();
  }

  @override
  void dispose() {
    youtubeConnectionEvents.removeListener(_onYoutubeEvent);
    title.dispose();
    description.dispose();
    tags.dispose();
    super.dispose();
  }

  Future<void> loadChannels() async {
    try {
      final data = await api('/v1/youtube/connections');
      final loaded = List<Map<String, dynamic>>.from((data as List).map((e) => Map<String, dynamic>.from(e as Map)));
      if (!mounted) return;
      setState(() {
        channels = loaded;
        if (loaded.isEmpty) {
          selectedChannel = null;
        } else if (selectedChannel == null || !loaded.any((c) => c['channel_id'].toString() == selectedChannel)) {
          selectedChannel = loaded.first['channel_id'].toString();
        }
      });
    } catch (_) {
      // Publishing reports a missing channel itself.
    }
  }

  Future<void> connectChannel() async {
    if (connecting) return;
    setState(() {
      connecting = true;
      error = null;
    });
    try {
      await launchYoutubeConnect(api);
      if (mounted) setState(() => error = 'Finish Google sign in, then come back here. The channel will appear by itself.');
    } catch (e) {
      if (mounted) setState(() => error = 'YouTube could not be connected: ${message(e)}');
    } finally {
      if (mounted) setState(() => connecting = false);
    }
  }

  Future<void> disconnectChannel() async {
    final channel = selectedChannel;
    if (channel == null) return;
    final name = channels.firstWhere((c) => c['channel_id'].toString() == channel, orElse: () => const <String, dynamic>{})['channel_title']?.toString() ?? 'this channel';
    final ok = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Disconnect YouTube?'),
        content: Text('Syncral will forget $name. You can connect it again any time.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialogContext, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(dialogContext, true), child: const Text('Disconnect')),
        ],
      ),
    );
    if (ok != true) return;
    setState(() {
      busy = true;
      error = null;
    });
    try {
      await deleteYoutubeChannel((path, method) => api(path, method: method), channel);
      youtubeConnectionEvents.value++;
      await loadChannels();
    } catch (e) {
      if (mounted) setState(() => error = message(e));
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> upload() async {
    if (uploaded != null) return;
    if (selectedChannel == null) {
      setState(() => error = 'Connect and select a YouTube channel first.');
      return;
    }
    if (title.text.trim().isEmpty) {
      setState(() => error = 'A YouTube title is required.');
      return;
    }
    setState(() {
      uploading = true;
      error = null;
    });
    try {
      final clean = shortsPublish({'title': title.text, 'description': description.text, 'tags': cleanYoutubeTags(tags.text)});
      final result = await api('/v1/engine3/videos/${widget.video['id']}/publish', body: {
        'channel_id': selectedChannel,
        'title': clean['title'],
        'description': clean['description'],
        'tags': clean['tags'],
        'privacy_status': privacy,
      });
      if (!mounted) return;
      setState(() => uploaded = Map<String, dynamic>.from(result as Map));
      youtubeConnectionEvents.value++;
      widget.onPublished?.call();
    } catch (e) {
      if (mounted) setState(() => error = message(e));
    } finally {
      if (mounted) setState(() => uploading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final bottom = MediaQuery.of(context).viewInsets.bottom;
    return Padding(
      padding: EdgeInsets.fromLTRB(18, 14, 18, 18 + bottom),
      child: SingleChildScrollView(
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          Center(
            child: Container(width: 44, height: 4, decoration: BoxDecoration(color: studioBorder, borderRadius: BorderRadius.circular(4))),
          ),
          const SizedBox(height: 14),
          const Text('Upload to YouTube Shorts', style: TextStyle(fontSize: 20, fontWeight: FontWeight.w900)),
          const SizedBox(height: 4),
          const Text('Same Shorts rules as every upload: caption max 100 characters ending in #Shorts plus tags; the caption field holds the full description.',
              style: TextStyle(color: studioMuted, fontSize: 12, height: 1.4)),
          const SizedBox(height: 16),
          YouTubeChannelBlock(
            channels: channels,
            selected: selectedChannel,
            onSelected: (v) => setState(() => selectedChannel = v),
            onConnect: connectChannel,
            onDisconnect: disconnectChannel,
            connecting: connecting,
            busy: busy,
            locked: uploaded != null,
            accent: studioYellow,
          ),
          const SizedBox(height: 16),
          TextField(
            controller: title,
            maxLength: 100,
            enabled: uploaded == null,
            decoration: const InputDecoration(labelText: 'Shorts title (caption)', helperText: '#Shorts and your tags are added at the end'),
          ),
          const SizedBox(height: 10),
          TextField(
            controller: description,
            maxLines: 5,
            maxLength: 5000,
            enabled: uploaded == null,
            decoration: const InputDecoration(labelText: 'Description', alignLabelWithHint: true, helperText: 'A #Shorts hashtag line is added at the end'),
          ),
          const SizedBox(height: 10),
          TextField(
            controller: tags,
            enabled: uploaded == null,
            decoration: const InputDecoration(labelText: 'Tags', helperText: 'Separate with commas. Max 10, 30 letters each'),
          ),
          const SizedBox(height: 12),
          DropdownButtonFormField<String>(
            value: privacy,
            decoration: const InputDecoration(labelText: 'Visibility'),
            items: const [
              DropdownMenuItem(value: 'private', child: Text('Private')),
              DropdownMenuItem(value: 'unlisted', child: Text('Unlisted')),
              DropdownMenuItem(value: 'public', child: Text('Public')),
            ],
            onChanged: uploaded != null ? null : (v) => setState(() => privacy = v ?? 'private'),
          ),
          if (error != null) ...[
            const SizedBox(height: 12),
            Container(
              padding: const EdgeInsets.all(13),
              decoration: BoxDecoration(
                color: studioDangerSoft,
                borderRadius: BorderRadius.circular(13),
                border: Border.all(color: studioDanger.withOpacity(.35)),
              ),
              child: Text(error!, style: const TextStyle(color: studioInk, height: 1.4)),
            ),
          ],
          if (uploaded != null) ...[
            const SizedBox(height: 14),
            Container(
              padding: const EdgeInsets.all(15),
              decoration: studioCard(border: studioYellow.withOpacity(.4)),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                const Text('UPLOADED', style: TextStyle(color: studioCoral, fontSize: 17, fontWeight: FontWeight.w900)),
                const SizedBox(height: 5),
                SelectableText(uploaded!['url']?.toString() ?? 'Video ${uploaded!['video_id']}', style: const TextStyle(color: studioMuted)),
                const SizedBox(height: 4),
                Text('Visibility on YouTube: ${uploaded!['privacy_status'] ?? 'unknown'}', style: const TextStyle(color: studioMuted)),
                if (uploaded!['privacy_status'] != null && uploaded!['requested_privacy'] != null && uploaded!['privacy_status'] != uploaded!['requested_privacy'])
                  Padding(
                    padding: const EdgeInsets.only(top: 8),
                    child: Text('You asked for ${uploaded!['requested_privacy']} but YouTube set ${uploaded!['privacy_status']}. Unverified Google projects are forced to private.',
                        style: const TextStyle(color: studioMuted, height: 1.4, fontSize: 12)),
                  ),
              ]),
            ),
          ],
          const SizedBox(height: 16),
          SizedBox(
            width: double.infinity,
            child: FilledButton.icon(
              onPressed: uploading || uploaded != null ? null : upload,
              style: FilledButton.styleFrom(backgroundColor: studioCoral, foregroundColor: Colors.black, padding: const EdgeInsets.symmetric(vertical: 16)),
              icon: uploading
                  ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                  : const Icon(Icons.upload_rounded),
              label: Text(uploaded != null ? 'Uploaded' : 'Upload to YouTube'),
            ),
          ),
        ]),
      ),
    );
  }
}
