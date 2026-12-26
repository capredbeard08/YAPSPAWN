import 'package:flutter/material.dart';
import 'package:video_player/video_player.dart';

/// Shared look for all three Syncral studios: dark base, one bright accent
/// per studio, rounded cards and generous spacing.
const studioLime = Color(0xFFB8FF00); // Engine 1 · clipping
const studioBlue = Color(0xFF6EA8FF); // Engine 2 · film
const studioYellow = Color(0xFFFFD640); // Engine 3 · stick studio (caption yellow)

const studioBg = Color(0xFF0B0C0F);
const studioPanel = Color(0xFF17191F);
const studioPanelSoft = Color(0xFF121419);
const studioBorder = Color(0xFF262932);
const studioMuted = Color(0xFF9A9DA8);
const studioDanger = Color(0xFFFF765E);

const studioCardRadius = 20.0;

BoxDecoration studioCard({Color? border}) => BoxDecoration(
      color: studioPanel,
      borderRadius: BorderRadius.circular(studioCardRadius),
      border: Border.all(color: border ?? studioBorder),
    );

class StudioPill extends StatelessWidget {
  const StudioPill({required this.label, required this.value, required this.accent, super.key});
  final String label;
  final String value;
  final Color accent;
  @override
  Widget build(BuildContext context) => Expanded(
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 13),
          decoration: studioCard(),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(label, style: const TextStyle(color: studioMuted, fontSize: 10, letterSpacing: 1.1, fontWeight: FontWeight.w800)),
              const SizedBox(height: 5),
              Text(value, style: TextStyle(fontSize: 22, fontWeight: FontWeight.w900, color: accent)),
            ],
          ),
        ),
      );
}

/// A 9:16 style thumbnail card used for renders on every studio home screen.
class RenderThumb extends StatelessWidget {
  const RenderThumb({
    required this.title,
    required this.status,
    required this.accent,
    this.subtitle = '',
    this.onTap,
    this.footer,
    super.key,
  });
  final String title;
  final String subtitle;
  final String status;
  final Color accent;
  final VoidCallback? onTap;
  final Widget? footer;
  @override
  Widget build(BuildContext context) {
    final ready = status.toLowerCase() == 'ready' || status.toLowerCase() == 'completed';
    return GestureDetector(
      onTap: onTap,
      child: Container(
        decoration: studioCard(),
        clipBehavior: Clip.antiAlias,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            AspectRatio(
              aspectRatio: 9 / 16,
              child: Container(
                decoration: BoxDecoration(
                  gradient: LinearGradient(
                    begin: Alignment.topLeft,
                    end: Alignment.bottomRight,
                    colors: [accent.withOpacity(.20), const Color(0xFF050505)],
                  ),
                ),
                child: Stack(
                  children: [
                    Positioned(
                      left: 12,
                      right: 12,
                      top: 16,
                      child: Text(
                        title.toUpperCase(),
                        maxLines: 3,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w900, fontSize: 13, letterSpacing: 0.4),
                      ),
                    ),
                    Center(
                      child: Container(
                        width: 40,
                        height: 40,
                        decoration: BoxDecoration(color: Colors.black54, shape: BoxShape.circle, border: Border.all(color: accent.withOpacity(.7))),
                        child: Icon(Icons.play_arrow_rounded, color: accent, size: 26),
                      ),
                    ),
                    Positioned(
                      left: 10,
                      right: 10,
                      bottom: 10,
                      child: Container(
                        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                        decoration: BoxDecoration(
                          color: Colors.black54,
                          borderRadius: BorderRadius.circular(8),
                          border: Border.all(color: (ready ? accent : studioMuted).withOpacity(.5)),
                        ),
                        child: Text(
                          status.toUpperCase(),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(fontSize: 9, fontWeight: FontWeight.w900, letterSpacing: 0.8, color: ready ? accent : Colors.white70),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 10, 12, 12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  if (subtitle.isNotEmpty) ...[
                    Text(subtitle, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(color: studioMuted, fontSize: 11)),
                    const SizedBox(height: 4),
                  ],
                  if (footer != null) footer!,
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Big primary action on each studio home screen.
class BigMakeButton extends StatelessWidget {
  const BigMakeButton({required this.label, required this.icon, required this.accent, required this.onPressed, this.busy = false, super.key});
  final String label;
  final IconData icon;
  final Color accent;
  final VoidCallback? onPressed;
  final bool busy;
  @override
  Widget build(BuildContext context) => SizedBox(
        width: double.infinity,
        child: FilledButton.icon(
          onPressed: busy ? null : onPressed,
          icon: busy
              ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
              : Icon(icon, size: 26),
          label: Text(label, style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w900)),
          style: FilledButton.styleFrom(
            backgroundColor: accent,
            foregroundColor: Colors.black,
            padding: const EdgeInsets.symmetric(vertical: 20),
            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(18)),
          ),
        ),
      );
}

/// YouTube channel block shared by upload screens: connect / reconnect /
/// disconnect are always available. `channels` is the list from the server.
class YouTubeChannelBlock extends StatelessWidget {
  const YouTubeChannelBlock({
    required this.channels,
    required this.selected,
    required this.onSelected,
    required this.onConnect,
    required this.onDisconnect,
    this.connecting = false,
    this.busy = false,
    this.locked = false,
    this.accent = studioLime,
    super.key,
  });
  final List<Map<String, dynamic>> channels;
  final String? selected;
  final ValueChanged<String?> onSelected;
  final VoidCallback onConnect;
  final VoidCallback onDisconnect;
  final bool connecting;
  final bool busy;
  final bool locked;
  final Color accent;
  @override
  Widget build(BuildContext context) {
    if (channels.isEmpty) {
      return Container(
        padding: const EdgeInsets.all(16),
        decoration: studioCard(),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text('No YouTube channel connected', style: TextStyle(fontWeight: FontWeight.w800)),
            const SizedBox(height: 5),
            const Text('Connect the channel where Syncral should upload. Google will ask for permission once.', style: TextStyle(color: studioMuted, height: 1.4)),
            const SizedBox(height: 12),
            FilledButton.icon(
              onPressed: busy || connecting ? null : onConnect,
              style: FilledButton.styleFrom(backgroundColor: accent, foregroundColor: Colors.black),
              icon: const Icon(Icons.account_circle_outlined),
              label: Text(connecting ? 'Opening Google...' : 'Connect YouTube'),
            ),
          ],
        ),
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        DropdownButtonFormField<String>(
          value: selected,
          decoration: const InputDecoration(labelText: 'Upload to'),
          items: channels
              .map((c) => DropdownMenuItem<String>(
                    value: c['channel_id'].toString(),
                    child: Text(c['channel_title']?.toString() ?? c['channel_id'].toString(), overflow: TextOverflow.ellipsis),
                  ))
              .toList(),
          onChanged: locked ? null : onSelected,
        ),
        const SizedBox(height: 10),
        Row(children: [
          Expanded(
            child: OutlinedButton.icon(
              onPressed: busy || connecting ? null : onConnect,
              icon: const Icon(Icons.link_rounded, size: 18),
              label: Text(connecting ? 'Opening Google...' : 'Reconnect'),
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: OutlinedButton.icon(
              onPressed: busy || locked ? null : onDisconnect,
              icon: const Icon(Icons.link_off_rounded, size: 18),
              label: const Text('Disconnect'),
            ),
          ),
        ]),
      ],
    );
  }
}

/// Inline video preview with play/pause and a scrubber.
class VideoPreview extends StatelessWidget {
  const VideoPreview({required this.controller, required this.accent, this.maxHeight = 440, super.key});
  final VideoPlayerController controller;
  final Color accent;
  final double maxHeight;
  @override
  Widget build(BuildContext context) {
    final ratio = controller.value.aspectRatio > 0 ? controller.value.aspectRatio : 9 / 16;
    return Center(
      child: ConstrainedBox(
        constraints: BoxConstraints(maxHeight: maxHeight),
        child: ClipRRect(
          borderRadius: BorderRadius.circular(18),
          child: AspectRatio(
            aspectRatio: ratio,
            child: Stack(alignment: Alignment.center, children: [
              VideoPlayer(controller),
              IconButton.filled(
                iconSize: 32,
                onPressed: () => controller.value.isPlaying ? controller.pause() : controller.play(),
                icon: Icon(controller.value.isPlaying ? Icons.pause : Icons.play_arrow),
              ),
              Positioned(
                left: 8,
                right: 8,
                bottom: 8,
                child: VideoProgressIndicator(
                  controller,
                  allowScrubbing: true,
                  colors: VideoProgressColors(playedColor: accent, bufferedColor: Colors.white54, backgroundColor: Colors.black26),
                ),
              ),
            ]),
          ),
        ),
      ),
    );
  }
}
