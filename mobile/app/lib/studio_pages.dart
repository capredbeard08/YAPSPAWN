import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:http/http.dart' as http;
import 'package:url_launcher/url_launcher.dart';
import 'app_events.dart';

const studioLime = Color(0xFFB8FF00);
const studioPurple = Color(0xFF8B35FF);
const studioPanel = Color(0xFF17191F);
const studioMuted = Color(0xFF9A9DA8);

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
      // Retry transient DNS failures and Render free-instance cold starts.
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



class AnalyticsPage extends StatefulWidget {
  const AnalyticsPage({required this.jobs, required this.creators, super.key});
  final List<dynamic> jobs;
  final List<dynamic> creators;
  @override
  State<AnalyticsPage> createState() => _AnalyticsPageState();
}

class _AnalyticsPageState extends State<AnalyticsPage> {
  int range = 30;
  DateTime? dateOf(dynamic value) => value is String ? DateTime.tryParse(value) : null;
  List<dynamic> get filtered {
    final cutoff = DateTime.now().subtract(Duration(days: range));
    return widget.jobs.where((j) { final d = dateOf(j['created_at']); return d != null && d.isAfter(cutoff); }).toList();
  }

  @override
  Widget build(BuildContext context) {
    final jobs = filtered;
    final completed = jobs.where((j) => j['status'] == 'completed').length;
    final failed = jobs.where((j) => j['status'] == 'failed').length;
    final success = jobs.isEmpty ? 0 : (completed * 100 / jobs.length).round();
    final platforms = <String, int>{};
    for (final job in jobs) {
      final p = (job['source_platform'] ?? 'other').toString().toUpperCase();
      platforms[p] = (platforms[p] ?? 0) + 1;
    }
    final days = List<int>.filled(7, 0);
    final now = DateTime.now();
    for (final job in jobs) {
      final d = dateOf(job['created_at']);
      if (d == null) continue;
      final age = now.difference(d).inDays;
      if (age >= 0 && age < 7) days[6 - age]++;
    }
    final maxDay = days.fold<int>(1, (a, b) => a > b ? a : b);
    return ListView(padding: const EdgeInsets.fromLTRB(18, 12, 18, 30), children: [
      Row(children: [
        const Expanded(child: Text('Analytics', style: TextStyle(fontSize: 28, fontWeight: FontWeight.w900))),
        Container(padding: const EdgeInsets.symmetric(horizontal: 12), decoration: BoxDecoration(color: studioPanel, borderRadius: BorderRadius.circular(12)),
          child: DropdownButtonHideUnderline(child: DropdownButton<int>(
            value: range, dropdownColor: studioPanel, style: const TextStyle(color: Colors.white),
            items: const [7, 30, 90].map((v) => DropdownMenuItem(value: v, child: Text('$v days'))).toList(),
            onChanged: (v) => setState(() => range = v ?? 30),
          )),
        ),
      ]),
      const SizedBox(height: 6),
      const Text('Your clipping operation, measured from real job activity.', style: TextStyle(color: studioMuted)),
      const SizedBox(height: 20),
      GridView.count(crossAxisCount: 2, shrinkWrap: true, physics: const NeverScrollableScrollPhysics(), crossAxisSpacing: 10, mainAxisSpacing: 10, childAspectRatio: 1.55,
        children: [
          _metric('CLIPS CREATED', completed.toString(), Icons.movie_creation_outlined, studioLime),
          _metric('SUCCESS RATE', '$success%', Icons.task_alt, studioPurple),
          _metric('INCOMING JOBS', jobs.length.toString(), Icons.input_rounded, Colors.white),
          _metric('FAILED JOBS', failed.toString(), Icons.error_outline, const Color(0xFFFF765E)),
        ],
      ),
      const SizedBox(height: 18),
      _panel(
        title: 'Processing activity',
        subtitle: 'Jobs created over the last seven days',
        child: SizedBox(
          height: 150,
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: List.generate(7, (i) {
              return Expanded(
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 5),
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.end,
                    children: [
                      Text(days[i].toString(),
                          style: const TextStyle(color: studioMuted, fontSize: 11)),
                      const SizedBox(height: 7),
                      AnimatedContainer(
                        duration: const Duration(milliseconds: 250),
                        height: 90 * days[i] / maxDay + 4,
                        decoration: BoxDecoration(
                          color: i == 6 ? studioLime : studioPurple.withOpacity(.8),
                          borderRadius: BorderRadius.circular(7),
                        ),
                      ),
                      const SizedBox(height: 8),
                      Text(
                        ['-6d', '-5d', '-4d', '-3d', '-2d', '-1d', 'Today'][i],
                        style: const TextStyle(color: studioMuted, fontSize: 9),
                      ),
                    ],
                  ),
                ),
              );
            }),
          ),
        ),
      ),
      const SizedBox(height: 14),
      _panel(title: 'Source platforms', subtitle: 'Where queued videos came from',
        child: platforms.isEmpty ? _empty('No source activity in this period yet.') : Column(children: platforms.entries.map((e) => Padding(
          padding: const EdgeInsets.symmetric(vertical: 7), child: Row(children: [
            Expanded(child: Text(e.key, style: const TextStyle(fontWeight: FontWeight.w700))),
            Text(e.value.toString(), style: const TextStyle(color: studioLime, fontWeight: FontWeight.w800)),
          ]),
        )).toList())),
      const SizedBox(height: 14),
      _panel(title: 'Creator network', subtitle: 'Current creator monitoring',
        child: Row(children: [
          Expanded(child: _miniMetric('Tracked creators', widget.creators.length.toString())),
          Expanded(child: _miniMetric('Monitoring', widget.creators.where((c) => c['monitor_enabled'] == true).length.toString())),
        ])),
      const SizedBox(height: 14),
      Container(padding: const EdgeInsets.all(15), decoration: BoxDecoration(color: const Color(0xFF25202F), borderRadius: BorderRadius.circular(16), border: Border.all(color: studioPurple.withOpacity(.5))),
        child: const Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [Icon(Icons.insights_rounded, color: studioLime), SizedBox(width: 9), Text('Platform audience insights', style: TextStyle(fontWeight: FontWeight.w800))]),
          SizedBox(height: 8),
          Text('Views, watch time, retention, likes, comments, shares and follower growth will appear when official platform analytics access is connected. These figures are not available from the current clipping backend, so they are deliberately not estimated.', style: TextStyle(color: studioMuted, height: 1.45, fontSize: 12)),
        ]),
      ),
    ]);
  }

  Widget _metric(String label, String value, IconData icon, Color accent) => Container(
    padding: const EdgeInsets.all(14), decoration: BoxDecoration(color: studioPanel, borderRadius: BorderRadius.circular(17), border: Border.all(color: Colors.white.withOpacity(.06))),
    child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisAlignment: MainAxisAlignment.spaceBetween, children: [
      Icon(icon, color: accent, size: 21), Text(value, style: const TextStyle(fontSize: 27, fontWeight: FontWeight.w900)),
      Text(label, style: const TextStyle(color: studioMuted, fontSize: 9, letterSpacing: 1, fontWeight: FontWeight.w800)),
    ]),
  );
  Widget _panel({required String title, required String subtitle, required Widget child}) => Container(
    padding: const EdgeInsets.all(16), decoration: BoxDecoration(color: studioPanel, borderRadius: BorderRadius.circular(18), border: Border.all(color: Colors.white.withOpacity(.06))),
    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text(title, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w900)), const SizedBox(height: 3),
      Text(subtitle, style: const TextStyle(color: studioMuted, fontSize: 11)), const SizedBox(height: 16), child,
    ]),
  );
  Widget _miniMetric(String label, String value) => Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
    Text(value, style: const TextStyle(fontSize: 25, fontWeight: FontWeight.w900, color: studioLime)),
    Text(label, style: const TextStyle(color: studioMuted, fontSize: 11)),
  ]);
  Widget _empty(String text) => Padding(padding: const EdgeInsets.symmetric(vertical: 12), child: Text(text, style: const TextStyle(color: studioMuted)));
}

class PublishingPage extends StatelessWidget {
  const PublishingPage({required this.jobs, required this.onReview, super.key});
  final List<dynamic> jobs;
  final ValueChanged<Map<String, dynamic>> onReview;
  @override
  Widget build(BuildContext context) {
    final ready = jobs.where((j) => j['status'] == 'completed').toList();
    return ListView(padding: const EdgeInsets.all(18), children: [
      const Text('Publishing', style: TextStyle(fontSize: 28, fontWeight: FontWeight.w900)),
      const SizedBox(height: 5),
      const Text('Review completed clips and send them to connected channels.', style: TextStyle(color: studioMuted)),
      const SizedBox(height: 18),
      Container(padding: const EdgeInsets.all(16), decoration: BoxDecoration(color: studioPanel, borderRadius: BorderRadius.circular(17)),
        child: Row(children: [
          const Icon(Icons.calendar_month_rounded, color: studioLime, size: 28), const SizedBox(width: 12),
          Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            const Text('Publishing workflow', style: TextStyle(fontWeight: FontWeight.w800)),
            Text(ready.length.toString() + ' completed clips ready for review', style: const TextStyle(color: studioMuted, fontSize: 12)),
          ])),
        ]),
      ),
      const SizedBox(height: 14),
      if (ready.isEmpty) const Padding(padding: EdgeInsets.all(20), child: Text('Completed clips will appear here when processing finishes.', style: TextStyle(color: studioMuted))),
      for (final raw in ready) Container(margin: const EdgeInsets.only(bottom: 10), padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(color: studioPanel, borderRadius: BorderRadius.circular(15)),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(raw['metadata_json']?['title'] ?? raw['source_url'] ?? 'Completed clip', maxLines: 2, overflow: TextOverflow.ellipsis, style: const TextStyle(fontWeight: FontWeight.w800)),
          const SizedBox(height: 10),
          Row(children: [
            const Icon(Icons.check_circle, color: studioLime, size: 17), const SizedBox(width: 6),
            const Text('Ready to publish', style: TextStyle(color: studioMuted, fontSize: 11)), const Spacer(),
            FilledButton(style: FilledButton.styleFrom(backgroundColor: studioLime, foregroundColor: Colors.black),
              onPressed: () => onReview(Map<String, dynamic>.from(raw)), child: const Text('Review & publish')),
          ]),
        ]),
      ),
    ]);
  }
}


class AutonomyPage extends StatefulWidget {
  const AutonomyPage({required this.apiBase, required this.token, super.key});
  final String apiBase;
  final String token;
  @override
  State<AutonomyPage> createState() => _AutonomyPageState();
}

class _AutonomyPageState extends State<AutonomyPage> {
  Map<String, dynamic> status = {};
  List<Map<String, dynamic>> channels = [];
  String? selectedChannel, error;
  bool loading = false, confirming = false;
  List<String> scheduleTimes = [];
  final TextEditingController timeController = TextEditingController();

  Map<String, String> get headers => {'Accept':'application/json','Authorization':'Bearer ${widget.token}'};

  Future<dynamic> request(String path, {Map<String,dynamic>? body}) async {
    final uri=Uri.parse('${widget.apiBase}$path');
    final response=body==null
      ? await _getWithWakeRetry(uri,headers:headers)
      : await http.post(uri,headers:{...headers,'Content-Type':'application/json'},body:jsonEncode(body));
    final data=response.body.isEmpty?{}:jsonDecode(response.body);
    if(response.statusCode<200||response.statusCode>=300) {
      throw Exception(data is Map ? data['detail'] ?? 'HTTP ${response.statusCode}' : 'HTTP ${response.statusCode}');
    }
    return data;
  }

  @override
  void initState(){
    super.initState();
    youtubeConnectionEvents.addListener(_onYoutubeConnection);
    refresh();
  }

  void _onYoutubeConnection() => refresh();

  Future<void> refresh() async {
    setState(()=>loading=true);
    try {
      final values=await Future.wait([request('/v1/autonomy/status'),request('/v1/youtube/connections')]);
      final next=List<Map<String,dynamic>>.from((values[1] as List).map((e)=>Map<String,dynamic>.from(e)));
      if(!mounted)return;
      setState((){
        status=Map<String,dynamic>.from(values[0] as Map);
        scheduleTimes=List<String>.from(status['schedule_slots'] ?? []);
        channels=next;
        if(selectedChannel==null && next.isNotEmpty) selectedChannel=next.first['channel_id']?.toString();
        if(!next.any((c)=>c['channel_id']==selectedChannel)) selectedChannel=next.isEmpty?null:next.first['channel_id']?.toString();
        error=null;
      });
    } catch(e){if(mounted)setState(()=>error=e.toString());}
    finally{if(mounted)setState(()=>loading=false);}
  }

  Future<void> connectChannel() async {
    try {
      final data=await request('/v1/youtube/connect');
      final uri=Uri.parse(data['authorization_url'].toString());
      // Prefer an Android Custom Tab so the YouTube consent screen feels
      // attached to Syncral while still using Google's supported browser OAuth.
      var opened = await launchUrl(uri, mode: LaunchMode.inAppBrowserView);
      if (!opened) {
        opened = await launchUrl(uri, mode: LaunchMode.externalApplication);
      }
      if (!opened) throw Exception('Could not open Google authorisation.');
      if (mounted) setState(() => error = 'Complete Google authorisation. Syncral will return and refresh when you finish.');
    } catch(e){if(mounted)setState(()=>error=e.toString());}
  }

  Future<void> activateAutonomy() async {
    if(selectedChannel==null||!confirming)return;
    setState(()=>loading=true);
    try {
      await request('/v1/autonomy/activate',body:{'confirm_activation':true,'channel_id':selectedChannel});
      if(mounted)setState(()=>confirming=false);
      await refresh();
    } catch(e){if(mounted)setState(()=>error=e.toString());}
    finally{if(mounted)setState(()=>loading=false);}
  }

  Future<void> pause(bool paused) async {
    try {await request('/v1/autonomy/pause',body:{'paused':paused}); await refresh();}
    catch(e){if(mounted)setState(()=>error=e.toString());}
  }

  Future<void> saveSchedule() async {
    try {
      await request('/v1/autonomy/schedule',body:{'schedule_slots':scheduleTimes});
      if(mounted)setState(()=>error=null);
      await refresh();
    } catch(e){if(mounted)setState(()=>error=e.toString());}
  }

  void addScheduleTime() {
    final value=timeController.text.trim();
    final parts=value.split(':');
    final valid=parts.length==2 && parts[0].length==2 && parts[1].length==2 &&
      int.tryParse(parts[0])!=null && int.tryParse(parts[1])!=null &&
      int.parse(parts[0])>=0 && int.parse(parts[0])<=23 &&
      int.parse(parts[1])>=0 && int.parse(parts[1])<=59;
    if(!valid) {setState(()=>error='Enter a valid 24-hour time, such as 08:30');return;}
    if(scheduleTimes.contains(value)) {setState(()=>error='That publishing time is already on your schedule');return;}
    setState((){scheduleTimes=[...scheduleTimes,value]..sort();timeController.clear();error=null;});
  }

  @override
  void dispose() {
    youtubeConnectionEvents.removeListener(_onYoutubeConnection);
    timeController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final active=status['active']==true;
    final activated=status['activated']==true;
    return RefreshIndicator(
      onRefresh:refresh,
      child:ListView(padding:const EdgeInsets.all(18),children:[
        const Text('Autonomy',style:TextStyle(fontSize:28,fontWeight:FontWeight.w900)),
        const SizedBox(height:5),
        const Text('You authorise Syncral once. It handles the routine work from there.',style:TextStyle(color:studioMuted)),
        const SizedBox(height:18),
        Container(padding:const EdgeInsets.all(18),decoration:BoxDecoration(color:studioPanel,borderRadius:BorderRadius.circular(18)),
          child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
            Row(children:[
              Icon(active?Icons.play_circle_fill:Icons.pause_circle_filled,color:active?studioLime:studioMuted,size:28),
              const SizedBox(width:10),
              Expanded(child:Text(active?'Autonomous operation active':activated?'Syncral is paused':'Not activated',style:const TextStyle(fontWeight:FontWeight.w900,fontSize:17))),
              IconButton(onPressed:loading?null:refresh,icon:const Icon(Icons.refresh)),
            ]),
            const SizedBox(height:12),
            Text(scheduleTimes.isEmpty?'Publishing is not scheduled':'Your schedule has '+scheduleTimes.length.toString()+' daily time(s)',style:const TextStyle(fontSize:21,fontWeight:FontWeight.w900)),
            const SizedBox(height:5),
            Text(scheduleTimes.isEmpty?'Syncral can prepare content, but will not publish until you add times.':'Your chosen times · Africa/Lagos',style:const TextStyle(color:studioMuted)),
            const SizedBox(height:8),
            const Text('You control how often Syncral publishes and exactly when. No preset timetable and no daily cap.',style:TextStyle(color:studioMuted,height:1.4)),
          ]),
        ),
        const SizedBox(height:14),
        if(!activated)...[
          Container(padding:const EdgeInsets.all(16),decoration:BoxDecoration(color:studioPanel,borderRadius:BorderRadius.circular(18)),
            child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
              const Text('One-time setup',style:TextStyle(fontWeight:FontWeight.w900,fontSize:18)),
              const SizedBox(height:8),
              const Text('1. Connect the YouTube channel where Syncral will publish.\n2. Choose that channel below.\n3. Explicitly authorise autonomous operation.',style:TextStyle(color:studioMuted,height:1.5)),
              const SizedBox(height:14),
              OutlinedButton.icon(onPressed:connectChannel,icon:const Icon(Icons.account_circle_outlined),label:const Text('Connect YouTube channel')),
              const SizedBox(height:12),
              DropdownButtonFormField<String>(
                value:selectedChannel,
                decoration:const InputDecoration(labelText:'Publishing channel'),
                items:channels.map((c)=>DropdownMenuItem(value:c['channel_id'].toString(),child:Text(c['channel_title']?.toString()??c['channel_id'].toString(),overflow:TextOverflow.ellipsis))).toList(),
                onChanged:(v)=>setState(()=>selectedChannel=v),
              ),
              CheckboxListTile(
                contentPadding:EdgeInsets.zero,
                value:confirming,
                onChanged:(v)=>setState(()=>confirming=v==true),
                title:const Text('I authorise Syncral to discover and prepare content autonomously. Publishing will follow only the schedule I configure.'),
                controlAffinity:ListTileControlAffinity.leading,
              ),
              SizedBox(width:double.infinity,child:FilledButton(
                onPressed:loading||!confirming||selectedChannel==null?null:activateAutonomy,
                child:Text(loading?'Please wait':'Activate Syncral'),
              )),
            ]),
          ),
        ] else ...[
          Container(padding:const EdgeInsets.all(16),decoration:BoxDecoration(color:studioPanel,borderRadius:BorderRadius.circular(18)),
            child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[
              Text('Connected channel',style:TextStyle(color:studioMuted,fontSize:12)),
              const SizedBox(height:5),
              Text(channels.firstWhere((c)=>c['channel_id']==status['channel_id'],orElse:()=>{'channel_title':status['channel_id']})['channel_title']?.toString()??'YouTube channel',style:const TextStyle(fontWeight:FontWeight.w800)),
              const SizedBox(height:15),
              const Divider(height:28),
              const Text('Your publishing schedule',style:TextStyle(fontSize:18,fontWeight:FontWeight.w900)),
              const SizedBox(height:5),
              const Text('Add as many daily publishing times as you want. Remove all times to stop automatic publishing while content preparation continues.',style:TextStyle(color:studioMuted,height:1.4)),
              const SizedBox(height:12),
              Wrap(spacing:8,runSpacing:8,children:scheduleTimes.map((time)=>InputChip(label:Text(time),onDeleted:()=>setState(()=>scheduleTimes=scheduleTimes.where((v)=>v!=time).toList()))).toList()),
              const SizedBox(height:10),
              Row(children:[
                Expanded(child:TextField(controller:timeController,keyboardType:TextInputType.datetime,decoration:const InputDecoration(labelText:'Add time (24-hour)',hintText:'08:30'))),
                const SizedBox(width:8),
                IconButton.filled(onPressed:addScheduleTime,icon:const Icon(Icons.add)),
              ]),
              const SizedBox(height:10),
              SizedBox(width:double.infinity,child:OutlinedButton.icon(onPressed:loading?null:saveSchedule,icon:const Icon(Icons.save_outlined),label:const Text('Save my schedule'))),
              const SizedBox(height:12),
              SizedBox(width:double.infinity,child:FilledButton.icon(
                onPressed:()=>pause(!active),
                icon:Icon(active?Icons.pause:Icons.play_arrow),
                label:Text(active?'Pause automation':'Resume automation'),
              )),
            ]),
          ),
        ],
        if(error!=null)...[const SizedBox(height:12),Text(error!,style:const TextStyle(color:Color(0xFFFF765E)))],
        const SizedBox(height:18),
        const Text('Content territory: all categories — entertainment, education, technology, business, lifestyle, news, sports and more. Discovery and processing begin only after you activate Syncral.',style:TextStyle(color:studioMuted,fontSize:12,height:1.45)),
      ]),
    );
  }
}


class Engine2Page extends StatefulWidget {
  const Engine2Page({super.key});
  @override
  State<Engine2Page> createState() => _Engine2PageState();
}

class _Engine2PageState extends State<Engine2Page> {
  static const _runsUrl =
      'https://api.github.com/repos/capredbeard08/YAPSPAWN/actions/workflows/engine2-render.yml/runs?per_page=8';
  static const _workflowUrl =
      'https://github.com/capredbeard08/YAPSPAWN/actions/workflows/engine2-render.yml';

  final specController = TextEditingController();
  List<Map<String, dynamic>> runs = [];
  bool loading = false;
  bool opening = false;
  String? error;

  @override
  void initState() {
    super.initState();
    refresh();
  }

  @override
  void dispose() {
    specController.dispose();
    super.dispose();
  }

  Future<void> refresh() async {
    setState(() { loading = true; error = null; });
    try {
      final response = await http.get(Uri.parse(_runsUrl),
        headers: const {'Accept': 'application/vnd.github+json'});
      if (response.statusCode != 200) {
        throw Exception('GitHub returned HTTP ${response.statusCode}');
      }
      final data = jsonDecode(response.body) as Map<String, dynamic>;
      final items = (data['workflow_runs'] as List<dynamic>? ?? [])
          .map((item) => Map<String, dynamic>.from(item as Map)).toList();
      if (!mounted) return;
      setState(() => runs = items);
    } catch (e) {
      if (mounted) setState(() => error = e.toString().replaceFirst('Exception: ', ''));
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Future<void> openWorkflow() async {
    final raw = specController.text.trim();
    if (raw.isNotEmpty) {
      try {
        final parsed = jsonDecode(raw);
        if (parsed is! Map<String, dynamic>) {
          throw const FormatException('The film specification must be a JSON object.');
        }
        await Clipboard.setData(ClipboardData(text: jsonEncode(parsed)));
      } catch (e) {
        if (!mounted) return;
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Invalid film-spec JSON: ${e.toString().replaceFirst('FormatException: ', '')}')),
        );
        return;
      }
    }
    setState(() => opening = true);
    try {
      final opened = await launchUrl(Uri.parse(_workflowUrl),
          mode: LaunchMode.externalApplication);
      if (!opened) throw Exception('Could not open the Engine 2 workflow.');
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(raw.isEmpty
          ? 'Workflow opened. Pick the branch to render from, then choose Run workflow.'
          : 'Film specification copied. Choose the branch to render from, paste it into film_spec_json, then choose Run workflow.'),
      ));
    } catch (e) {
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(e.toString().replaceFirst('Exception: ', ''))));
    } finally {
      if (mounted) setState(() => opening = false);
    }
  }

  Color _statusColor(Map<String, dynamic> run) {
    if (run['status'] != 'completed') return studioPurple;
    return run['conclusion'] == 'success' ? studioLime : const Color(0xFFFF765E);
  }

  String _status(Map<String, dynamic> run) {
    final status = (run['status'] ?? 'unknown').toString();
    return status == 'completed'
      ? (run['conclusion'] ?? 'completed').toString().toUpperCase()
      : status.toUpperCase();
  }

  @override
  Widget build(BuildContext context) => RefreshIndicator(
    onRefresh: refresh,
    child: ListView(
      padding: const EdgeInsets.fromLTRB(18, 12, 18, 30),
      children: [
        Row(children: [
          const Expanded(child: Text('Engine 2', style: TextStyle(fontSize: 28, fontWeight: FontWeight.w900))),
          IconButton(onPressed: loading ? null : refresh, icon: const Icon(Icons.refresh)),
        ]),
        const Text('Documentary map renderer · launch & build monitor', style: TextStyle(color: studioMuted)),
        const SizedBox(height: 16),
        Container(
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(color: studioPanel, borderRadius: BorderRadius.circular(18),
            border: Border.all(color: studioLime.withOpacity(.28))),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            const Row(children: [
              Icon(Icons.public, color: studioLime, size: 24), SizedBox(width: 9),
              Text('Launch a narrated map film', style: TextStyle(fontWeight: FontWeight.w900, fontSize: 17)),
            ]),
            const SizedBox(height: 9),
            const Text('Paste a complete film_spec_json object. It must contain topic, narration and a researched scene_plan (or a supported film object). The app validates and copies it, then opens GitHub’s Run workflow form.',
              style: TextStyle(color: studioMuted, height: 1.45)),
            const SizedBox(height: 12),
            TextField(
              controller: specController,
              minLines: 5,
              maxLines: 12,
              keyboardType: TextInputType.multiline,
              style: const TextStyle(fontSize: 12, fontFamily: 'monospace'),
              decoration: const InputDecoration(
                hintText: '{"topic":"...","narration":"...","scene_plan":{...}}',
                labelText: 'Film specification JSON',
                alignLabelWithHint: true,
                border: OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 12),
            SizedBox(width: double.infinity, child: FilledButton.icon(
              onPressed: opening ? null : openWorkflow,
              icon: opening ? const SizedBox(width:18,height:18,child:CircularProgressIndicator(strokeWidth:2))
                : const Icon(Icons.rocket_launch),
              label: const Text('Copy spec & open render controls'),
              style: FilledButton.styleFrom(backgroundColor: studioLime, foregroundColor: Colors.black),
            )),
          ]),
        ),
        const SizedBox(height: 18),
        const Text('Recent builds', style: TextStyle(fontSize: 19, fontWeight: FontWeight.w900)),
        const SizedBox(height: 8),
        if (loading && runs.isEmpty)
          const Center(child: Padding(padding: EdgeInsets.all(24), child: CircularProgressIndicator())),
        if (error != null)
          Container(padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(color: studioPanel, borderRadius: BorderRadius.circular(12)),
            child: Text(error!, style: const TextStyle(color: Color(0xFFFF765E)))),
        if (!loading && runs.isEmpty && error == null)
          const Text('No Engine 2 builds found yet.', style: TextStyle(color: studioMuted)),
        for (final run in runs)
          Container(
            margin: const EdgeInsets.only(bottom: 9), padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(color: studioPanel, borderRadius: BorderRadius.circular(14)),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [
                Expanded(child: Text('Build #${run['run_number'] ?? '—'}',
                  style: const TextStyle(fontWeight: FontWeight.w800))),
                Text(_status(run), style: TextStyle(color: _statusColor(run), fontSize: 11, fontWeight: FontWeight.w900)),
              ]),
              const SizedBox(height: 5),
              Text((run['head_branch'] ?? 'unknown branch').toString(),
                style: const TextStyle(color: studioMuted, fontSize: 11)),
              const SizedBox(height: 8),
              Text((run['display_title'] ?? run['name'] ?? 'Engine 2 render').toString(),
                maxLines: 2, overflow: TextOverflow.ellipsis),
              if (run['html_url'] is String)
                Align(alignment: Alignment.centerRight, child: TextButton(
                  onPressed: () => launchUrl(Uri.parse(run['html_url']), mode: LaunchMode.externalApplication),
                  child: const Text('Build details'))),
            ]),
          ),
      ],
    ),
  );
}
