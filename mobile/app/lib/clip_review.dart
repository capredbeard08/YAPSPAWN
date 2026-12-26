import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:url_launcher/url_launcher.dart';
import 'package:video_player/video_player.dart';
import 'app_events.dart';
import 'youtube_shorts.dart';
import 'studio_theme.dart';

const _lime = studioCoral;
const _panel = Color(0xFF17191F);
const _muted = Color(0xFFB8B5AE);

class ClipReviewScreen extends StatefulWidget {
  const ClipReviewScreen({required this.apiBase, required this.token, required this.job, super.key});
  final String apiBase;
  final String token;
  final Map<String, dynamic> job;
  @override
  State<ClipReviewScreen> createState() => _ClipReviewScreenState();
}

class _ClipReviewScreenState extends State<ClipReviewScreen> {
  VideoPlayerController? player;
  bool loading = true, busy = false, connecting = false;
  String? error, taskId, taskStatus, videoUrl, selectedChannel;
  List<Map<String, dynamic>> channels = [];
  final title = TextEditingController();
  final description = TextEditingController();
  final tags = TextEditingController();
  final publishAt = TextEditingController();
  String privacy = 'public';

  Map<String, String> get headers => {'Accept': 'application/json', 'Authorization': 'Bearer ${widget.token}'};

  Future<dynamic> api(String path, {Map<String, dynamic>? body, String method = ''}) async {
    final uri = Uri.parse('${widget.apiBase}$path');
    final response = body == null
        ? (method == 'DELETE' ? await http.delete(uri, headers: headers) : await http.get(uri, headers: headers))
        : await http.post(uri, headers: {...headers, 'Content-Type': 'application/json'}, body: jsonEncode(body));
    dynamic data;
    try { data = response.body.isEmpty ? {} : jsonDecode(response.body); }
    catch (_) { data = {'detail': response.body}; }
    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw Exception(data is Map ? data['detail'] ?? 'Server returned HTTP ${response.statusCode}' : 'Server returned HTTP ${response.statusCode}');
    }
    return data;
  }

  @override
  void initState() {
    super.initState();
    final rawTags = widget.job['result_json']?['hashtags'] ?? widget.job['result_json']?['tags'];
    final initial = shortsPublish({
      'title': (widget.job['result_json']?['title'] ?? widget.job['metadata_json']?['title'] ?? 'Syncral Short').toString(),
      'description': (widget.job['result_json']?['caption'] ?? widget.job['result_json']?['description'] ?? '').toString(),
      'tags': rawTags ?? const [],
    });
    title.text = initial['title'].toString();
    description.text = initial['description'].toString();
    tags.text = (initial['tags'] as List).join(', ');
    loadClip();
    loadChannels();
    youtubeConnectionEvents.addListener(_onYoutubeConnection);
  }

  void _onYoutubeConnection() {
    if (mounted) loadChannels();
  }

  String message(Object e) => e.toString().replaceFirst('Exception: ', '');

  Future<void> loadClip() async {
    try {
      final data = await api('/v1/jobs/${widget.job['id']}/playback');
      final url = data['url'] as String?;
      if (url == null || url.isEmpty) throw Exception('The server did not return a playback URL.');
      final controller = VideoPlayerController.networkUrl(Uri.parse(url));
      await controller.initialize();
      if (!mounted) { await controller.dispose(); return; }
      setState(() { player = controller; loading = false; });
    } catch (e) {
      if (mounted) setState(() { loading = false; error = message(e); });
    }
  }

  Future<void> loadChannels() async {
    try {
      final data = await api('/v1/youtube/connections');
      final loaded = List<Map<String, dynamic>>.from((data as List).map((item) => Map<String, dynamic>.from(item)));
      if (!mounted) return;
      setState(() {
        channels = loaded;
        if (selectedChannel == null || !loaded.any((c) => c['channel_id'] == selectedChannel)) {
          selectedChannel = loaded.isEmpty ? null : loaded.first['channel_id'] as String;
        }
      });
    } catch (e) { if (mounted) setState(() => error = message(e)); }
  }

  Future<void> connectYouTube() async {
    if (connecting) return;
    setState(() { connecting = true; error = null; });
    try {
      await launchYoutubeConnect((path) => api(path));
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Finish Google sign in, then come back here. The channel will appear by itself.')));
      }
    } catch (e) { if (mounted) setState(() => error = message(e)); }
    finally { if (mounted) setState(() => connecting = false); }
  }

  Future<void> disconnectYouTube() async {
    final channel = selectedChannel;
    if (channel == null) return;
    final name = channels.firstWhere((c) => c['channel_id'] == channel, orElse: () => const <String, dynamic>{})['channel_title']?.toString() ?? 'this channel';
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
    setState(() { busy = true; error = null; });
    try {
      await deleteYoutubeChannel((path, method) => api(path, method: method), channel);
      youtubeConnectionEvents.value++;
      await loadChannels();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('YouTube disconnected. Use Reconnect to link it again.')));
      }
    } catch (e) { if (mounted) setState(() => error = message(e)); }
    finally { if (mounted) setState(() => busy = false); }
  }

  Future<void> publish() async {
    if (selectedChannel == null) { setState(() => error = 'Connect and select a YouTube channel first.'); return; }
    if (title.text.trim().isEmpty) { setState(() => error = 'A YouTube title is required.'); return; }
    final schedule = publishAt.text.trim();
    if (schedule.isNotEmpty && DateTime.tryParse(schedule) == null) {
      setState(() => error = 'Use ISO-8601 date/time with timezone, e.g. 2027-01-10T18:30:00+01:00.');
      return;
    }
    setState(() { busy = true; error = null; taskStatus = 'queued'; taskId = null; videoUrl = null; });
    try {
      final clean = shortsPublish({'title': title.text, 'description': description.text, 'tags': tags.text});
      final payload = <String, dynamic>{
        'channel_id': selectedChannel,
        'title': clean['title'],
        'description': clean['description'],
        'tags': clean['tags'],
        'privacy_status': schedule.isNotEmpty ? 'private' : privacy,
        if (schedule.isNotEmpty) 'publish_at': schedule,
      };
      final result = await api('/v1/jobs/${widget.job['id']}/publish/youtube', body: payload);
      if (mounted) setState(() { taskId = result['task_id']?.toString(); taskStatus = result['status']?.toString() ?? 'queued'; });
    } catch (e) { if (mounted) setState(() => error = message(e)); }
    finally { if (mounted) setState(() => busy = false); }
  }

  Future<void> refreshTask() async {
    if (taskId == null) return;
    setState(() => busy = true);
    try {
      final result = await api('/v1/youtube/publish-tasks/$taskId');
      if (!mounted) return;
      setState(() {
        taskStatus = result['status']?.toString();
        final id = result['video_id']?.toString();
        if (id != null && id.isNotEmpty) videoUrl = 'https://www.youtube.com/watch?v=$id';
        error = taskStatus == 'failed' ? result['failure_reason']?.toString() ?? 'YouTube upload failed.' : null;
      });
    } catch (e) { if (mounted) setState(() => error = message(e)); }
    finally { if (mounted) setState(() => busy = false); }
  }

  @override
  void dispose() {
    youtubeConnectionEvents.removeListener(_onYoutubeConnection);
    player?.dispose();
    title.dispose(); description.dispose(); tags.dispose(); publishAt.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final controller = player;
    return Theme(
      data: filmDarkTheme(),
      child: Scaffold(
      backgroundColor: const Color(0xFF101115),
      appBar: AppBar(title: const Text('YouTube publishing'), actions: [
        IconButton(tooltip: 'Refresh channels', onPressed: busy ? null : loadChannels, icon: const Icon(Icons.refresh_rounded)),
      ]),
      body: ListView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 30), children: [
        if (loading) const SizedBox(height: 220, child: Center(child: CircularProgressIndicator()))
        else if (controller != null && controller.value.isInitialized)
          ClipRRect(borderRadius: BorderRadius.circular(18), child: AspectRatio(
            aspectRatio: controller.value.aspectRatio,
            child: Stack(alignment: Alignment.center, children: [
              VideoPlayer(controller),
              IconButton.filled(iconSize: 34, onPressed: () => setState(() {
                controller.value.isPlaying ? controller.pause() : controller.play();
              }), icon: Icon(controller.value.isPlaying ? Icons.pause : Icons.play_arrow)),
              Positioned(left: 8, right: 8, bottom: 8, child: VideoProgressIndicator(controller, allowScrubbing: true,
                colors: const VideoProgressColors(playedColor: _lime, bufferedColor: Colors.white54, backgroundColor: Colors.black26))),
            ]),
          ))
        else _notice(error ?? 'Clip preview is unavailable.'),
        const SizedBox(height: 20),
        const Text('CHANNEL', style: TextStyle(color: _muted, fontSize: 11, letterSpacing: 1.2, fontWeight: FontWeight.w800)),
        const SizedBox(height: 8),
        if (channels.isEmpty)
          Container(padding: const EdgeInsets.all(16), decoration: BoxDecoration(color: _panel, borderRadius: BorderRadius.circular(15)),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              const Text('No YouTube channel connected', style: TextStyle(fontWeight: FontWeight.w800)),
              const SizedBox(height: 5),
              const Text('Connect your Google account to authorize Syncral to upload videos.', style: TextStyle(color: _muted, height: 1.4)),
              const SizedBox(height: 12),
              FilledButton.icon(onPressed: busy || connecting ? null : connectYouTube, icon: const Icon(Icons.account_circle_outlined), label: Text(connecting ? 'Opening Google...' : 'Connect YouTube')),
            ]))
        else DropdownButtonFormField<String>(
          value: selectedChannel,
          decoration: const InputDecoration(labelText: 'Connected channel'),
          items: channels.map((c) => DropdownMenuItem<String>(value: c['channel_id'] as String,
            child: Text(c['channel_title']?.toString() ?? c['channel_id'].toString()))).toList(),
          onChanged: (value) => setState(() => selectedChannel = value),
        ),
        if (channels.isNotEmpty) ...[
          const SizedBox(height: 10),
          Row(children: [
            Expanded(child: OutlinedButton.icon(onPressed: busy || connecting ? null : connectYouTube, icon: const Icon(Icons.link_rounded), label: Text(connecting ? 'Opening Google...' : 'Reconnect'))),
            const SizedBox(width: 10),
            Expanded(child: OutlinedButton.icon(onPressed: busy ? null : disconnectYouTube, icon: const Icon(Icons.link_off_rounded), label: const Text('Disconnect'))),
          ]),
          const SizedBox(height: 8),
          OutlinedButton.icon(onPressed: busy || connecting ? null : connectYouTube, icon: const Icon(Icons.add_link_rounded), label: const Text('Connect another channel')),
        ],
        const SizedBox(height: 20),
        const Text('SHORTS TITLE, CAPTION AND TAGS', style: TextStyle(color: _muted, fontSize: 11, letterSpacing: 1.2, fontWeight: FontWeight.w800)),
        const SizedBox(height: 8),
        TextField(controller: title, maxLength: 100, decoration: const InputDecoration(labelText: 'Title', helperText: '#Shorts and your tags are added at the end')),
        const SizedBox(height: 10),
        TextField(controller: description, maxLines: 4, maxLength: 5000, decoration: const InputDecoration(labelText: 'Caption / description', alignLabelWithHint: true, helperText: 'A #Shorts hashtag line is added at the end')),
        const SizedBox(height: 10),
        TextField(controller: tags, decoration: const InputDecoration(labelText: 'Tags', helperText: 'Separate with commas. Max 10, 30 letters each')),
        const SizedBox(height: 14),
        DropdownButtonFormField<String>(
          value: privacy,
          decoration: const InputDecoration(labelText: 'Visibility'),
          items: const [
            DropdownMenuItem(value: 'public', child: Text('Public')),
            DropdownMenuItem(value: 'unlisted', child: Text('Unlisted')),
            DropdownMenuItem(value: 'private', child: Text('Private')),
          ],
          onChanged: (value) => setState(() => privacy = value ?? 'public'),
        ),
        const SizedBox(height: 10),
        TextField(controller: publishAt, decoration: const InputDecoration(
          labelText: 'Schedule (optional)', hintText: '2027-01-10T18:30:00+01:00',
          helperText: 'Leave blank to upload now. Scheduled uploads remain private until the chosen time.')),
        const SizedBox(height: 18),
        FilledButton.icon(
          onPressed: busy || channels.isEmpty ? null : publish,
          icon: busy ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)) : const Icon(Icons.upload_rounded),
          label: const Text('Queue YouTube upload'),
          style: FilledButton.styleFrom(backgroundColor: _lime, foregroundColor: Colors.black, padding: const EdgeInsets.symmetric(vertical: 15)),
        ),
        if (taskId != null) ...[
          const SizedBox(height: 18),
          Container(padding: const EdgeInsets.all(15), decoration: BoxDecoration(color: _panel, borderRadius: BorderRadius.circular(15), border: Border.all(color: Colors.white12)),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              const Text('UPLOAD STATUS', style: TextStyle(color: _muted, fontSize: 11, letterSpacing: 1.1, fontWeight: FontWeight.w800)),
              const SizedBox(height: 8),
              Text((taskStatus ?? 'queued').toUpperCase(), style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w900, color: _lime)),
              const SizedBox(height: 4),
              Text('Task $taskId', style: const TextStyle(color: _muted, fontSize: 11)),
              const SizedBox(height: 12),
              OutlinedButton.icon(onPressed: busy ? null : refreshTask, icon: const Icon(Icons.sync), label: const Text('Refresh status')),
              if (videoUrl != null) TextButton.icon(
                onPressed: () => launchUrl(Uri.parse(videoUrl!), mode: LaunchMode.externalApplication),
                icon: const Icon(Icons.open_in_new), label: const Text('Open on YouTube')),
            ])),
        ],
        if (error != null) ...[const SizedBox(height: 12), _notice(error!)],
      ]),
      ),
    );
  }

  Widget _notice(String text) => Container(
    padding: const EdgeInsets.all(13),
    decoration: BoxDecoration(color: const Color(0xFF34201F), borderRadius: BorderRadius.circular(13),
      border: Border.all(color: const Color(0xFFFF765E).withOpacity(.35))),
    child: Text(text, style: const TextStyle(color: Colors.white, height: 1.4)),
  );
}
