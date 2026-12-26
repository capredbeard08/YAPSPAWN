import 'package:flutter/material.dart';
import 'package:video_player/video_player.dart';

/// Syncral look: light cream base (#F5F1E8), bold black type, white cards with
/// soft shadows and generous corners. Coral orange is the main accent. Each
/// studio keeps one small marker colour so they are easy to tell apart:
/// Engine 1 coral, Engine 2 violet, Engine 3 warm yellow.
const studioBg = Color(0xFFF5F1E8);
const studioInk = Color(0xFF141414);
const studioPanel = Color(0xFFFFFFFF); // white cards
const studioPanelSoft = Color(0xFFFBF8F2); // sheets and soft panels
const studioBorder = Color(0xFFE6DFD2);
const studioMuted = Color(0xFF5F5A52); // readable grey on cream and white

const studioCoral = Color(0xFFF2693C); // main accent: buttons, active pill item
const studioCoralSoft = Color(0xFFFFE7DC);

// Studio marker colours (small accents only)
const studioLime = studioCoral; // Engine 1 · clipping marker (coral)
const studioBlue = Color(0xFF7A4BEA); // Engine 2 · film marker (violet)
const studioYellow = Color(0xFFF5B400); // Engine 3 · stick studio marker (warm yellow)
const studioYellowSoft = Color(0xFFFFF1C9);
const studioBlueSoft = Color(0xFFEDE5FF);

const studioDanger = Color(0xFFB3261E);
const studioDangerSoft = Color(0xFFFBE6E3);
const studioSuccessSoft = Color(0xFFE7F4E4);

const studioCardRadius = 24.0;

List<BoxShadow> get studioShadow => const [
      BoxShadow(color: Color(0x14000000), blurRadius: 18, offset: Offset(0, 8)),
      BoxShadow(color: Color(0x0A000000), blurRadius: 4, offset: Offset(0, 2)),
    ];

BoxDecoration studioCard({Color? border}) => BoxDecoration(
      color: studioPanel,
      borderRadius: BorderRadius.circular(studioCardRadius),
      border: Border.all(color: border ?? studioBorder),
      boxShadow: studioShadow,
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
              Row(children: [
                Container(width: 8, height: 8, decoration: BoxDecoration(color: accent, shape: BoxShape.circle)),
                const SizedBox(width: 7),
                Expanded(child: Text(value, style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w900, color: studioInk))),
              ]),
            ],
          ),
        ),
      );
}

/// Floating white pill bottom bar with four line icons. The active icon is
/// coral orange.
class FloatingPillBar extends StatelessWidget {
  const FloatingPillBar({required this.icons, required this.activeIndex, required this.onTap, this.labels, super.key});
  final List<IconData> icons;
  final List<String>? labels;
  final int activeIndex;
  final ValueChanged<int> onTap;
  String _label(int i) => (labels != null && i < labels!.length) ? labels![i] : 'Tab ${i + 1}';
  @override
  Widget build(BuildContext context) {
    return SafeArea(
      top: false,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(44, 0, 44, 14),
        child: Container(
          height: 64,
          decoration: BoxDecoration(
            color: studioPanel,
            borderRadius: BorderRadius.circular(32),
            border: Border.all(color: studioBorder),
            boxShadow: const [
              BoxShadow(color: Color(0x22000000), blurRadius: 24, offset: Offset(0, 10)),
            ],
          ),
          child: Row(
            mainAxisAlignment: MainAxisAlignment.spaceEvenly,
            children: List.generate(icons.length, (i) {
              final active = i == activeIndex;
              return Semantics(
                button: true,
                selected: active,
                label: _label(i),
                child: InkWell(
                  customBorder: const CircleBorder(),
                  onTap: () => onTap(i),
                  child: Tooltip(
                    message: _label(i),
                    child: Container(
                      width: 52,
                      height: 52,
                      decoration: BoxDecoration(
                        color: active ? studioCoralSoft : Colors.transparent,
                        shape: BoxShape.circle,
                      ),
                      child: Icon(
                        icons[i],
                        size: 25,
                        color: active ? studioCoral : studioInk.withOpacity(.55),
                      ),
                    ),
                  ),
                ),
              );
            }),
          ),
        ),
      ),
    );
  }
}

/// Black 9:16 thumbnail card used for renders on every studio home screen.
/// Thumbnails stay black so the white stick drawings pop on the cream base.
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
    final lower = status.toLowerCase();
    final ready = lower == 'ready' || lower == 'completed';
    final failed = lower == 'failed';
    final pillText = failed ? studioDanger : (ready ? studioInk : studioMuted);
    final pillBg = failed ? studioDangerSoft : (ready ? studioCoralSoft : studioPanelSoft);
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
                color: const Color(0xFF0A0A0A),
                child: Stack(
                  children: [
                    Positioned(
                      left: 12,
                      right: 12,
                      top: 16,
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Row(children: [
                          Container(width: 6, height: 6, decoration: BoxDecoration(color: accent, shape: BoxShape.circle)),
                          const SizedBox(width: 5),
                          const Text('SYNCRAL', style: TextStyle(color: Colors.white54, fontSize: 8, letterSpacing: 1.4, fontWeight: FontWeight.w800)),
                        ]),
                        const SizedBox(height: 8),
                        Text(
                          title.toUpperCase(),
                          maxLines: 3,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w900, fontSize: 14, letterSpacing: 0.4, height: 1.15),
                        ),
                      ]),
                    ),
                    Center(
                      child: Container(
                        width: 42,
                        height: 42,
                        decoration: BoxDecoration(color: studioCoral, shape: BoxShape.circle),
                        child: const Icon(Icons.play_arrow_rounded, color: Colors.black, size: 26),
                      ),
                    ),
                    Positioned(
                      left: 10,
                      right: 10,
                      bottom: 10,
                      child: Row(children: [
                        Container(
                          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                          decoration: BoxDecoration(color: pillBg, borderRadius: BorderRadius.circular(8)),
                          child: Text(
                            status.toUpperCase(),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(fontSize: 9, fontWeight: FontWeight.w900, letterSpacing: 0.8, color: pillText),
                          ),
                        ),
                      ]),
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
                    Text(subtitle, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(color: studioMuted, fontSize: 11, fontWeight: FontWeight.w600)),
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

/// Big round coral plus button shown on each studio home screen.
class BigMakeButton extends StatelessWidget {
  const BigMakeButton({required this.label, required this.icon, required this.accent, required this.onPressed, this.busy = false, super.key});
  final String label;
  final IconData icon;
  final Color accent;
  final VoidCallback? onPressed;
  final bool busy;
  @override
  Widget build(BuildContext context) {
    return Semantics(
      button: true,
      label: label,
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          borderRadius: BorderRadius.circular(22),
          onTap: busy ? null : onPressed,
          child: Container(
            padding: const EdgeInsets.all(18),
            decoration: studioCard(border: accent.withOpacity(.35)),
            child: Row(children: [
              Container(
                width: 64,
                height: 64,
                decoration: BoxDecoration(
                  color: studioCoral,
                  shape: BoxShape.circle,
                  boxShadow: const [BoxShadow(color: Color(0x40F2693C), blurRadius: 16, offset: Offset(0, 6))],
                ),
                child: busy
                    ? const Padding(
                        padding: EdgeInsets.all(20),
                        child: CircularProgressIndicator(strokeWidth: 2.5, color: Colors.black),
                      )
                    : const Icon(Icons.add_rounded, color: Colors.black, size: 38),
              ),
              const SizedBox(width: 16),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(label, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w900, color: studioInk)),
                  const SizedBox(height: 4),
                  const Text('Tap the plus to start', style: TextStyle(fontSize: 12, color: studioMuted)),
                ]),
              ),
              Container(
                width: 10,
                height: 10,
                decoration: BoxDecoration(color: accent, shape: BoxShape.circle),
              ),
            ]),
          ),
        ),
      ),
    );
  }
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
    this.accent = studioCoral,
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
            const Text('No YouTube channel connected', style: TextStyle(fontWeight: FontWeight.w900, color: studioInk)),
            const SizedBox(height: 5),
            const Text('Connect the channel where Syncral should upload. Google will ask for permission once.', style: TextStyle(color: studioMuted, height: 1.4)),
            const SizedBox(height: 12),
            FilledButton.icon(
              onPressed: busy || connecting ? null : onConnect,
              style: FilledButton.styleFrom(backgroundColor: studioCoral, foregroundColor: Colors.black),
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
          borderRadius: BorderRadius.circular(22),
          child: AspectRatio(
            aspectRatio: ratio,
            child: Stack(alignment: Alignment.center, children: [
              VideoPlayer(controller),
              IconButton.filled(
                style: IconButton.styleFrom(backgroundColor: studioCoral, foregroundColor: Colors.black),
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
                  colors: const VideoProgressColors(playedColor: studioCoral, bufferedColor: Colors.white54, backgroundColor: Colors.black26),
                ),
              ),
            ]),
          ),
        ),
      ),
    );
  }
}


/// Dark theme kept for the Engine 2 film studio and the clip review screen, so
/// their dark video surfaces stay legible inside the cream app.
ThemeData filmDarkTheme() {
  const bg = Color(0xFF101115);
  const panel = Color(0xFF17191F);
  const line = Color(0xFF2C2F38);
  const soft = Color(0xFFB8B5AE);
  final base = ThemeData(
    useMaterial3: true,
    brightness: Brightness.dark,
    colorScheme: ColorScheme.fromSeed(seedColor: studioCoral, brightness: Brightness.dark).copyWith(
      primary: studioCoral,
      onPrimary: Colors.black,
      secondary: studioCoral,
      surface: panel,
      onSurface: Colors.white,
    ),
  );
  return base.copyWith(
    scaffoldBackgroundColor: bg,
    canvasColor: panel,
    dialogTheme: const DialogThemeData(backgroundColor: Color(0xFF1B1D24)),
    dividerColor: line,
    textTheme: base.textTheme.apply(bodyColor: Colors.white, displayColor: Colors.white),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: panel,
      labelStyle: const TextStyle(color: soft),
      helperStyle: const TextStyle(color: soft),
      hintStyle: const TextStyle(color: soft),
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: const BorderSide(color: line)),
      enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: const BorderSide(color: line)),
      focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: const BorderSide(color: studioCoral)),
    ),
    filledButtonTheme: FilledButtonThemeData(style: FilledButton.styleFrom(backgroundColor: studioCoral, foregroundColor: Colors.black)),
    outlinedButtonTheme: OutlinedButtonThemeData(style: OutlinedButton.styleFrom(foregroundColor: Colors.white, side: const BorderSide(color: line))),
    textButtonTheme: TextButtonThemeData(style: TextButton.styleFrom(foregroundColor: studioCoral)),
  );
}
