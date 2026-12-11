import 'dart:async';
import 'dart:convert';
import 'dart:math';
import 'package:app_links/app_links.dart';
import 'package:crypto/crypto.dart';
import 'package:url_launcher/url_launcher.dart';
import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;
import 'clip_review.dart';
import 'studio_pages.dart';

const apiBase = String.fromEnvironment(
  'SYNCRAL_API_BASE_URL',
  defaultValue: String.fromEnvironment(
    'YAPSPAWN_API_BASE_URL',
    defaultValue: 'https://yapspawn-git-feature-syncral-autonomous-engine-capredbeard08.vercel.app',
  ),
);
const storage = FlutterSecureStorage();
const violet = Color(0xFF7652D6);
const orange = Color(0xFFB8FF00);

void main() => runApp(const SyncralApp());


class BrandSplashScreen extends StatefulWidget {
  const BrandSplashScreen({super.key});
  @override
  State<BrandSplashScreen> createState() => _BrandSplashScreenState();
}

class _BrandSplashScreenState extends State<BrandSplashScreen>
    with SingleTickerProviderStateMixin {
  late final AnimationController _controller = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 1050),
  );

  @override
  void initState() {
    super.initState();
    _controller.forward().whenComplete(() async {
      await Future<void>.delayed(const Duration(milliseconds: 650));
      if (!mounted) return;
      Navigator.of(context).pushReplacement(
        PageRouteBuilder<void>(
          pageBuilder: (_, __, ___) => const AppGate(),
          transitionDuration: const Duration(milliseconds: 350),
          transitionsBuilder: (_, animation, __, child) =>
              FadeTransition(opacity: animation, child: child),
        ),
      );
    });
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final pop = CurvedAnimation(parent: _controller, curve: Curves.easeOutBack);
    final fade = CurvedAnimation(parent: _controller, curve: Curves.easeIn);
    return Scaffold(
      backgroundColor: const Color(0xFF08090B),
      body: Center(
        child: AnimatedBuilder(
          animation: _controller,
          builder: (context, _) => FadeTransition(
            opacity: fade,
            child: Transform.scale(
              scale: 0.78 + (0.22 * pop.value),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Image.asset('assets/yapspawn_mascot.png', width: 236, height: 236),
                  const SizedBox(height: 18),
                  const Text(
                    'Syncral',
                    style: TextStyle(
                      color: Color(0xFFB8FF00),
                      fontSize: 30,
                      fontWeight: FontWeight.w900,
                      letterSpacing: 3.2,
                      shadows: [
                        Shadow(color: Color(0xFF8B35FF), blurRadius: 16, offset: Offset(0, 3)),
                      ],
                    ),
                  ),
                  const SizedBox(height: 7),
                  const Text(
                    'CLIPS WORTH LOSING BRAIN CELLS OVER',
                    textAlign: TextAlign.center,
                    style: TextStyle(color: Colors.white60, fontSize: 9, letterSpacing: 1.5),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class SyncralApp extends StatelessWidget {
  const SyncralApp({super.key});

  @override
  Widget build(BuildContext context) => MaterialApp(
        title: 'Syncral',
        debugShowCheckedModeBanner: false,
        theme: ThemeData(
          useMaterial3: true,
          colorScheme: ColorScheme.fromSeed(
            seedColor: violet,
            brightness: Brightness.dark,
            surface: const Color(0xFF101115),
          ).copyWith(primary: const Color(0xFFB8FF00), secondary: const Color(0xFF8B35FF), surface: const Color(0xFF101115)),
          scaffoldBackgroundColor: const Color(0xFF101115),
          appBarTheme: const AppBarTheme(
            backgroundColor: Color(0xFF101115),
            foregroundColor: Colors.white,
            elevation: 0,
            centerTitle: false,
          ),
          cardTheme: CardThemeData(
            color: Color(0xFF17191F),
            elevation: 0,
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(18),
              side: const BorderSide(color: Color(0xFF292B33)),
            ),
          ),
          inputDecorationTheme: InputDecorationTheme(
            filled: true,
            fillColor: const Color(0xFF17191F),
            border: OutlineInputBorder(
              borderRadius: BorderRadius.circular(13),
              borderSide: const BorderSide(color: Color(0xFF292B33)),
            ),
            enabledBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(13),
              borderSide: const BorderSide(color: Color(0xFF292B33)),
            ),
          ),
        ),
        home: const BrandSplashScreen(),
      );
}

class Api {
  Api(this.token);
  final String token;

  Future<dynamic> request(String path,
      {String method = 'GET', Map<String, dynamic>? body}) async {
    final uri = Uri.parse('$apiBase$path');
    final headers = <String, String>{
      'Accept': 'application/json',
      'Authorization': 'Bearer $token',
    };
    if (body != null) headers['Content-Type'] = 'application/json';
    late http.Response response;
    switch (method) {
      case 'POST':
        response = await http.post(uri, headers: headers, body: jsonEncode(body));
        break;
      default:
        response = await http.get(uri, headers: headers);
    }
    dynamic data;
    try {
      data = response.body.isEmpty ? {} : jsonDecode(response.body);
    } catch (_) {
      data = {'detail': response.body};
    }
    if (response.statusCode < 200 || response.statusCode >= 300) {
      final message = data is Map ? data['detail'] : null;
      throw Exception(message ?? 'Server returned HTTP ${response.statusCode}');
    }
    return data;
  }
}

class AppGate extends StatefulWidget {
  const AppGate({super.key});
  @override
  State<AppGate> createState() => _AppGateState();
}

class _AppGateState extends State<AppGate> {
  String? token;
  bool loading = true;
  final AppLinks _appLinks = AppLinks();
  StreamSubscription<Uri>? _linkSubscription;

  @override
  void initState() {
    super.initState();
    _initialize();
  }

  Future<void> _initialize() async {
    await _load();
    if (!mounted) return;
    _linkSubscription = _appLinks.uriLinkStream.listen(_handleAuthLink);
    final initialLink = await _appLinks.getInitialLink();
    if (initialLink != null) _handleAuthLink(initialLink);
  }

  Future<void> _handleAuthLink(Uri link) async {
    if (link.scheme != 'syncral' || link.host != 'auth') return;
    // YouTube OAuth completes in the system browser. Its callback returns
    // to this deep link so the dashboard can reload its connection status.
    if (link.queryParameters['youtube_connected'] == '1') {
      final saved = await storage.read(key: 'app_session');
      if (saved != null && saved.isNotEmpty) await _connected(saved);
      return;
    }
    final authError = link.queryParameters['error'];
    if (authError != null && authError.isNotEmpty) {
      if (!mounted) return;
      final messages = <String, String>{
        'google_signin_cancelled': 'Google sign-in was cancelled.',
        'signin_state_expired': 'This sign-in attempt expired. Please try again.',
        'missing_authorization_code': 'Google did not return a sign-in code. Please try again.',
        'signin_not_configured': 'Google sign-in is not configured on the server.',
        'google_token_exchange_failed': 'Google could not complete sign-in. Please try again.',
        'google_identity_missing': 'Google did not return your identity. Please try again.',
        'google_identity_invalid': 'Google identity verification failed. Please try again.',
        'google_account_not_authorised': 'This Google account is not authorised for Syncral.',
        'signin_state_invalid': 'This sign-in attempt is invalid. Please try again.',
      };
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(messages[authError] ?? 'Google sign-in failed: $authError')),
      );
      return;
    }
    final code = link.queryParameters['code'];
    if (code == null || code.isEmpty) return;
    try {
      final verifier = await storage.read(key: 'pkce_verifier');
      if (verifier == null || verifier.isEmpty) throw Exception('Sign-in attempt expired. Please try again.');
      final response = await http.post(
        Uri.parse('$apiBase/auth/google/exchange'),
        headers: {'Accept': 'application/json', 'Content-Type': 'application/json'},
        body: jsonEncode({'code': code, 'code_verifier': verifier}),
      );
      final data = jsonDecode(response.body);
      if (response.statusCode < 200 || response.statusCode >= 300 ||
          data is! Map || data['access_token'] is! String) {
        throw Exception(data is Map ? (data['detail'] ?? 'Google sign-in could not be completed.') : 'Google sign-in could not be completed.');
      }
      await storage.delete(key: 'pkce_verifier');
      await _connected(data['access_token'] as String);
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(e.toString().replaceFirst('Exception: ', ''))),
      );
    }
  }

  Future<void> _load() async {
    // Remove the old manually-entered app token; new sessions use a signed
    // Google owner session and are stored separately.
    await storage.delete(key: 'app_token');
    final saved = await storage.read(key: 'app_session');
    if (!mounted) return;
    setState(() {
      token = saved;
      loading = false;
    });
  }

  Future<void> _connected(String value) async {
    await storage.write(key: 'app_session', value: value);
    if (!mounted) return;
    setState(() => token = value);
  }

  Future<void> _logout() async {
    final current = token;
    if (current != null && current.isNotEmpty) {
      try {
        await http.post(
          Uri.parse('$apiBase/v1/auth/logout'),
          headers: {'Authorization': 'Bearer $current', 'Accept': 'application/json'},
        );
      } catch (_) {
        // Local logout must still complete if the server is unreachable.
      }
    }
    await storage.delete(key: 'app_session');
    if (!mounted) return;
    setState(() => token = null);
  }

  @override
  void dispose() {
    _linkSubscription?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (loading) {
      return const Scaffold(body: Center(child: CircularProgressIndicator()));
    }
    if (token == null || token!.isEmpty) {
      return LoginPage(onConnected: _connected);
    }
    return Dashboard(token: token!, onLogout: _logout);
  }
}

class LoginPage extends StatefulWidget {
  const LoginPage({required this.onConnected, super.key});
  final ValueChanged<String> onConnected;
  @override
  State<LoginPage> createState() => _LoginPageState();
}

class _LoginPageState extends State<LoginPage> {
  bool busy = false;
  String? error;

  Future<void> connect() async {
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final random = Random.secure();
      final verifierBytes = List<int>.generate(32, (_) => random.nextInt(256));
      final verifier = base64UrlEncode(verifierBytes).replaceAll('=', '');
      final challenge = base64UrlEncode(sha256.convert(utf8.encode(verifier)).bytes).replaceAll('=', '');
      await storage.write(key: 'pkce_verifier', value: verifier);
      final uri = Uri.parse('$apiBase/auth/google/start').replace(queryParameters: {'code_challenge': challenge});
      final opened = await launchUrl(uri, mode: LaunchMode.externalApplication);
      if (!opened) throw Exception('Could not open Google sign-in.');
    } catch (e) {
      if (mounted) setState(() => error = e.toString().replaceFirst('Exception: ', ''));
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        body: SafeArea(
          child: Center(
            child: SingleChildScrollView(
              padding: const EdgeInsets.all(24),
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 440),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Container(
                      width: 86,
                      height: 86,
                      decoration: BoxDecoration(
                        color: const Color(0xFFB8FF00).withOpacity(.12),
                        borderRadius: BorderRadius.circular(18),
                      ),
                      child: ClipRRect(borderRadius: BorderRadius.circular(18), child: Image.asset('assets/yapspawn_mascot.png', fit: BoxFit.cover)),
                    ),
                    const SizedBox(height: 25),
                    const Text('Syncral',
                        style: TextStyle(
                            fontSize: 13,
                            letterSpacing: 3,
                            fontWeight: FontWeight.w800,
                            color: const Color(0xFFB8FF00))),
                    const SizedBox(height: 8),
                    const Text('Your clipping command centre.',
                        style: TextStyle(fontSize: 27, fontWeight: FontWeight.w800)),
                    const SizedBox(height: 9),
                    const Text(
                      'Connect to your cloud server. Video acquisition and rendering stay off your phone.',
                      style: TextStyle(color: Colors.black54, height: 1.5),
                    ),
                    const SizedBox(height: 25),
                    const Text(
                      'Sign in with your authorised Google account. Your session stays securely on this device.',
                      style: TextStyle(color: Colors.white70, height: 1.5),
                    ),
                    if (error != null) ...[
                      const SizedBox(height: 10),
                      Text(error!, style: const TextStyle(color: const Color(0xFFFF765E))),
                    ],
                    const SizedBox(height: 14),
                    SizedBox(
                      width: double.infinity,
                      child: FilledButton(
                        onPressed: busy ? null : connect,
                        child: Padding(
                          padding: const EdgeInsets.all(13),
                          child: busy
                              ? const SizedBox(
                                  height: 18,
                                  width: 18,
                                  child: CircularProgressIndicator(strokeWidth: 2))
                              : const Row(mainAxisAlignment: MainAxisAlignment.center, children: [Icon(Icons.login), SizedBox(width: 9), Text('Continue with Google')]),
                        ),
                      ),
                    ),
                    const SizedBox(height: 12),
                  ],
                ),
              ),
            ),
          ),
        ),
      );
}

class Dashboard extends StatefulWidget {
  const Dashboard({required this.token, required this.onLogout, super.key});
  final String token;
  final VoidCallback onLogout;
  @override
  State<Dashboard> createState() => _DashboardState();
}

class _DashboardState extends State<Dashboard> {
  late final Api api = Api(widget.token);
  int tab = 0;
  bool loading = false;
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

  Future<void> queueVideo(String url, String creatorId) async {
    final platform = platformFromUrl(url);
    await api.request('/v1/jobs',
        method: 'POST',
        body: {
          'source_platform': platform,
          'source_url': url,
          if (creatorId.isNotEmpty) 'creator_id': creatorId,
        });
    await refresh();
  }

  String platformFromUrl(String value) {
    final host = Uri.tryParse(value)?.host.toLowerCase() ?? '';
    if (host.contains('youtube') || host.contains('youtu.be')) return 'youtube';
    if (host.contains('twitch')) return 'twitch';
    if (host.contains('kick')) return 'kick';
    if (host.contains('facebook') || host.contains('fb.watch')) return 'facebook';
    return 'unknown';
  }

  Future<void> addCreator(String name, String url) async {
    await api.request('/v1/creators/manual',
        method: 'POST', body: {'display_name': name, 'profile_url': url});
    await refresh();
  }

  Future<void> retry(String id) async {
    await api.request('/v1/jobs/$id/retry', method: 'POST');
    await refresh();
  }

  Future<void> toggleMonitoring(Map<String, dynamic> creator) async {
    final enabled = creator['monitor_enabled'] == true;
    await api.request(
      '/v1/creators/${creator['id']}/follow?record=${!enabled}',
      method: 'POST',
    );
    await refresh();
  }

  Future<void> expandDiscoveryPool() async {
    try {
      final result = await api.request('/v1/discovery/expand', method: 'POST');
      await refresh();
      if (!mounted) return;
      final added = result is Map ? result['added'] ?? 0 : 0;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Discovery checked the creator network and added $added new creators.')),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Creator discovery could not run: ${e.toString().replaceFirst('Exception: ', '')}')),
      );
    }
  }

  Future<void> searchCreators(String query) async {
    final results = await api.request(
      '/v1/discovery/search?q=${Uri.encodeQueryComponent(query)}',
      method: 'POST',
    ) as List<dynamic>;
    if (!mounted) return;
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      builder: (context) => SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(18),
          children: [
            const Text('Discovery results',
                style: TextStyle(fontSize: 20, fontWeight: FontWeight.bold)),
            for (final result in results)
              ListTile(
                title: Text(result['candidate']['display_name'] ?? 'Creator'),
                subtitle: Text(result['candidate']['profile_url'] ?? ''),
                trailing: result['already_added'] == true
                    ? const Chip(label: Text('Added'))
                    : IconButton(
                        icon: const Icon(Icons.person_add_alt_1),
                        onPressed: () async {
                          Navigator.pop(context);
                          await api.request('/v1/discovery/import',
                              method: 'POST',
                              body: Map<String, dynamic>.from(result['candidate']));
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
      builder: (context) => StatefulBuilder(
        builder: (context, setDialog) => AlertDialog(
          title: const Text('Queue a video'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(
                controller: url,
                decoration: const InputDecoration(
                    labelText: 'Video URL', hintText: 'Paste a video link'),
              ),
              const SizedBox(height: 12),
              DropdownButtonFormField<String>(
                value: creatorId,
                decoration: const InputDecoration(labelText: 'Creator (optional)'),
                items: [
                  const DropdownMenuItem(value: '', child: Text('No creator linked')),
                  ...creators.map((c) => DropdownMenuItem<String>(
                        value: c['id'],
                        child: Text(c['display_name'] ?? 'Creator'),
                      )),
                ],
                onChanged: (value) => setDialog(() => creatorId = value ?? ''),
              ),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
            FilledButton(
              onPressed: () async {
                try {
                  await queueVideo(url.text.trim(), creatorId);
                  if (context.mounted) Navigator.pop(context);
                } catch (e) {
                  if (context.mounted) {
                    ScaffoldMessenger.of(context).showSnackBar(
                      SnackBar(content: Text(e.toString())),
                    );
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
      builder: (context) => AlertDialog(
        title: const Text('Add creator'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(controller: name, decoration: const InputDecoration(labelText: 'Creator name')),
            const SizedBox(height: 10),
            TextField(controller: url, decoration: const InputDecoration(labelText: 'YouTube / Twitch / Kick URL')),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
          FilledButton(
            onPressed: () async {
              try {
                await addCreator(name.text.trim(), url.text.trim());
                if (context.mounted) Navigator.pop(context);
              } catch (e) {
                if (context.mounted) {
                  ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.toString())));
                }
              }
            },
            child: const Text('Save creator'),
          ),
        ],
      ),
    );
  }

  Widget stat(String label, String value, IconData icon) => Card(
        child: Padding(
          padding: const EdgeInsets.all(15),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Icon(icon, color: violet),
              const SizedBox(height: 12),
              Text(value, style: const TextStyle(fontSize: 25, fontWeight: FontWeight.w800)),
              Text(label, style: const TextStyle(color: Color(0xFF9A9DA8), fontSize: 12)),
            ],
          ),
        ),
      );

  Widget overviewPage() => ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Row(
            children: [
              const Expanded(
                child: Text('Your studio',
                    style: TextStyle(fontSize: 23, fontWeight: FontWeight.w800)),
              ),
              IconButton(onPressed: refresh, icon: const Icon(Icons.refresh)),
            ],
          ),
          if (error != null) _errorCard(error!),
          GridView.count(
            crossAxisCount: 2,
            shrinkWrap: true,
            physics: const NeverScrollableScrollPhysics(),
            childAspectRatio: 1.65,
            children: [
              stat('Creators', '${overview['creators'] ?? '—'}', Icons.people_alt_outlined),
              stat('Monitoring', '${overview['monitored_creators'] ?? '—'}', Icons.radar),
              stat('Queued', '${overview['queued'] ?? '—'}', Icons.queue),
              stat('Processing', '${overview['processing'] ?? '—'}', Icons.autorenew),
              stat('Completed', '${overview['completed'] ?? '—'}', Icons.check_circle_outline),
              stat('Failed', '${overview['failed'] ?? '—'}', Icons.error_outline),
            ],
          ),
          const SizedBox(height: 12),
          Card(
            child: ListTile(
              leading: Icon(
                workerStatus['online'] == true ? Icons.cloud_done : Icons.cloud_off,
                color: workerStatus['online'] == true ? violet : Colors.black45,
              ),
              title: Text(workerStatus['online'] == true ? 'Cloud worker online' : 'Cloud worker not detected'),
              subtitle: Text('${workerStatus['count'] ?? 0} worker instance(s) · Processing happens remotely'),
            ),
          ),
          const SizedBox(height: 12),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text('Cloud service readiness',
                      style: TextStyle(fontWeight: FontWeight.bold, fontSize: 16)),
                  const SizedBox(height: 12),
                  for (final entry in capabilities.entries)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 5),
                      child: Row(
                        children: [
                          Icon(entry.value == true ? Icons.check_circle : Icons.circle_outlined,
                              size: 17, color: entry.value == true ? violet : Colors.black38),
                          const SizedBox(width: 9),
                          Expanded(child: Text(entry.key.replaceAll('_', ' '))),
                          Text(entry.value == true ? 'Configured' : 'Unavailable',
                              style: const TextStyle(fontSize: 11, color: Colors.black54)),
                        ],
                      ),
                    ),
                  const SizedBox(height: 8),
                  const Text(
                    'Configuration indicators are not live provider tests. Video processing runs on the cloud worker.',
                    style: TextStyle(fontSize: 11, color: Colors.black54),
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 12),
          FilledButton.icon(
            onPressed: () => setState(() => tab = 2),
            icon: const Icon(Icons.explore_outlined),
            label: const Text('Discover creators'),
          ),
          const SizedBox(height: 8),
          OutlinedButton.icon(
            onPressed: () => setState(() => tab = 5),
            icon: const Icon(Icons.auto_awesome_outlined),
            label: const Text('Set up automatic discovery'),
          ),
        ],
      );

  Widget creatorsPage() => ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Row(
            children: [
              const Expanded(
                  child: Text('Creators',
                      style: TextStyle(fontSize: 23, fontWeight: FontWeight.w800))),
              IconButton(
                tooltip: 'Add a creator manually',
                onPressed: showAddCreatorDialog,
                icon: const Icon(Icons.person_add_alt_1),
              ),
            ],
          ),
          SizedBox(
            width: double.infinity,
            child: FilledButton.icon(
              onPressed: loading ? null : expandDiscoveryPool,
              icon: const Icon(Icons.auto_awesome),
              label: const Text('Discover creators automatically'),
            ),
          ),
          const SizedBox(height: 10),
          CreatorSearch(onSearch: searchCreators),
          const SizedBox(height: 10),
          if (creators.isEmpty)
            const Padding(
              padding: EdgeInsets.all(22),
              child: Text('No creators yet. Discover creators automatically, search by topic, or add one manually.'),
            ),
          for (final raw in creators)
            Card(
              child: ListTile(
                title: Text(raw['display_name'] ?? 'Creator',
                    style: const TextStyle(fontWeight: FontWeight.w700)),
                subtitle: Text('${raw['platform']} · ${raw['monitor_enabled'] == true ? 'Monitoring' : 'Paused'}'),
                trailing: IconButton(
                  tooltip: raw['monitor_enabled'] == true ? 'Pause monitoring' : 'Resume monitoring',
                  icon: Icon(
                    raw['monitor_enabled'] == true ? Icons.pause_circle_outline : Icons.play_circle_outline,
                    color: violet,
                  ),
                  onPressed: raw['monitor_supported'] == true || raw['monitor_enabled'] == true
                      ? () => toggleMonitoring(Map<String, dynamic>.from(raw))
                      : null,
                ),
              ),
            ),
        ],
      );

  Widget jobsPage() => ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Row(
            children: [
              const Expanded(
                  child: Text('Content library',
                      style: TextStyle(fontSize: 23, fontWeight: FontWeight.w800))),
              IconButton(onPressed: showQueueDialog, icon: const Icon(Icons.add)),
            ],
          ),
          if (jobs.isEmpty)
            const Padding(
              padding: EdgeInsets.all(22),
              child: Text('No clips yet. Discover creators to build your incoming feed. Adding a video link remains optional.'),
            ),
          for (final raw in jobs)
            Card(
              child: Padding(
                padding: const EdgeInsets.all(13),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(raw['metadata_json']?['title'] ?? raw['source_url'] ?? 'Video job',
                        maxLines: 2, overflow: TextOverflow.ellipsis,
                        style: const TextStyle(fontWeight: FontWeight.w700)),
                    const SizedBox(height: 7),
                    Row(
                      children: [
                        Chip(
                          label: Text((raw['status'] ?? 'unknown').toString().toUpperCase()),
                          backgroundColor: const Color(0xFF292335),
                          side: BorderSide.none,
                        ),
                        const Spacer(),
                        if (raw['status'] == 'failed')
                          TextButton.icon(
                            onPressed: () => retry(raw['id']),
                            icon: const Icon(Icons.refresh),
                            label: const Text('Retry'),
                          ),
                      ],
                    ),
                    if (raw['failure_reason'] != null)
                      Text(raw['failure_reason'],
                          style: const TextStyle(color: Colors.red, fontSize: 12)),
                    if (raw['status'] == 'completed')
                      SizedBox(
                        width: double.infinity,
                        child: OutlinedButton.icon(
                          onPressed: () => Navigator.push(
                            context,
                            MaterialPageRoute(
                              builder: (_) => ClipReviewScreen(
                                apiBase: apiBase,
                                token: widget.token,
                                job: Map<String, dynamic>.from(raw),
                              ),
                            ),
                          ),
                          icon: const Icon(Icons.play_circle_outline),
                          label: const Text('Review clip & publish'),
                        ),
                      ),
                  ],
                ),
              ),
            ),
        ],
      );

  Widget _errorCard(String message) => Card(
        color: const Color(0xFFFFF0F0),
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Text(message, style: const TextStyle(color: Color(0xFFFF765E))),
        ),
      );

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(
          title: const Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('Syncral', style: TextStyle(fontWeight: FontWeight.w900, letterSpacing: 2)),
              Text('CREATOR STUDIO',
                  style: TextStyle(fontSize: 10, color: Color(0xFF9A9DA8), letterSpacing: 1.4)),
            ],
          ),
          actions: [
            IconButton(onPressed: refresh, icon: const Icon(Icons.sync)),
            IconButton(onPressed: widget.onLogout, icon: const Icon(Icons.lock_outline)),
          ],
        ),
        body: loading && overview.isEmpty
            ? const Center(child: CircularProgressIndicator(color: Color(0xFFB8FF00)))
            : IndexedStack(
                index: tab,
                children: [
                  overviewPage(),
                  AnalyticsPage(jobs: jobs, creators: creators),
                  creatorsPage(),
                  jobsPage(),
                  PublishingPage(
                    jobs: jobs,
                    onReview: (job) => Navigator.push(context, MaterialPageRoute(
                      builder: (_) => ClipReviewScreen(apiBase: apiBase, token: widget.token, job: job),
                    )),
                  ),
                  AutonomyPage(apiBase: apiBase, token: widget.token),
                ],
              ),
        bottomNavigationBar: NavigationBar(
          backgroundColor: const Color(0xFF17191F),
          indicatorColor: const Color(0xFFB8FF00).withOpacity(.16),
          selectedIndex: tab,
          onDestinationSelected: (value) => setState(() => tab = value),
          destinations: const [
            NavigationDestination(icon: Icon(Icons.home_outlined), selectedIcon: Icon(Icons.home_rounded), label: 'Home'),
            NavigationDestination(icon: Icon(Icons.query_stats_outlined), selectedIcon: Icon(Icons.query_stats_rounded), label: 'Analytics'),
            NavigationDestination(icon: Icon(Icons.people_outline), selectedIcon: Icon(Icons.people_rounded), label: 'Creators'),
            NavigationDestination(icon: Icon(Icons.video_library_outlined), selectedIcon: Icon(Icons.video_library_rounded), label: 'Content'),
            NavigationDestination(icon: Icon(Icons.send_outlined), selectedIcon: Icon(Icons.send_rounded), label: 'Publish'),
            NavigationDestination(icon: Icon(Icons.smart_toy_outlined), selectedIcon: Icon(Icons.smart_toy_rounded), label: 'Autonomy'),
          ],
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
  Widget build(BuildContext context) => Row(
        children: [
          Expanded(
            child: TextField(
              controller: controller,
              decoration: const InputDecoration(
                hintText: 'Discover creators',
                prefixIcon: Icon(Icons.search),
                isDense: true,
              ),
              onSubmitted: (value) {
                if (value.trim().length >= 2) widget.onSearch(value.trim());
              },
            ),
          ),
          const SizedBox(width: 8),
          FilledButton(
            onPressed: () {
              if (controller.text.trim().length >= 2) {
                widget.onSearch(controller.text.trim());
              }
            },
            child: const Text('Find'),
          ),
        ],
      );
}
