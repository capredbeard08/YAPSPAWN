import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';
import 'package:video_player/video_player.dart';

import 'engine2_batch.dart';
import 'engine2_sample.dart';
import 'studio_pages.dart' show studioLime, studioMuted, studioPanel;

/// Engine 2 inside the app: render a narrated map film, review it, then upload.
/// The server starts the GitHub render and keeps the GitHub token; the phone
/// only talks to the Syncral API.
class Engine2Page extends StatefulWidget {
  const Engine2Page({required this.apiBase, required this.token, super.key});
  final String apiBase;
  final String token;
  @override
  State<Engine2Page> createState() => _Engine2PageState();
}

class _Engine2PageState extends State<Engine2Page> {
  final specController = TextEditingController();
  final title = TextEditingController();
  final description = TextEditingController();
  final tags = TextEditingController();
  final topicController = TextEditingController();
  List<Map<String, dynamic>> runs = [];
  List<Map<String, dynamic>> channels = [];
  Map<String, dynamic>? run;
  Map<String, dynamic>? uploaded;
  Map<String, dynamic>? draft;
  VideoPlayerController? player;
  Timer? poller;
  DateTime? startedAt;
  int? runId;
  String? selectedChannel, error, notice, failure;
  String privacy = 'private';
  bool busy = false, rendering = false, preparing = false, uploading = false, polling = false;
  bool generating = false, reviewScript = true;
  bool scouting = false, sharing = false, checkingUploads = false;
  String lastTopic = '', lastNarration = '';
  Map<String, dynamic>? scoutResult;
  Map<String, dynamic>? uploadCheck;

  Map<String, String> get headers => {'Accept': 'application/json', 'Authorization': 'Bearer ${widget.token}'};

  String message(Object e) => e.toString().replaceFirst('Exception: ', '');

  Future<dynamic> api(String path, {Map<String, dynamic>? body, Duration timeout = const Duration(seconds: 45)}) async {
    final uri = Uri.parse('${widget.apiBase}$path');
    http.Response? response;
    for (var attempt = 0; attempt < 4; attempt++) {
      try {
        response = body == null
            ? await http.get(uri, headers: headers).timeout(timeout)
            : await http.post(uri, headers: {...headers, 'Content-Type': 'application/json'}, body: jsonEncode(body)).timeout(timeout);
        final retryCodes = body == null ? [502, 503, 504] : [503];
        if (!retryCodes.contains(response.statusCode)) break;
      } on TimeoutException {
        if (body != null) rethrow; // never repeat a request that may have been processed
      } on http.ClientException {
        if (body != null) rethrow;
      }
      await Future<void>.delayed(const Duration(seconds: 6)); // the free server may still be waking up
    }
    if (response == null) throw Exception('The server did not respond. It may be waking up, so try again in a minute.');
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
    loadRuns();
    loadChannels();
  }

  @override
  void dispose() {
    poller?.cancel();
    player?.dispose();
    specController.dispose();
    title.dispose();
    description.dispose();
    tags.dispose();
    topicController.dispose();
    super.dispose();
  }

  Future<void> loadRuns() async {
    try {
      final data = await api('/v1/engine2/runs');
      if (!mounted) return;
      setState(() {
        runs = List<Map<String, dynamic>>.from((data as List).map((item) => Map<String, dynamic>.from(item as Map)));
      });
    } catch (e) {
      if (mounted) setState(() => error = message(e));
    }
  }

  Future<void> loadChannels() async {
    try {
      final data = await api('/v1/youtube/connections');
      final loaded = List<Map<String, dynamic>>.from((data as List).map((item) => Map<String, dynamic>.from(item as Map)));
      if (!mounted) return;
      setState(() {
        channels = loaded;
        selectedChannel ??= loaded.isEmpty ? null : loaded.first['channel_id'].toString();
      });
    } catch (_) {
      // Publishing reports a missing channel itself.
    }
  }

  void useSample() {
    specController.text = engine2SampleSpec;
    applyPublishBlock(Map<String, dynamic>.from(jsonDecode(engine2SampleSpec) as Map));
    setState(() => error = null);
  }

  void applyPublishBlock(Map<String, dynamic> spec) {
    final publish = spec['publish'];
    if (publish is! Map) return;
    title.text = (publish['title'] ?? '').toString();
    description.text = (publish['description'] ?? '').toString();
    final list = publish['tags'] ?? publish['hashtags'];
    tags.text = list is List ? list.map((t) => t.toString()).join(', ') : '';
  }

  Map<String, dynamic>? parseSpec() {
    try {
      final decoded = jsonDecode(specController.text);
      if (decoded is! Map) {
        setState(() => error = 'The specification must be a JSON object.');
        return null;
      }
      return Map<String, dynamic>.from(decoded);
    } on FormatException catch (e) {
      setState(() => error = 'That is not valid JSON: ${e.message}');
      return null;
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

  Future<void> closeReview() async {
    final old = player;
    if (mounted) setState(() { player = null; preparing = false; });
    await old?.dispose();
  }

  Future<void> startRender({bool replace = false, Map<String, dynamic>? ready}) async {
    final spec = ready ?? parseSpec();
    if (spec == null) return;
    applyPublishBlock(spec);
    lastTopic = (spec['topic'] ?? '').toString();
    lastNarration = (spec['narration'] ?? '').toString();
    scoutResult = null;
    await closeReview();
    if (!mounted) return;
    setState(() { busy = true; error = null; failure = null; notice = null; uploaded = null; run = null; runId = null; });
    try {
      final result = await api('/v1/engine2/render', body: {'spec': spec, 'replace': replace}, timeout: const Duration(seconds: 90));
      if (!mounted) return;
      if (result['started'] != true) {
        setState(() => busy = false);
        final replaceIt = await confirm('A render is already running', 'Starting a new one cancels the current render. Replace it?', 'Replace');
        if (replaceIt) await startRender(replace: true, ready: spec);
        return;
      }
      startedAt = DateTime.now().toUtc();
      final id = result['run_id'];
      setState(() { runId = id is int ? id : null; draft = null; });
      watch();
    } catch (e) {
      if (mounted) setState(() => error = message(e));
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> generate() async {
    await closeReview();
    if (!mounted) return;
    setState(() { generating = true; busy = true; error = null; failure = null; draft = null; uploaded = null; });
    try {
      final topic = topicController.text.trim();
      final result = await api('/v1/engine2/generate', body: {if (topic.isNotEmpty) 'topic': topic}, timeout: const Duration(seconds: 170));
      final data = Map<String, dynamic>.from(result as Map);
      final spec = Map<String, dynamic>.from(data['spec'] as Map);
      if (!mounted) return;
      applyPublishBlock(spec);
      if (reviewScript) {
        setState(() => draft = data);
      } else {
        setState(() => generating = false);
        await startRender(ready: spec);
      }
    } catch (e) {
      if (mounted) setState(() => error = message(e));
    } finally {
      if (mounted) setState(() { generating = false; busy = false; });
    }
  }

  Future<void> renderDraft() async {
    final current = draft;
    if (current == null) return;
    await startRender(ready: Map<String, dynamic>.from(current['spec'] as Map));
  }

  void watch() {
    poller?.cancel();
    setState(() => rendering = true);
    poller = Timer.periodic(const Duration(seconds: 6), (_) => poll());
    poll();
  }

  Future<void> findRun() async {
    final data = await api('/v1/engine2/runs');
    final since = startedAt?.subtract(const Duration(seconds: 30));
    for (final item in data as List) {
      final created = DateTime.tryParse((item as Map)['created_at']?.toString() ?? '');
      final id = item['id'];
      if (created != null && since != null && created.isAfter(since) && id is int) {
        if (mounted) setState(() => runId = id);
        return;
      }
    }
  }

  Future<void> poll() async {
    if (polling) return;
    polling = true;
    try {
      if (runId == null) await findRun();
      final id = runId;
      if (id == null) return;
      final data = Map<String, dynamic>.from(await api('/v1/engine2/runs/$id') as Map);
      if (!mounted) return;
      setState(() { run = data; notice = null; });
      if (data['status'] == 'completed') {
        poller?.cancel();
        setState(() => rendering = false);
        if (data['conclusion'] == 'success') {
          await openReview(id);
        } else {
          final step = data['failed_step'];
          setState(() => failure = 'The render ${data['conclusion'] ?? 'stopped'}${step == null ? '' : ' at "$step"'}. Check the specification or try again.');
        }
        loadRuns();
      }
    } catch (e) {
      if (mounted) setState(() => notice = 'Waiting for the server: ${message(e)}');
    } finally {
      polling = false;
    }
  }

  Future<void> openReview(int id) async {
    setState(() { preparing = true; error = null; });
    try {
      await api('/v1/engine2/runs/$id/prepare', body: <String, dynamic>{}, timeout: const Duration(seconds: 180));
      final controller = VideoPlayerController.networkUrl(
        Uri.parse('${widget.apiBase}/v1/engine2/runs/$id/video'),
        httpHeaders: {'Authorization': 'Bearer ${widget.token}'},
      );
      await controller.initialize();
      if (!mounted) {
        await controller.dispose();
        return;
      }
      setState(() { player = controller; runId = id; });
    } catch (e) {
      if (mounted) setState(() => error = 'The video could not be loaded: ${message(e)}');
    } finally {
      if (mounted) setState(() => preparing = false);
    }
  }

  Future<void> openRecent(Map<String, dynamic> item) async {
    final id = item['id'];
    if (id is! int) return;
    poller?.cancel();
    await closeReview();
    if (!mounted) return;
    setState(() { runId = id; run = null; uploaded = null; failure = null; error = null; notice = null; rendering = false; });
    if (item['status'] != 'completed') {
      watch();
    } else if (item['conclusion'] == 'success') {
      await openReview(id);
    } else {
      setState(() => failure = 'That render ${item['conclusion'] ?? 'did not finish'}.');
    }
  }

  Future<void> newFilm() async {
    poller?.cancel();
    await closeReview();
    if (!mounted) return;
    setState(() { runId = null; run = null; uploaded = null; failure = null; error = null; notice = null; rendering = false; });
  }

  Future<void> upload() async {
    final id = runId;
    if (id == null) return;
    if (title.text.trim().isEmpty) {
      setState(() => error = 'A YouTube title is required.');
      return;
    }
    if (channels.isEmpty) {
      setState(() => error = 'Connect a YouTube channel in the Publish tab first.');
      return;
    }
    final ok = await confirm('Upload to YouTube?', '"${title.text.trim()}" will be uploaded as $privacy.', 'Upload');
    if (!ok) return;
    setState(() { uploading = true; error = null; });
    try {
      final result = await api('/v1/engine2/runs/$id/publish', body: {
        'title': title.text.trim(),
        'description': description.text.trim(),
        'tags': tags.text.split(',').map((t) => t.trim()).where((t) => t.isNotEmpty).toList(),
        'privacy_status': privacy,
        if (selectedChannel != null) 'channel_id': selectedChannel,
      }, timeout: const Duration(minutes: 8));
      if (mounted) setState(() => uploaded = Map<String, dynamic>.from(result as Map));
    } catch (e) {
      if (mounted) setState(() => error = message(e));
    } finally {
      if (mounted) setState(() => uploading = false);
    }
  }

  Future<void> scout() async {
    final topic = lastTopic.isNotEmpty ? lastTopic : title.text.trim();
    if (topic.isEmpty) {
      setState(() => error = 'Type a title first so the scout knows the topic.');
      return;
    }
    setState(() { scouting = true; error = null; });
    try {
      final result = await api('/v1/engine2/scout', body: {'topic': topic, 'narration': lastNarration}, timeout: const Duration(seconds: 120));
      if (mounted) setState(() => scoutResult = Map<String, dynamic>.from(result as Map));
    } catch (e) {
      if (mounted) setState(() => error = message(e));
    } finally {
      if (mounted) setState(() => scouting = false);
    }
  }

  void useTitle(String value) => setState(() => title.text = value);

  void useHashtagsAndTags(Map<String, dynamic> options) {
    final hashtags = (options['hashtags'] as List? ?? const []).map((h) => h.toString()).toList();
    final newTags = (options['tags'] as List? ?? const []).map((t) => t.toString()).toList();
    var text = description.text;
    final missing = hashtags.where((h) => !text.contains(h)).toList();
    if (missing.isNotEmpty) text = '${text.trimRight()}\n${missing.join(' ')}';
    setState(() {
      description.text = text;
      if (newTags.isNotEmpty) tags.text = newTags.join(', ');
    });
  }

  Future<File> download(String path, String fileName) async {
    final response = await http.get(Uri.parse('${widget.apiBase}$path'), headers: headers).timeout(const Duration(minutes: 4));
    if (response.statusCode != 200) {
      var detail = 'Server returned HTTP ${response.statusCode}';
      try {
        final data = jsonDecode(response.body);
        if (data is Map && data['detail'] is String) detail = data['detail'] as String;
      } catch (_) {
        // Keep the generic message.
      }
      throw Exception(detail);
    }
    final folder = await getTemporaryDirectory();
    final file = File('${folder.path}/$fileName');
    await file.writeAsBytes(response.bodyBytes);
    return file;
  }

  Future<void> shareFile(String path, String fileName, String mime, String text) async {
    setState(() { sharing = true; error = null; });
    try {
      final file = await download(path, fileName);
      await Share.shareXFiles([XFile(file.path, mimeType: mime)], text: text);
    } catch (e) {
      if (mounted) setState(() => error = message(e));
    } finally {
      if (mounted) setState(() => sharing = false);
    }
  }

  Future<void> checkUploads() async {
    final ok = await confirm('Check public uploads?', 'This uploads a 2-second test video to your channel as unlisted, to see what visibility YouTube allows. You can delete it afterwards in YouTube Studio.', 'Run test');
    if (!ok) return;
    setState(() { checkingUploads = true; error = null; uploadCheck = null; });
    try {
      final result = await api('/v1/engine2/upload-test', body: {if (selectedChannel != null) 'channel_id': selectedChannel}, timeout: const Duration(minutes: 3));
      if (mounted) setState(() => uploadCheck = Map<String, dynamic>.from(result as Map));
    } catch (e) {
      if (mounted) setState(() => error = message(e));
    } finally {
      if (mounted) setState(() => checkingUploads = false);
    }
  }

  void openBatch() {
    Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => Engine2BatchPage(api: api, channels: channels)));
  }

  Widget scoutPanel(Map<String, dynamic> result) {
    final options = result['options'] is Map ? Map<String, dynamic>.from(result['options'] as Map) : <String, dynamic>{};
    final titles = (options['titles'] as List? ?? const []).map((t) => t.toString()).toList();
    final reference = result['reference'] is Map ? Map<String, dynamic>.from(result['reference'] as Map) : <String, dynamic>{};
    final seen = <String>[];
    for (final video in (reference['videos'] as List? ?? const []).take(3)) {
      final item = video as Map;
      seen.add('${item['title']} (${item['views']} views)');
    }
    final hasExtras = (options['hashtags'] as List? ?? const []).isNotEmpty || (options['tags'] as List? ?? const []).isNotEmpty;
    return Container(
      margin: const EdgeInsets.only(top: 10),
      padding: const EdgeInsets.all(14),
      decoration: cardDecoration,
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        const Text('Title options (tap one to use it)', style: TextStyle(fontWeight: FontWeight.w800)),
        for (final option in titles)
          ListTile(
            dense: true,
            contentPadding: EdgeInsets.zero,
            title: Text(option),
            trailing: const Icon(Icons.check_circle_outline),
            onTap: uploaded != null ? null : () => useTitle(option),
          ),
        if (hasExtras)
          TextButton(onPressed: uploaded != null ? null : () => useHashtagsAndTags(options), child: const Text('Use the suggested hashtags and tags')),
        if (seen.isNotEmpty) Text('Popular right now: ${seen.join('  |  ')}', style: const TextStyle(color: studioMuted, fontSize: 12, height: 1.4)),
        const SizedBox(height: 4),
        Text(result['note']?.toString() ?? '', style: const TextStyle(color: studioMuted, fontSize: 12)),
      ]),
    );
  }

  BoxDecoration get cardDecoration => BoxDecoration(
        color: studioPanel,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: Colors.white12),
      );

  Widget label(String text) => Padding(
        padding: const EdgeInsets.only(top: 18, bottom: 8),
        child: Text(text, style: const TextStyle(color: studioMuted, fontSize: 11, letterSpacing: 1.2, fontWeight: FontWeight.w800)),
      );

  Widget callout(String text, {bool bad = true}) => Container(
        margin: const EdgeInsets.only(top: 12),
        padding: const EdgeInsets.all(13),
        decoration: BoxDecoration(
          color: bad ? const Color(0xFF34201F) : const Color(0xFF1F2A12),
          borderRadius: BorderRadius.circular(13),
          border: Border.all(color: (bad ? const Color(0xFFFF765E) : studioLime).withOpacity(.35)),
        ),
        child: Text(text, style: const TextStyle(color: Colors.white, height: 1.4)),
      );

  Widget composeCard() => Container(
        padding: const EdgeInsets.all(16),
        decoration: cardDecoration,
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Text('Make a film', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
          const SizedBox(height: 6),
          const Text(
            'One tap picks a "did you know" topic, writes the script from Wikipedia facts, checks it, and renders it. Type a topic or place to choose your own.',
            style: TextStyle(color: studioMuted, height: 1.4),
          ),
          const SizedBox(height: 12),
          TextField(
            controller: topicController,
            textInputAction: TextInputAction.done,
            decoration: const InputDecoration(labelText: 'Topic (optional)', hintText: 'Leave empty for a surprise', border: OutlineInputBorder()),
          ),
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            value: reviewScript,
            onChanged: busy ? null : (value) => setState(() => reviewScript = value),
            title: const Text('Review the script before rendering'),
          ),
          FilledButton.icon(
            onPressed: busy ? null : generate,
            icon: busy ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)) : const Icon(Icons.auto_awesome),
            label: const Text('Make a film'),
            style: FilledButton.styleFrom(backgroundColor: studioLime, foregroundColor: Colors.black, padding: const EdgeInsets.symmetric(vertical: 15)),
          ),
          const SizedBox(height: 10),
          OutlinedButton.icon(onPressed: openBatch, icon: const Icon(Icons.calendar_month_outlined), label: const Text('Plan a week of films')),
          Theme(
            data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
            child: ExpansionTile(
              tilePadding: EdgeInsets.zero,
              childrenPadding: EdgeInsets.zero,
              title: const Text('Advanced: paste your own specification', style: TextStyle(color: studioMuted, fontSize: 14)),
              children: [
                TextField(
                  controller: specController,
                  minLines: 6,
                  maxLines: 10,
                  keyboardType: TextInputType.multiline,
                  style: const TextStyle(fontFamily: 'monospace', fontSize: 12),
                  decoration: const InputDecoration(labelText: 'Film specification JSON', alignLabelWithHint: true, border: OutlineInputBorder()),
                ),
                const SizedBox(height: 10),
                Row(children: [
                  OutlinedButton.icon(onPressed: busy ? null : useSample, icon: const Icon(Icons.description_outlined), label: const Text('Use sample')),
                  const SizedBox(width: 10),
                  Expanded(
                    child: OutlinedButton.icon(
                      onPressed: busy ? null : () => startRender(),
                      icon: const Icon(Icons.movie_creation_outlined),
                      label: const Text('Render pasted spec'),
                    ),
                  ),
                ]),
              ],
            ),
          ),
          Theme(
            data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
            child: ExpansionTile(
              tilePadding: EdgeInsets.zero,
              childrenPadding: EdgeInsets.zero,
              title: const Text('Tools: check public uploads', style: TextStyle(color: studioMuted, fontSize: 14)),
              children: [
                const Text(
                  'YouTube keeps uploads private until a Google project passes its API audit. This test shows whether yours is affected.',
                  style: TextStyle(color: studioMuted, height: 1.4),
                ),
                const SizedBox(height: 10),
                OutlinedButton.icon(
                  onPressed: checkingUploads ? null : checkUploads,
                  icon: checkingUploads ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)) : const Icon(Icons.verified_outlined),
                  label: const Text('Run the upload test'),
                ),
                if (uploadCheck != null) callout('${uploadCheck!['message']}\n${uploadCheck!['cleanup']}', bad: uploadCheck!['public_uploads_allowed'] != true),
              ],
            ),
          ),
        ]),
      );

  Widget draftCard() {
    final current = draft!;
    final scenes = current['scenes'] is List ? current['scenes'] as List : const [];
    final warnings = current['warnings'] is List ? current['warnings'] as List : const [];
    final publish = current['publish'] is Map ? current['publish'] as Map : const {};
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: cardDecoration,
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(current['topic']?.toString() ?? 'Your film', style: const TextStyle(fontSize: 21, fontWeight: FontWeight.w900)),
        const SizedBox(height: 4),
        Text('${scenes.length} scenes · facts from Wikipedia', style: const TextStyle(color: studioMuted)),
        label('NARRATION'),
        SelectableText(current['narration']?.toString() ?? '', style: const TextStyle(height: 1.5)),
        label('YOUTUBE TITLE'),
        Text(publish['title']?.toString() ?? '', style: const TextStyle(fontWeight: FontWeight.w700)),
        for (final warning in warnings) callout(warning.toString(), bad: false),
        const SizedBox(height: 16),
        FilledButton.icon(
          onPressed: busy ? null : renderDraft,
          icon: busy ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)) : const Icon(Icons.movie_creation_outlined),
          label: const Text('Render this film'),
          style: FilledButton.styleFrom(backgroundColor: studioLime, foregroundColor: Colors.black, padding: const EdgeInsets.symmetric(vertical: 15)),
        ),
        const SizedBox(height: 8),
        Row(children: [
          Expanded(
            child: OutlinedButton(
              onPressed: busy ? null : generate,
              child: Text(topicController.text.trim().isEmpty ? 'Another topic' : 'Write it again'),
            ),
          ),
          const SizedBox(width: 10),
          TextButton(onPressed: busy ? null : () => setState(() => draft = null), child: const Text('Discard')),
        ]),
      ]),
    );
  }

  Widget progressCard({required String heading, String? detail, double? value}) => Container(
        padding: const EdgeInsets.all(16),
        decoration: cardDecoration,
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(heading, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
          const SizedBox(height: 12),
          LinearProgressIndicator(value: value, color: studioLime, backgroundColor: Colors.white12),
          const SizedBox(height: 10),
          Text(detail ?? 'Starting...', style: const TextStyle(color: studioMuted, height: 1.4)),
          if (notice != null) Padding(padding: const EdgeInsets.only(top: 8), child: Text(notice!, style: const TextStyle(color: Color(0xFFFF765E), fontSize: 12))),
        ]),
      );

  Widget reviewCard(VideoPlayerController controller) {
    final ratio = controller.value.aspectRatio > 0 ? controller.value.aspectRatio : 9 / 16;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxHeight: 460),
          child: ClipRRect(
            borderRadius: BorderRadius.circular(18),
            child: AspectRatio(
              aspectRatio: ratio,
              child: Stack(alignment: Alignment.center, children: [
                VideoPlayer(controller),
                IconButton.filled(
                  iconSize: 34,
                  onPressed: () => setState(() {
                    controller.value.isPlaying ? controller.pause() : controller.play();
                  }),
                  icon: Icon(controller.value.isPlaying ? Icons.pause : Icons.play_arrow),
                ),
                Positioned(
                  left: 8,
                  right: 8,
                  bottom: 8,
                  child: VideoProgressIndicator(
                    controller,
                    allowScrubbing: true,
                    colors: const VideoProgressColors(playedColor: studioLime, bufferedColor: Colors.white54, backgroundColor: Colors.black26),
                  ),
                ),
              ]),
            ),
          ),
        ),
      ),
      label('CHANNEL'),
      if (channels.isEmpty)
        const Text('No YouTube channel connected. Connect one in the Publish tab, then refresh.', style: TextStyle(color: studioMuted, height: 1.4))
      else
        DropdownButtonFormField<String>(
          value: selectedChannel,
          decoration: const InputDecoration(labelText: 'Upload to'),
          items: channels
              .map((c) => DropdownMenuItem<String>(
                    value: c['channel_id'].toString(),
                    child: Text(c['channel_title']?.toString() ?? c['channel_id'].toString()),
                  ))
              .toList(),
          onChanged: uploaded != null ? null : (value) => setState(() => selectedChannel = value),
        ),
      label('TITLE, CAPTION AND TAGS'),
      TextField(controller: title, maxLength: 100, enabled: uploaded == null, decoration: const InputDecoration(labelText: 'Title')),
      const SizedBox(height: 10),
      TextField(
        controller: description,
        maxLines: 6,
        maxLength: 5000,
        enabled: uploaded == null,
        decoration: const InputDecoration(labelText: 'Description and hashtags', alignLabelWithHint: true),
      ),
      const SizedBox(height: 10),
      TextField(controller: tags, enabled: uploaded == null, decoration: const InputDecoration(labelText: 'Tags', helperText: 'Separate tags with commas')),
      const SizedBox(height: 8),
      OutlinedButton.icon(
        onPressed: scouting || uploaded != null ? null : scout,
        icon: scouting ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)) : const Icon(Icons.travel_explore_outlined),
        label: const Text('Suggest titles from popular Shorts'),
      ),
      if (scoutResult != null) scoutPanel(scoutResult!),
      const SizedBox(height: 14),
      DropdownButtonFormField<String>(
        value: privacy,
        decoration: const InputDecoration(labelText: 'Visibility'),
        items: const [
          DropdownMenuItem(value: 'private', child: Text('Private')),
          DropdownMenuItem(value: 'unlisted', child: Text('Unlisted')),
          DropdownMenuItem(value: 'public', child: Text('Public')),
        ],
        onChanged: uploaded != null ? null : (value) => setState(() => privacy = value ?? 'private'),
      ),
      const SizedBox(height: 14),
      Row(children: [
        Expanded(
          child: OutlinedButton.icon(
            onPressed: sharing ? null : () => shareFile('/v1/engine2/runs/$runId/video', 'syncral-film-$runId.mp4', 'video/mp4', title.text.trim()),
            icon: const Icon(Icons.ios_share_rounded),
            label: const Text('Save / share'),
          ),
        ),
        const SizedBox(width: 10),
        Expanded(
          child: OutlinedButton.icon(
            onPressed: sharing ? null : () => shareFile('/v1/engine2/runs/$runId/subtitles', 'syncral-film-$runId.srt', 'application/x-subrip', 'Subtitles for ${title.text.trim()}'),
            icon: const Icon(Icons.subtitles_outlined),
            label: const Text('Subtitles'),
          ),
        ),
      ]),
      const SizedBox(height: 18),
      FilledButton.icon(
        onPressed: uploading || uploaded != null ? null : upload,
        icon: uploading ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)) : const Icon(Icons.upload_rounded),
        label: Text(uploaded != null ? 'Uploaded' : 'Upload to YouTube'),
        style: FilledButton.styleFrom(backgroundColor: studioLime, foregroundColor: Colors.black, padding: const EdgeInsets.symmetric(vertical: 15)),
      ),
      if (uploaded != null) resultCard(uploaded!),
      const SizedBox(height: 10),
      OutlinedButton.icon(onPressed: newFilm, icon: const Icon(Icons.add_rounded), label: const Text('Start a new film')),
    ]);
  }

  Widget resultCard(Map<String, dynamic> result) {
    final actual = result['privacy_status']?.toString();
    final asked = result['requested_privacy']?.toString();
    return Container(
      margin: const EdgeInsets.only(top: 14),
      padding: const EdgeInsets.all(15),
      decoration: cardDecoration,
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(result['already_published'] == true ? 'ALREADY UPLOADED' : 'UPLOADED', style: const TextStyle(color: studioLime, fontSize: 18, fontWeight: FontWeight.w900)),
        const SizedBox(height: 6),
        SelectableText(result['url']?.toString() ?? 'Video ${result['video_id']}', style: const TextStyle(color: studioMuted)),
        const SizedBox(height: 4),
        Text('Visibility on YouTube: ${actual ?? 'unknown'}', style: const TextStyle(color: studioMuted)),
        if (actual != null && asked != null && actual != asked)
          callout('You asked for $asked but YouTube set $actual. This usually means the Google project has not passed YouTube\'s API audit, so uploads are forced to private.'),
      ]),
    );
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
    if (time == null) return 'Render';
    final hh = time.hour.toString().padLeft(2, '0');
    final mm = time.minute.toString().padLeft(2, '0');
    return '${time.day}/${time.month}  $hh:$mm';
  }

  Widget recentRenders() {
    if (runs.isEmpty) return const SizedBox.shrink();
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      label('RECENT RENDERS'),
      for (final item in runs.take(6))
        Container(
          margin: const EdgeInsets.only(bottom: 8),
          decoration: cardDecoration,
          child: ListTile(
            onTap: busy || preparing ? null : () => openRecent(item),
            title: Text(whenLabel(item), style: const TextStyle(fontWeight: FontWeight.w700)),
            trailing: Text(statusLabel(item), style: TextStyle(color: statusLabel(item) == 'Ready' ? studioLime : studioMuted, fontWeight: FontWeight.w800)),
          ),
        ),
    ]);
  }

  @override
  Widget build(BuildContext context) {
    final controller = player;
    final progress = (run?['progress'] as num?)?.toDouble();
    return ListView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 30), children: [
      Row(children: [
        const Expanded(child: Text('Engine 2', style: TextStyle(fontSize: 30, fontWeight: FontWeight.w900))),
        IconButton(
          tooltip: 'Refresh',
          onPressed: busy ? null : () { loadRuns(); loadChannels(); },
          icon: const Icon(Icons.refresh_rounded),
        ),
      ]),
      const Text('Documentary map renderer', style: TextStyle(color: studioMuted)),
      const SizedBox(height: 16),
      if (controller != null && controller.value.isInitialized)
        reviewCard(controller)
      else if (preparing)
        progressCard(heading: 'Fetching the finished video', detail: 'Downloading it from the render. This can take a minute.')
      else if (generating)
        progressCard(heading: 'Writing the script', detail: 'Reading Wikipedia, writing the narration and checking every fact against the article. This takes about half a minute.')
      else if (rendering)
        progressCard(
          heading: 'Rendering your film',
          detail: run?['current_step']?.toString() ?? 'Waiting for the render to start...',
          value: progress != null && progress > 0 ? progress : null,
        )
      else if (draft != null)
        draftCard()
      else
        composeCard(),
      if (failure != null) callout(failure!),
      if (error != null) callout(error!),
      recentRenders(),
    ]);
  }
}
