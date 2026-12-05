import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:video_player/video_player.dart';

const _violet = Color(0xFF7652D6);

class ClipReviewScreen extends StatefulWidget {
  const ClipReviewScreen({
    required this.apiBase,
    required this.token,
    required this.job,
    super.key,
  });
  final String apiBase;
  final String token;
  final Map<String, dynamic> job;

  @override
  State<ClipReviewScreen> createState() => _ClipReviewScreenState();
}

class _ClipReviewScreenState extends State<ClipReviewScreen> {
  VideoPlayerController? player;
  bool loading = true;
  String? error;
  String? playbackUrl;
  List<dynamic> integrations = [];
  bool loadingIntegrations = false;

  Map<String, String> get headers => {
        'Accept': 'application/json',
        'X-App-Token': widget.token,
      };

  Future<dynamic> api(String path, {Map<String, dynamic>? body}) async {
    final uri = Uri.parse('${widget.apiBase}$path');
    final response = body == null
        ? await http.get(uri, headers: headers)
        : await http.post(uri,
            headers: {...headers, 'Content-Type': 'application/json'},
            body: jsonEncode(body));
    dynamic data;
    try {
      data = response.body.isEmpty ? {} : jsonDecode(response.body);
    } catch (_) {
      data = {'detail': response.body};
    }
    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw Exception(data is Map
          ? data['detail'] ?? 'Server returned HTTP ${response.statusCode}'
          : 'Server returned HTTP ${response.statusCode}');
    }
    return data;
  }

  @override
  void initState() {
    super.initState();
    loadClip();
  }

  Future<void> loadClip() async {
    try {
      final id = widget.job['id'];
      final data = await api('/v1/jobs/$id/playback');
      final url = data['url'] as String?;
      if (url == null || url.isEmpty) throw Exception('The server did not return a playback URL.');
      final controller = VideoPlayerController.networkUrl(Uri.parse(url));
      await controller.initialize();
      if (!mounted) {
        await controller.dispose();
        return;
      }
      setState(() {
        playbackUrl = url;
        player = controller;
        loading = false;
      });
    } catch (e) {
      if (mounted) setState(() {
        loading = false;
        error = e.toString().replaceFirst('Exception: ', '');
      });
    }
  }

  Future<void> loadIntegrations() async {
    setState(() {
      loadingIntegrations = true;
      error = null;
    });
    try {
      final data = await api('/v1/integrations');
      if (data['configured'] != true) {
        throw Exception(data['message'] ?? 'Postiz is not configured on the server.');
      }
      if (!mounted) return;
      setState(() => integrations = List<dynamic>.from(data['channels'] ?? []));
      if (integrations.isEmpty) throw Exception('Postiz is connected, but no social channels are available.');
      showPublishSheet();
    } catch (e) {
      if (mounted) setState(() => error = e.toString().replaceFirst('Exception: ', ''));
    } finally {
      if (mounted) setState(() => loadingIntegrations = false);
    }
  }

  Future<void> showPublishSheet() async {
    final caption = TextEditingController(
      text: (widget.job['result_json']?['caption'] ??
              widget.job['metadata_json']?['title'] ??
              'New gaming clip')
          .toString(),
    );
    final settingsText = TextEditingController(text: '{"__type":"general"}');
    final selected = <String>{};
    String type = 'draft';
    String? publishError;
    await showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (sheetContext) => StatefulBuilder(
        builder: (context, setSheet) => Padding(
          padding: EdgeInsets.fromLTRB(
              20, 8, 20, MediaQuery.of(context).viewInsets.bottom + 20),
          child: SingleChildScrollView(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                const Text('Publish clip',
                    style: TextStyle(fontSize: 22, fontWeight: FontWeight.w800)),
                const SizedBox(height: 5),
                const Text('Choose connected channels and prepare the post.',
                    style: TextStyle(color: const Color(0xFF9A9DA8))),
                const SizedBox(height: 16),
                const Text('Channels', style: TextStyle(fontWeight: FontWeight.w700)),
                for (final channel in integrations)
                  CheckboxListTile(
                    contentPadding: EdgeInsets.zero,
                    value: selected.contains((channel['id'] ?? '').toString()),
                    title: Text((channel['name'] ??
                            channel['identifier'] ??
                            channel['provider'] ??
                            'Social channel')
                        .toString()),
                    subtitle: Text((channel['type'] ?? channel['provider'] ?? '').toString()),
                    onChanged: (checked) => setSheet(() {
                      final id = (channel['id'] ?? '').toString();
                      if (checked == true && id.isNotEmpty) {
                        selected.add(id);
                      } else {
                        selected.remove(id);
                      }
                    }),
                  ),
                const SizedBox(height: 10),
                TextField(
                  controller: caption,
                  maxLines: 4,
                  decoration: const InputDecoration(
                    labelText: 'Caption',
                    alignLabelWithHint: true,
                  ),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: settingsText,
                  maxLines: 3,
                  decoration: const InputDecoration(
                    labelText: 'Postiz platform settings (JSON)',
                    helperText: 'Existing channel settings are reused when available; otherwise enter the settings required by your social platform.',
                    alignLabelWithHint: true,
                  ),
                ),
                const SizedBox(height: 12),
                SegmentedButton<String>(
                  segments: const [
                    ButtonSegment(value: 'draft', label: Text('Save draft')),
                    ButtonSegment(value: 'now', label: Text('Publish now')),
                  ],
                  selected: {type},
                  onSelectionChanged: (values) => setSheet(() => type = values.first),
                ),
                if (publishError != null) ...[
                  const SizedBox(height: 10),
                  Text(publishError!, style: const TextStyle(color: const Color(0xFFFF765E))),
                ],
                const SizedBox(height: 14),
                SizedBox(
                  width: double.infinity,
                  child: FilledButton(
                    onPressed: () async {
                      if (selected.isEmpty) {
                        setSheet(() => publishError = 'Select at least one channel.');
                        return;
                      }
                      if (caption.text.trim().isEmpty) {
                        setSheet(() => publishError = 'Enter a caption.');
                        return;
                      }
                      dynamic parsedSettings;
                      try {
                        parsedSettings = jsonDecode(settingsText.text);
                      } catch (_) {
                        setSheet(() => publishError = 'Platform settings must be valid JSON.');
                        return;
                      }
                      final settingsById = <String, dynamic>{};
                      for (final channel in integrations) {
                        final id = (channel['id'] ?? '').toString();
                        if (!selected.contains(id)) continue;
                        final existingSettings = channel['settings'];
                        settingsById[id] = existingSettings is Map && existingSettings.isNotEmpty
                            ? existingSettings
                            : parsedSettings;
                      }
                      try {
                        await api('/v1/jobs/${widget.job['id']}/publish', body: {
                          'integration_ids': selected.toList(),
                          'caption': caption.text.trim(),
                          'type': type,
                          'settings': settingsById,
                        });
                        if (sheetContext.mounted) Navigator.pop(sheetContext);
                        if (mounted) {
                          ScaffoldMessenger.of(this.context).showSnackBar(
                            SnackBar(content: Text(type == 'draft'
                                ? 'Post saved as a draft in Postiz.'
                                : 'Post submitted to Postiz for publishing.')),
                          );
                        }
                      } catch (e) {
                        setSheet(() => publishError =
                            e.toString().replaceFirst('Exception: ', ''));
                      }
                    },
                    child: Text(type == 'draft' ? 'Save Postiz draft' : 'Publish now'),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  @override
  void dispose() {
    player?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final controller = player;
    return Scaffold(
      appBar: AppBar(title: const Text('Clip review')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          if (loading)
            const SizedBox(height: 230,
                child: Center(child: CircularProgressIndicator()))
          else if (controller != null && controller.value.isInitialized)
            ClipRRect(
              borderRadius: BorderRadius.circular(18),
              child: AspectRatio(
                aspectRatio: controller.value.aspectRatio,
                child: Stack(
                  alignment: Alignment.center,
                  children: [
                    VideoPlayer(controller),
                    IconButton.filled(
                      iconSize: 34,
                      onPressed: () => setState(() {
                        controller.value.isPlaying
                            ? controller.pause()
                            : controller.play();
                      }),
                      icon: Icon(controller.value.isPlaying
                          ? Icons.pause
                          : Icons.play_arrow),
                    ),
                    Positioned(
                      left: 8,
                      right: 8,
                      bottom: 8,
                      child: VideoProgressIndicator(controller,
                          allowScrubbing: true,
                          colors: const VideoProgressColors(
                            playedColor: _violet,
                            bufferedColor: Colors.white54,
                            backgroundColor: Colors.black26,
                          )),
                    ),
                  ],
                ),
              ),
            )
          else
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Text(error ?? 'Clip playback is not available.'),
              ),
            ),
          const SizedBox(height: 18),
          Text(
            (widget.job['source_url'] ?? 'Completed clip').toString(),
            style: const TextStyle(fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 5),
          Text('Job ${widget.job['id']}',
              style: const TextStyle(fontSize: 11, color: Colors.black54)),
          const SizedBox(height: 18),
          FilledButton.icon(
            onPressed: loadingIntegrations ? null : loadIntegrations,
            icon: loadingIntegrations
                ? const SizedBox(width: 17, height: 17,
                    child: CircularProgressIndicator(strokeWidth: 2))
                : const Icon(Icons.send_rounded),
            label: const Text('Review and publish with Postiz'),
          ),
          if (error != null && controller != null)
            Padding(
              padding: const EdgeInsets.only(top: 10),
              child: Text(error!, style: const TextStyle(color: Colors.red)),
            ),
          const SizedBox(height: 10),
          const Text(
            'Publishing requires a configured Postiz API key, connected social channels and valid platform settings.',
            style: TextStyle(fontSize: 12, color: Colors.black54),
          ),
        ],
      ),
    );
  }
}
