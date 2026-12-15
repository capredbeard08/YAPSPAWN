import 'dart:async';
import 'dart:convert';
import 'package:app_links/app_links.dart';
import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;
import 'package:google_sign_in/google_sign_in.dart';
import 'clip_review.dart';
import 'engine2_page.dart';
import 'studio_pages.dart';
import 'app_events.dart';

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

Future<http.Response> _getWithWakeRetry(
  Uri uri, {
  Map<String, String>? headers,
}) async {
  http.Response? lastResponse;
  for (var attempt = 0; attempt < 4; attempt++) {
    try {
      final response = await http
          .get(uri, headers: headers)
          .timeout(Duration(seconds: attempt == 0 ? 8 : 18));
      lastResponse = response;
      if ((response.statusCode < 500 && response.statusCode != 429) || attempt == 3) {
        return response;
      }
    } catch (_) {
      // Render's free instance may be waking, or DNS may briefly fail.
    }
    if (attempt < 3) {
      await Future<void>.delayed(Duration(seconds: 2 + attempt * 3));
    }
  }
  if (lastResponse != null) return lastResponse;
  throw Exception(
    'Syncral is still waking up or temporarily unreachable. The app retried automatically; please try again shortly.',
  );
}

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
        response = await http
            .post(uri, headers: headers, body: body == null ? null : jsonEncode(body))
            .timeout(const Duration(seconds: 120));
        break;
      default:
        response = await _getWithWakeRetry(uri, headers: headers);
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
    _linkSubscription = _appLinks.uriLinkStream.listen(_handleAppLink);
    final initialLink = await _appLinks.getInitialLink();
    if (initialLink != null) _handleAppLink(initialLink);
  }

  void _handleAppLink(Uri link) {
    if (link.scheme != 'syncral' || link.host != 'auth') return;
    if (link.queryParameters['youtube_connected'] == '1') {
      youtubeConnectionEvents.value++;
    } else if (link.queryParameters['error'] != null && mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('YouTube connection failed: ${link.queryParameters['error']}')),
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
    try { await GoogleSignIn.instance.signOut(); } catch (_) {}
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
  Future<void>? _googleInitialization;

  Future<void> connect() async {
    setState(() {
      busy = true;
      error = null;
    });
    try {
      // The web OAuth client ID is public configuration. Fetch it at runtime
      // so no client identifier or secret is baked into the APK.
      final configResponse = await _getWithWakeRetry(
        Uri.parse('$apiBase/auth/google/config'),
        headers: const {'Accept': 'application/json'},
      );
      if (configResponse.statusCode != 200) {
        throw Exception('Syncral could not reach its sign-in service. Please try again.');
      }
      final config = jsonDecode(configResponse.body);
      final serverClientId = config is Map ? config['server_client_id'] : null;
      if (serverClientId is! String || !serverClientId.endsWith('.apps.googleusercontent.com')) {
        throw Exception('Google sign-in is not configured on the server.');
      }

      final google = GoogleSignIn.instance;
      _googleInitialization ??= google.initialize(serverClientId: serverClientId);
      await _googleInitialization;
      final account = await google.authenticate();
      final idToken = account.authentication.idToken;
      if (idToken == null || idToken.isEmpty) {
        throw Exception('Google did not return a verified identity token. Please try again.');
      }

      final response = await http.post(
        Uri.parse('$apiBase/auth/google/native-exchange'),
        headers: const {'Accept': 'application/json', 'Content-Type': 'application/json'},
        body: jsonEncode({'id_token': idToken}),
      ).timeout(const Duration(seconds: 25));
      final data = jsonDecode(response.body);
      if (response.statusCode < 200 || response.statusCode >= 300 ||
          data is! Map || data['access_token'] is! String) {
        throw Exception(data is Map
            ? (data['detail'] ?? 'Google sign-in could not be completed.')
            : 'Google sign-in could not be completed.');
      }
      widget.onConnected(data['access_token'] as String);
    } on GoogleSignInException catch (e) {
      if (mounted) {
        final cancelled = e.code == GoogleSignInExceptionCode.canceled;
        setState(() => error = cancelled
            ? 'Sign-in was cancelled.'
            : 'Google sign-in could not be completed (' + e.code.name + ').');
      }
    } catch (e) {
      if (mounted) {
        setState(() => error = e.toString().replaceFirst('Exception: ', ''));
      }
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
  bool discovering = false;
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
    if (discovering) return;
    setState(() => discovering = true);
    final messenger = ScaffoldMessenger.of(context);
    messenger.clearSnackBars();
    messenger.showSnackBar(
      const SnackBar(
        duration: Duration(minutes: 2),
        content: Text('Scanning YouTube creator categories. This can take a little while…'),
      ),
    );
    try {
      final result = await api
          .request('/v1/discovery/expand', method: 'POST')
          .timeout(const Duration(seconds: 120));
      await refresh();
      if (!mounted) return;
      final added = result is Map ? result['added'] ?? 0 : 0;
      messenger.clearSnackBars();
      messenger.showSnackBar(
        SnackBar(content: Text('Discovery finished. Added $added new creators.')),
      );
    } catch (e) {
      if (!mounted) return;
      messenger.clearSnackBars();
      messenger.showSnackBar(
        SnackBar(content: Text('Creator discovery failed: ${e.toString().replaceFirst('Exception: ', '')}')),
      );
    } finally {
      if (mounted) setState(() => discovering = false);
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
        padding: const EdgeInsets.fromLTRB(18, 12, 18, 26),
        children: [
          Row(
            children: [
              const Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('Your studio', style: TextStyle(fontSize: 27, fontWeight: FontWeight.w900)),
                    SizedBox(height: 4),
                    Text('Your channels. Your timing. Your call.',
                        style: TextStyle(color: Color(0xFF9A9DA8), fontSize: 12)),
                  ],
                ),
              ),
              IconButton(onPressed: refresh, icon: const Icon(Icons.refresh_rounded)),
            ],
          ),
          if (error != null) _errorCard(error!),
          const SizedBox(height: 12),
          Container(
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(
              color: const Color(0xFF17191F),
              borderRadius: BorderRadius.circular(18),
              border: Border.all(color: const Color(0xFF292B33)),
            ),
            child: Row(
              children: [
                Container(
                  width: 42, height: 42,
                  decoration: BoxDecoration(
                    color: const Color(0xFFB8FF00).withOpacity(.12),
                    borderRadius: BorderRadius.circular(13),
                  ),
                  child: const Icon(Icons.cloud_done_rounded, color: Color(0xFFB8FF00)),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    const Text('WORKSPACE STATUS',
                        style: TextStyle(fontSize: 9, letterSpacing: 1.2, color: Color(0xFF9A9DA8), fontWeight: FontWeight.w800)),
                    const SizedBox(height: 4),
                    Text(workerStatus['online'] == true ? 'Cloud worker online' : 'Cloud worker not detected',
                        style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 14)),
                    Text('${workerStatus['count'] ?? 0} worker instance(s) · Remote processing',
                        style: const TextStyle(color: Color(0xFF9A9DA8), fontSize: 11)),
                  ]),
                ),
                Icon(Icons.circle, size: 9,
                    color: workerStatus['online'] == true ? const Color(0xFFB8FF00) : const Color(0xFFFF765E)),
              ],
            ),
          ),
          const SizedBox(height: 16),
          GridView.count(
            crossAxisCount: 2,
            shrinkWrap: true,
            physics: const NeverScrollableScrollPhysics(),
            crossAxisSpacing: 10,
            mainAxisSpacing: 10,
            childAspectRatio: 1.72,
            children: [
              stat('Creators tracked', '${overview['creators'] ?? '—'}', Icons.groups_rounded),
              stat('Monitoring', '${overview['monitored_creators'] ?? '—'}', Icons.radar_rounded),
              stat('Queued clips', '${overview['queued'] ?? '—'}', Icons.queue_rounded),
              stat('Processing', '${overview['processing'] ?? '—'}', Icons.autorenew_rounded),
              stat('Completed', '${overview['completed'] ?? '—'}', Icons.check_circle_outline_rounded),
              stat('Failed', '${overview['failed'] ?? '—'}', Icons.error_outline_rounded),
            ],
          ),
          const SizedBox(height: 20),
          Row(
            children: [
              const Expanded(child: Text('Discover beyond gaming',
                  style: TextStyle(fontSize: 18, fontWeight: FontWeight.w900))),
              TextButton(onPressed: () => setState(() => tab = 2),
                  child: const Text('All creators')),
            ],
          ),
          const Text('Search YouTube creators across the categories you actually watch.',
              style: TextStyle(color: Color(0xFF9A9DA8), fontSize: 12)),
          const SizedBox(height: 12),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              for (final category in const [
                'Comedy', 'Podcasts', 'Reactions', 'Lifestyle',
                'Sports', 'Music', 'Interviews', 'Gaming',
                'Food', 'Pop culture', 'News & commentary', 'Education',
              ])
                ActionChip(
                  label: Text(category),
                  backgroundColor: const Color(0xFF17191F),
                  side: const BorderSide(color: Color(0xFF292B33)),
                  labelStyle: const TextStyle(color: Colors.white, fontSize: 11, fontWeight: FontWeight.w600),
                  onPressed: () => searchCreators('$category creators'),
                ),
            ],
          ),
          const SizedBox(height: 20),
          Container(
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(
              color: const Color(0xFF17191F),
              borderRadius: BorderRadius.circular(18),
              border: Border.all(color: const Color(0xFF292B33)),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text('Automatic discovery', style: TextStyle(fontSize: 17, fontWeight: FontWeight.w900)),
                const SizedBox(height: 4),
                const Text('Build your incoming feed from creators. Pasting a video link is optional.',
                    style: TextStyle(color: Color(0xFF9A9DA8), fontSize: 12)),
                const SizedBox(height: 12),
                SizedBox(
                  width: double.infinity,
                  child: FilledButton.icon(
                    onPressed: () => setState(() => tab = 2),
                    icon: const Icon(Icons.explore_rounded),
                    label: const Text('Explore creators'),
                    style: FilledButton.styleFrom(
                      backgroundColor: const Color(0xFFB8FF00),
                      foregroundColor: const Color(0xFF08090B),
                      padding: const EdgeInsets.symmetric(vertical: 14),
                    ),
                  ),
                ),
                const SizedBox(height: 8),
                SizedBox(
                  width: double.infinity,
                  child: OutlinedButton.icon(
                    onPressed: () => setState(() => tab = 5),
                    icon: const Icon(Icons.auto_awesome_rounded),
                    label: const Text('Configure automatic monitoring'),
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 16),
          Container(
            padding: const EdgeInsets.all(15),
            decoration: BoxDecoration(
              color: const Color(0xFF17191F),
              borderRadius: BorderRadius.circular(16),
              border: Border.all(color: const Color(0xFF292B33)),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text('Service readiness', style: TextStyle(fontWeight: FontWeight.w800)),
                const SizedBox(height: 10),
                for (final entry in capabilities.entries)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 4),
                    child: Row(children: [
                      Icon(entry.value == true ? Icons.check_circle : Icons.radio_button_unchecked,
                          size: 15, color: entry.value == true ? const Color(0xFFB8FF00) : const Color(0xFF777B86)),
                      const SizedBox(width: 8),
                      Expanded(child: Text(entry.key.replaceAll('_', ' '),
                          style: const TextStyle(fontSize: 11, color: Color(0xFFCFD1D7)))),
                      Text(entry.value == true ? 'Ready' : 'Not configured',
                          style: const TextStyle(fontSize: 10, color: Color(0xFF9A9DA8))),
                    ]),
                  ),
                const SizedBox(height: 5),
                const Text('Configuration indicators are not live provider tests.',
                    style: TextStyle(fontSize: 10, color: Color(0xFF777B86))),
              ],
            ),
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
              onPressed: discovering ? null : expandDiscoveryPool,
              icon: discovering
                  ? const SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Icon(Icons.auto_awesome_rounded),
              label: Text(discovering ? 'Scanning creator network…' : 'Expand creator discovery'),
            ),
          ),
          const SizedBox(height: 10),
          CreatorSearch(onSearch: searchCreators),
          const SizedBox(height: 10),
          if (creators.isEmpty)
            const Padding(
              padding: EdgeInsets.all(22),
              child: Text('No creators yet. Expand discovery, search by topic, or add one manually.'),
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
              Tooltip(
                message: 'Optional: add a video link manually',
                child: TextButton.icon(
                  onPressed: showQueueDialog,
                  icon: const Icon(Icons.link_rounded, size: 18),
                  label: const Text('Add manually'),
                ),
              ),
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
                  Engine2Page(apiBase: apiBase, token: widget.token),
                ],
              ),
        bottomNavigationBar: NavigationBar(
          backgroundColor: const Color(0xFF17191F),
          indicatorColor: const Color(0xFFB8FF00).withOpacity(.16),
          selectedIndex: tab,
          onDestinationSelected: (value) => setState(() => tab = value),
          labelBehavior: NavigationDestinationLabelBehavior.onlyShowSelected,
          destinations: const [
            NavigationDestination(icon: Icon(Icons.home_outlined), selectedIcon: Icon(Icons.home_rounded), label: 'Home'),
            NavigationDestination(icon: Icon(Icons.query_stats_outlined), selectedIcon: Icon(Icons.query_stats_rounded), label: 'Analytics'),
            NavigationDestination(icon: Icon(Icons.people_outline), selectedIcon: Icon(Icons.people_rounded), label: 'Creators'),
            NavigationDestination(icon: Icon(Icons.video_library_outlined), selectedIcon: Icon(Icons.video_library_rounded), label: 'Content'),
            NavigationDestination(icon: Icon(Icons.send_outlined), selectedIcon: Icon(Icons.send_rounded), label: 'Publish'),
            NavigationDestination(icon: Icon(Icons.smart_toy_outlined), selectedIcon: Icon(Icons.smart_toy_rounded), label: 'Autonomy'),
            NavigationDestination(icon: Icon(Icons.public_outlined), selectedIcon: Icon(Icons.public_rounded), label: 'Engine 2'),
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
                hintText: 'Search comedy, podcasts, sports, music…',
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
