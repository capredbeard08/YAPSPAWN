import 'package:url_launcher/url_launcher.dart';

/// One place for how Syncral prepares YouTube Shorts uploads, used by every
/// screen that publishes (Engine 2, clip review, autonomy).
const int ytMaxTitle = 100;
const int ytMaxDescription = 5000;
const int ytMaxTags = 10;
const int ytMaxTagLength = 30;
const int ytShortsMaxHashtags = 6; // #Shorts plus up to five topic hashtags

/// Accepts a list of tags or a comma separated string. Strips '#', trims to
/// the YouTube tag limit, removes empty and duplicate tags, keeps at most 10.
List<String> cleanYoutubeTags(dynamic raw) {
  final out = <String>[];
  final items = raw is List ? raw : raw.toString().split(',');
  for (final item in items) {
    var tag = item.toString().trim().replaceAll('#', '').replaceAll(RegExp(r'\s+'), ' ');
    if (tag.length > ytMaxTagLength) tag = tag.substring(0, ytMaxTagLength).trim();
    if (tag.isEmpty) continue;
    if (out.any((t) => t.toLowerCase() == tag.toLowerCase())) continue;
    out.add(tag);
    if (out.length >= ytMaxTags) break;
  }
  return out;
}

String youtubeHashtag(String tag) {
  final word = tag.replaceAll(RegExp(r'[^\w]', unicode: true), '');
  return word.isEmpty ? '' : '#$word';
}

/// Shorts title (the caption): one line, at most 100 characters. It always
/// ends with #Shorts plus the topic hashtags (up to 6 hashtags in total), so
/// the words are trimmed to make room for the hashtags.
String shortsTitle(String raw, {dynamic tags}) {
  var plain = raw.trim().replaceAll(RegExp(r'\s+'), ' ');
  plain = plain.replaceAll(RegExp(r'#\w+'), '').replaceAll(RegExp(r'\s+'), ' ').trim();
  final hashtags = <String>['#Shorts'];
  if (tags != null) {
    for (final tag in cleanYoutubeTags(tags)) {
      if (hashtags.length >= ytShortsMaxHashtags) break;
      final hashtag = youtubeHashtag(tag);
      if (hashtag.isEmpty) continue;
      if (hashtags.any((h) => h.toLowerCase() == hashtag.toLowerCase())) continue;
      hashtags.add(hashtag);
    }
  }
  while (hashtags.length > 1 && plain.isNotEmpty && plain.length + 1 + hashtags.join(' ').length > ytMaxTitle) {
    hashtags.removeLast();
  }
  final line = hashtags.join(' ');
  if (plain.isEmpty) return line.length > ytMaxTitle ? line.substring(0, ytMaxTitle) : line;
  final room = ytMaxTitle - line.length - 1;
  final trimmed = plain.length > room ? plain.substring(0, room).trimRight() : plain;
  if (trimmed.isEmpty) return line.length > ytMaxTitle ? line.substring(0, ytMaxTitle) : line;
  return '$trimmed $line';
}

/// The hashtag line that goes at the end of a Shorts description or caption.
/// #Shorts comes first, then the best tag hashtags, at most 6 in total.
String shortsHashtagLine(dynamic rawTags, {bool hasShorts = false, int max = ytShortsMaxHashtags}) {
  final tags = cleanYoutubeTags(rawTags);
  final out = <String>[if (!hasShorts) '#Shorts'];
  for (final tag in tags) {
    if (out.length >= max) break;
    final hashtag = youtubeHashtag(tag);
    if (hashtag.isEmpty) continue;
    if (out.any((h) => h.toLowerCase() == hashtag.toLowerCase())) continue;
    out.add(hashtag);
  }
  return out.join(' ');
}

/// The Wikipedia credit every Engine 2 caption must keep. Added back if a
/// caption was edited or came from a film without one.
String wikipediaCredit({String title = '', String url = ''}) {
  final cleanTitle = title.trim().replaceAll('"', '');
  if (cleanTitle.isNotEmpty && url.trim().isNotEmpty) {
    return 'Facts from Wikipedia: "$cleanTitle" (${url.trim()}). CC BY-SA 4.0.';
  }
  if (cleanTitle.isNotEmpty) return 'Facts from Wikipedia: "$cleanTitle" (CC BY-SA 4.0).';
  if (url.trim().isNotEmpty) return 'Source: ${url.trim()} (Wikipedia, CC BY-SA 4.0).';
  return 'Facts from Wikipedia (CC BY-SA 4.0).';
}

/// Shorts description: caption text, a Wikipedia credit, then a hashtag line
/// that starts with #Shorts. Keeps existing hashtags and never doubles up a
/// hashtag or the credit. Capped at 5000 characters.
String shortsDescription(String rawDescription, dynamic rawTags, {String wikiTitle = '', String wikiUrl = '', bool wiki = false}) {
  var body = rawDescription.trim();
  final existing = <String>{};
  for (final match in RegExp(r'#\w+').allMatches(body)) {
    existing.add(match.group(0)!.toLowerCase());
  }
  final hasShorts = existing.contains('#shorts');
  // Drop a trailing line that is only hashtags, it gets rebuilt below.
  final lines = body.split('\n');
  while (lines.isNotEmpty && lines.last.trim().isNotEmpty && RegExp(r'^(#\w+\s*)+$').hasMatch(lines.last.trim())) {
    lines.removeLast();
  }
  body = lines.join('\n').trim();
  // Keep the wiki credit in the caption. Add it when it is missing.
  if (wiki && !RegExp(r'wikipedia', caseSensitive: false).hasMatch(body)) {
    final credit = wikipediaCredit(title: wikiTitle, url: wikiUrl);
    body = body.isEmpty ? credit : '$body\n\n$credit';
  }
  final line = shortsHashtagLine(rawTags, hasShorts: hasShorts);
  if (line.isEmpty) return body.length > ytMaxDescription ? body.substring(0, ytMaxDescription) : body;
  final combined = body.isEmpty ? line : '$body\n\n$line';
  return combined.length > ytMaxDescription ? combined.substring(0, ytMaxDescription) : combined;
}

/// Caption used when sharing the video file (share sheet text).
/// Same rule as the title: at most 100 characters, with #Shorts and the topic
/// hashtags at the end.
String shortsCaption(String rawTitle, dynamic rawTags) {
  return shortsTitle(rawTitle, tags: rawTags);
}

/// Normalises a publish block (from a generated spec or a text field) into
/// Shorts format. Used by every screen before saving or uploading.
Map<String, dynamic> shortsPublish(Map<String, dynamic> publish, {bool wiki = false, String wikiTitle = '', String wikiUrl = ''}) {
  final rawTags = publish['tags'] ?? publish['hashtags'];
  final tags = cleanYoutubeTags(rawTags ?? const []);
  final title = shortsTitle((publish['title'] ?? '').toString(), tags: tags);
  final sourceUrl = (publish['source_url'] ?? publish['wiki_url'] ?? '').toString();
  final sourceTitle = (publish['source_title'] ?? '').toString();
  return {
    'title': title,
    'description': shortsDescription(
      (publish['description'] ?? publish['caption'] ?? '').toString(),
      tags,
      wiki: wiki || sourceUrl.toLowerCase().contains('wikipedia.org'),
      wikiTitle: wikiTitle.isNotEmpty ? wikiTitle : sourceTitle,
      wikiUrl: wikiUrl.isNotEmpty ? wikiUrl : sourceUrl,
    ),
    'tags': tags,
  };
}

/// Opens Google's consent screen for a YouTube channel.
Future<void> launchYoutubeConnect(Future<dynamic> Function(String path) fetch) async {
  final data = await fetch('/v1/youtube/connect');
  final url = data is Map ? data['authorization_url']?.toString() : null;
  if (url == null || url.isEmpty) throw Exception('The server did not return a Google sign-in link.');
  final uri = Uri.parse(url);
  var opened = await launchUrl(uri, mode: LaunchMode.inAppBrowserView);
  if (!opened) opened = await launchUrl(uri, mode: LaunchMode.externalApplication);
  if (!opened) throw Exception('Could not open Google authorisation.');
}

/// Forgets a connected YouTube channel.
Future<void> deleteYoutubeChannel(Future<dynamic> Function(String path, String method) call, String channelId) async {
  await call('/v1/youtube/connections/$channelId', 'DELETE');
}
