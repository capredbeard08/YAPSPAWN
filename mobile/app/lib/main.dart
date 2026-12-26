import 'dart:async';
import 'dart:convert';
import 'package:app_links/app_links.dart';
import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;
import 'package:google_sign_in/google_sign_in.dart';
import 'app_events.dart';
import 'dashboard.dart';
import 'studio_theme.dart';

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
      backgroundColor: studioBg,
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
                      color: studioInk,
                      fontSize: 30,
                      fontWeight: FontWeight.w900,
                      letterSpacing: 3.2,
                      shadows: [
                        Shadow(color: studioCoral, blurRadius: 14, offset: Offset(0, 3)),
                      ],
                    ),
                  ),
                  const SizedBox(height: 7),
                  const Text(
                    'CLIPS WORTH LOSING BRAIN CELLS OVER',
                    textAlign: TextAlign.center,
                    style: TextStyle(color: studioMuted, fontSize: 9, letterSpacing: 1.5),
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
            seedColor: studioCoral,
            brightness: Brightness.light,
            surface: studioPanel,
          ).copyWith(
            primary: studioCoral,
            onPrimary: Colors.black,
            secondary: studioCoral,
            surface: studioPanel,
            onSurface: studioInk,
            error: studioDanger,
          ),
          scaffoldBackgroundColor: studioBg,
          canvasColor: studioPanel,
          dividerColor: studioBorder,
          appBarTheme: const AppBarTheme(
            backgroundColor: studioBg,
            surfaceTintColor: Colors.transparent,
            foregroundColor: studioInk,
            elevation: 0,
            centerTitle: false,
          ),
          cardTheme: CardThemeData(
            color: studioPanel,
            surfaceTintColor: Colors.transparent,
            elevation: 0,
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(22),
              side: const BorderSide(color: studioBorder),
            ),
          ),
          dialogTheme: const DialogThemeData(backgroundColor: studioPanel, surfaceTintColor: Colors.transparent),
          listTileTheme: const ListTileThemeData(textColor: studioInk, iconColor: studioInk),
          filledButtonTheme: FilledButtonThemeData(
            style: FilledButton.styleFrom(
              backgroundColor: studioCoral,
              foregroundColor: Colors.black,
              textStyle: const TextStyle(fontWeight: FontWeight.w800),
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
            ),
          ),
          outlinedButtonTheme: OutlinedButtonThemeData(
            style: OutlinedButton.styleFrom(
              foregroundColor: studioInk,
              side: const BorderSide(color: studioBorder),
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
            ),
          ),
          textButtonTheme: TextButtonThemeData(style: TextButton.styleFrom(foregroundColor: studioCoral)),
          inputDecorationTheme: InputDecorationTheme(
            filled: true,
            fillColor: studioPanel,
            labelStyle: const TextStyle(color: studioMuted),
            helperStyle: const TextStyle(color: studioMuted),
            hintStyle: const TextStyle(color: studioMuted),
            border: OutlineInputBorder(
              borderRadius: BorderRadius.circular(14),
              borderSide: const BorderSide(color: studioBorder),
            ),
            enabledBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(14),
              borderSide: const BorderSide(color: studioBorder),
            ),
            focusedBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(14),
              borderSide: const BorderSide(color: studioCoral, width: 1.6),
            ),
          ),
          textTheme: ThemeData.light().textTheme.apply(bodyColor: studioInk, displayColor: studioInk),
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
                        color: studioCoralSoft,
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
                            color: studioCoral)),
                    const SizedBox(height: 8),
                    const Text('Your clipping command centre.',
                        style: TextStyle(fontSize: 27, fontWeight: FontWeight.w800)),
                    const SizedBox(height: 9),
                    const Text(
                      'Connect to your cloud server. Video acquisition and rendering stay off your phone.',
                      style: TextStyle(color: studioMuted, height: 1.5),
                    ),
                    const SizedBox(height: 25),
                    const Text(
                      'Sign in with your authorised Google account. Your session stays securely on this device.',
                      style: TextStyle(color: studioMuted, height: 1.5),
                    ),
                    if (error != null) ...[
                      const SizedBox(height: 10),
                      Text(error!, style: const TextStyle(color: const Color(0xFFB3261E))),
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
