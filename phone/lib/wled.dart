// The same rules as the laptop's tools/wled.py: found by asking the Wi-Fi for "_wled._tcp", must
// say it is WLED, takes sir's default look once when it comes into range, and every reply is what
// the strip says afterwards. Keep wanted() in step with it.
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

const amber = [255, 110, 10];
// Jarvis himself: the orb, filmed, one moving picture for each thing he can be doing. The laptop puts
// the files on the strip (tools/wled.py), where they stay; the layer's name says which one plays. One layer
// only: added ones froze the strip.
String picture(String mood) => 'jv2-$mood.gif';
final defaultLook = <String, Object>{'fx': 'Image', 'n': picture('idle'), 'col': [amber, [0, 0, 0], [0, 0, 0]], 'sx': 128, 'ix': 0, 'pal': 0};
// The preset the strip starts with (AURORA in tools/wled.py): wearing exactly this, it has not been told anything yet.
const auroraLook = <String, Object>{'fx': 'Aurora', 'col': [[255, 160, 70], [0, 0, 0], [0, 0, 0]], 'sx': 24, 'ix': 128, 'pal': 50};
const idleMinutes = 10; // the strip's own timer: dark after this long without a change
const colours = <String, List<int>>{
  'red': [255, 0, 0], 'green': [0, 255, 0], 'blue': [0, 0, 255], 'white': [255, 255, 255],
  'warm white': [255, 160, 70], 'cool white': [200, 220, 255], 'yellow': [255, 190, 0],
  'orange': [255, 80, 0], 'amber': amber, 'gold': [255, 140, 20], 'purple': [140, 0, 255],
  'violet': [110, 0, 255], 'pink': [255, 40, 110], 'magenta': [255, 0, 200], 'cyan': [0, 255, 255],
  'teal': [0, 180, 130], 'turquoise': [0, 220, 170], 'lime': [130, 255, 0], 'indigo': [50, 0, 200],
};

const _lead = r'^(?:(?:hey|ok|okay|now|and|so)[ ,]+)*(?:jarvis[ ,]+)?(?:(?:can|could|will|would) you )?(?:please )?(?:just )?';
const _l = r'(?:the |my |our )?(?:room |strip |led )*(?:w[ -]?l[ -]?e[ -]?d|led strips?|leds?|light strips?|strip|lights?)(?: strips?| lights?)?';
const _end = r'(?: (?:now|please|jarvis|for me|in my room))*[ .!?]*$';
const _set = r'(?:set|change|turn|make|switch|put) ';
const _looks = 'rainbow|plasma|colou?r clouds|aurora|pacifica|lake|candle|sunrise|meteor|ripple|fireworks|lightning|matrix|heartbeat|waterfall';
final _names = (colours.keys.toList()..sort((a, b) => b.length - a.length)).join('|');
final _said = <(String, RegExp)>[
  for (final (a, r) in [
    ('status', '(?:(?:is|are) $_l (?:in range|within range|connected|online|on|off|nearby|available|working|reachable|there)|(?:can you (?:see|find|reach)|find|check) $_l|$_l status)'),
    ('stay', "(?:(?:keep|leave) $_l on|do ?n[o']?t turn off $_l|do ?n[o']?t turn $_l off)"),
    ('off', '(?:(?:turn|switch|put) (?:off $_l|$_l off)|$_l off)'),
    ('on', '(?:(?:turn|switch|put) (?:on $_l|$_l on)|$_l on)'),
    ('jarvis', "(?:$_set$_l (?:back )?(?:to|in|into) (?:your|jarvis|jarvis's|the jarvis) (?:own )?(?:colou?rs?|theme|look)|jarvis (?:colou?rs|theme|lights))"),
    ('default', '$_set$_l (?:back )?(?:to |on )?(?:the |its |their |your )?(?:default|usual)(?: (?:colou?rs?|look|theme|effect|mode))?'),
    ('default', '(?:(?:set|put|play|start|use|show|go back to|switch to|change to) )?(?:the |your )?(?:default|usual|normal) (?:colou?rs? |look |theme |effect |mode )?(?:back )?(?:on )?(?:(?:on|for|of|to) )?$_l'),
    ('default', '(?:start |play )?$_l (?:back )?(?:to |on )?(?:the )?(?:default|usual|normal)(?: (?:colou?rs?|look|theme|effect|mode))?'),
    ('effect', '(?:change|switch) $_l(?: colou?rs?| to something else)?'),
    ('effect', '(?:change|switch|set) (?:the )?(?:effect|mode|animation|pattern) (?:of|on|for) $_l'),
    ('effect', "(?:change|switch) $_l(?:'s)? (?:effect|mode|animation|pattern)"),
    ('restore', '(?:put|set|change|turn) $_l back(?: (?:to )?(?:normal|(?:how|as|the way) (?:it|they) (?:was|were)))?'),
    ('brightness', "(?:$_set)?$_l(?:'s)? (?:brightness )?(?:to |at )?(\\d{1,3}) ?(?:%|percent)(?: brightness)?"),
    ('brightness', '(?:$_set)?(?:the )?brightness of $_l (?:to |at )?(\\d{1,3})(?: ?(?:%|percent))?'),
    ('down', '(?:dim $_l|$_set$_l (?:dimmer|less bright|darker))'),
    ('up', '(?:brighten $_l|$_set$_l brighter)'),
    ('colour', '(?:$_set$_l (?:colou?rs? )?(?:to )?($_names)|($_names) lights)'),
    ('effect', '(?:$_set|play |start )?$_l (?:to |on |in )?(?:the |a )?([a-z][a-z 0-9]{2,20}) (?:effect|mode)'),
    ('effect', '(?:(?:$_set)?$_l (?:colou?rs? )?(?:to |into |on )?(?:the |a )?($_looks)(?: colou?rs?)?|($_looks) lights)'),
  ])
    (a, RegExp('$_lead$r$_end', caseSensitive: false)),
];

final _about = RegExp(r'\b(?:(?:the|my|our) (?:lights|leds)|lights? colou?rs?|wled|led strip|light strip|(?:the|my) strip|brightness is|colou?r (?:named|called))\b', caseSensitive: false);
final _toDefault = RegExp(r"^\W*(?:it'?s|its|it is|set(?: it)?|that'?s|sets?|sit|put it|change(?: it)?)? ?(?:back )?to (?:the |its )?default\W*$", caseSensitive: false);
final _it = RegExp(r'\b(?:it|them|that|the colou?r)\b(?! (?:is|was)\b)', caseSensitive: false);

/// [said] is what was said before, both sides, oldest first: right after talking of the lights,
/// "change it to default" means them; one exchange further back it still does for a colour, but not
/// for on and off.
(String, String)? wanted(String text, [List<String> said = const []]) {
  text = text.trim();
  if (text.length > 90) return null;
  bool about(int from, int to) => said.reversed.skip(from).take(to - from).any((t) => _about.hasMatch(t.length > 300 ? t.substring(0, 300) : t));
  final last = about(0, 2);
  if ((last || about(2, 4)) && _toDefault.hasMatch(text)) return ('default', ''); // "Set to default" is heard as "It's to default"
  if ((last || about(2, 4)) && !RegExp(_l, caseSensitive: false).hasMatch(text)) {
    final got = _match(_it.hasMatch(text) ? text.replaceFirst(_it, 'the lights') : '${text.replaceFirst(RegExp(r'[ .!?]+$'), '')} on the lights');
    return last || !const ['on', 'off', 'stay'].contains(got?.$1) ? got : null;
  }
  return _match(text);
}

(String, String)? _match(String text) {
  for (final (action, rx) in _said) {
    final m = rx.firstMatch(text);
    if (m == null) continue;
    if (action == 'up' || action == 'down') return ('brightness', action);
    var value = '';
    for (var i = 1; i <= m.groupCount && value.isEmpty; i++) {
      value = m.group(i) ?? '';
    }
    return (action, value.toLowerCase());
  }
  return null;
}

List<int> wledQuery() => [
      0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0,
      for (final p in ['_wled', '_tcp', 'local']) ...[p.length, ...ascii.encode(p)],
      0, 0, 12, 0x80, 1,
    ];

class Wled extends ChangeNotifier {
  Wled._() {
    _find = _askWifi;
  }
  static final Wled instance = Wled._();
  @visibleForTesting
  Wled.forTest(this._find);

  static const _store = FlutterSecureStorage();
  late final Future<List<String>> Function() _find;
  String ip = ''; // '' when it is not in range
  bool on = false;
  String _ver = '';
  Map<String, dynamic>? _state; // as the last look found it
  Map<String, dynamic>? _kept;
  bool _looking = false;
  Timer? _timer;

  bool get inRange => ip.isNotEmpty;

  /// Look now and every 20 s while Jarvis is on screen.
  void start() {
    _opened = true;
    _shut = false;
    _timer?.cancel();
    look();
    _timer = Timer.periodic(const Duration(seconds: 20), (_) => look());
  }

  /// He has left the screen: the lights go back to sir's Aurora now.
  Future<void> stop() async {
    _timer?.cancel();
    _timer = null;
    _shut = true;
    for (var tries = 3; tries > 0 && _shut && !await look(); tries--) {}
  }

  bool _shut = false;

  Future<List<String>> _askWifi() async {
    if (Platform.environment.containsKey('FLUTTER_TEST')) return []; // tests never touch a real strip
    final found = <String>[];
    try {
      final s = await RawDatagramSocket.bind(InternetAddress.anyIPv4, 0);
      final sub = s.listen((_) {
        final d = s.receive();
        if (d != null && latin1.decode(d.data).contains('_wled') && !found.contains(d.address.address)) {
          found.add(d.address.address);
        }
      }, onError: (_) {});
      final to = InternetAddress('224.0.0.251');
      for (final face in await NetworkInterface.list(type: InternetAddressType.IPv4)) {
        try {
          s.setRawOption(RawSocketOption(RawSocketOption.levelIPv4, RawSocketOption.IPv4MulticastInterface,
              face.addresses.first.rawAddress));
          s.send(wledQuery(), to, 5353);
        } catch (_) {}
      }
      await Future.delayed(const Duration(milliseconds: 1500));
      await sub.cancel();
      s.close();
    } catch (_) {}
    return found;
  }

  static bool _home(String ip) {
    final p = ip.split(':').first.split('.').map((x) => int.tryParse(x) ?? -1).toList();
    return p.length == 4 && (p[0] == 10 || p[0] == 127 || (p[0] == 192 && p[1] == 168) || (p[0] == 172 && p[1] >= 16 && p[1] < 32));
  }

  /// Three tries: its Wi-Fi is weak, and 1 in 4 went missing. Safe to repeat, since
  /// every message says what to be, never "a bit more".
  Future<dynamic> _http(String at, String path, [Map<String, dynamic>? body]) async {
    for (var left = 2; ; left--) {
      try {
        return await _once(at, path, body);
      } catch (_) {
        if (left == 0) rethrow;
        await Future.delayed(const Duration(milliseconds: 300));
      }
    }
  }

  Future<dynamic> _once(String at, String path, Map<String, dynamic>? body) async {
    final c = HttpClient()..connectionTimeout = const Duration(seconds: 2);
    try {
      return await () async {
        final r = await c.openUrl(body == null ? 'GET' : 'POST', Uri.parse('http://$at$path'));
        if (body != null) {
          final b = utf8.encode(jsonEncode(body));
          r.headers.contentType = ContentType.json;
          r.contentLength = b.length;
          r.add(b);
        }
        return jsonDecode(await utf8.decodeStream(await r.close()));
      }().timeout(const Duration(milliseconds: 2500));
    } finally {
      c.close(force: true);
    }
  }

  Future<void> _keep(Map<String, dynamic> more) async {
    _kept = {...?_kept, ...more};
    try {
      await _store.write(key: 'wled', value: jsonEncode(_kept));
    } catch (_) {}
  }

  /// Is it in range?
  Future<bool> look({DateTime? now}) async {
    while (_looking) {
      await Future.delayed(const Duration(milliseconds: 100));
    }
    _looking = true;
    final was = (ip, on);
    try {
      if (_kept == null) {
        _kept = {};
        try {
          _kept = jsonDecode(await _store.read(key: 'wled') ?? '{}') as Map<String, dynamic>;
        } catch (_) {}
      }
      final at = (now ?? DateTime.now()).millisecondsSinceEpoch / 1000;
      var here = '';
      for (final find in [() async => [if (_kept!['ip'] != null) _kept!['ip'].toString()], _find]) {
        for (final a in await find()) {
          try {
            if (!_home(a)) continue;
            final info = await _http(a, '/json/info') as Map;
            if (info['brand'] != 'WLED') continue;
            final state = await _http(a, '/json/state') as Map<String, dynamic>;
            final boot = at - ((info['uptime'] ?? 0) as num);
            final fresh = at - ((_kept!['seen'] ?? 0) as num) > 600 || (boot - ((_kept!['boot'] ?? 0) as num)).abs() > 120;
            here = ip = a;
            on = state['on'] == true;
            _ver = '${info['mac']} ${info['ver']}';
            _state = state;
            await _keep({'ip': a, 'seen': at, 'boot': boot});
            if (_opened) await _effect('Aurora'); // its list of effects, or Aurora cannot be recognised
            final told = !_opened || !_starting(state);
            if (on) _opened = false; // opened in the dark: his look when they come on
            if (!on || info['live'] == true || !greet()) break;
            if (_shut) {
              final fx = _usual(state) ? await _effect('Aurora') : null;
              if (fx != null) await _put({'transition': 10, 'seg': {...auroraLook, 'n': '', 'fx': fx.$1}}); // its timer runs on
            } else if (fresh || !told) {
              await _wear(defaultLook, state);
            }
            break;
          } catch (_) {}
        }
        if (here.isNotEmpty) break;
      }
      ip = here;
      return inRange;
    } finally {
      _looking = false;
      if (was != (ip, on)) notifyListeners();
    }
  }

  /// Set by Session: false when the laptop sees the strip, and gives it its look.
  bool Function() greet = () => true;

  Future<Map<String, dynamic>> _put(Map<String, dynamic> body) async {
    if (!body.containsKey('nl') && body['on'] == true) {
      // Off first, and a moment for the strip to notice, or the old countdown runs on.
      await _http(ip, '/json/state', {'nl': {'on': false}});
      await Future.delayed(const Duration(milliseconds: 300));
      body = {...body, 'nl': {'on': true, 'dur': idleMinutes, 'mode': 0, 'tbri': 0}};
    }
    await _http(ip, '/json/state', body);
    final s = await _http(ip, '/json/state') as Map<String, dynamic>;
    on = s['on'] == true;
    notifyListeners();
    return s;
  }

  Future<(int, String)?> _effect(String name) async {
    // A long answer that weak Wi-Fi kept losing, and always the same one: asked once for each WLED version.
    if (_kept?['effects'] is! List || _kept?['effects_of'] != _ver) {
      await _keep({'effects': await _http(ip, '/json/effects') as List, 'effects_of': _ver});
    }
    final all = [for (final n in _kept!['effects'] as List) n.toString()];
    final want = name.toLowerCase().trim().replaceAll('colour', 'color');
    for (final ok in <bool Function(String)>[(n) => n == want, (n) => n.startsWith(want), (n) => n.contains(want)]) {
      final i = all.indexWhere((n) => ok(n.toLowerCase()));
      if (i >= 0 && want.isNotEmpty) return (i, all[i]);
    }
    return null;
  }

  static List _colour(Map s) => (((s['seg'] as List).first['col'] as List).first as List).take(3).toList();

  bool _opened = false; // the app has just come on screen

  bool _runs(Map s, Object? effect) {
    final fx = (_kept?['effects'] as List? ?? const []).indexOf(effect);
    return fx >= 0 && ((s['seg'] as List).first as Map)['fx'] == fx;
  }

  /// Is it wearing Jarvis's look already, in any mood?
  bool _usual(Map s) => _runs(s, defaultLook['fx']) && '${((s['seg'] as List).first as Map)['n']}'.startsWith('jv');

  /// Is it as it starts by itself, with nothing asked of it yet?
  bool _starting(Map s) =>
      _runs(s, auroraLook['fx']) && const ['pal', 'sx', 'ix'].every((k) => ((s['seg'] as List).first as Map)[k] == auroraLook[k]);

  String _want = 'idle', _shown = 'idle';
  bool _changing = false;

  /// What Jarvis is doing: the lights follow, if they are his now. Off, a colour he picked, a film: hands off.
  Future<void> mood(String doing) async {
    _want = doing;
    if (_changing) return;
    _changing = true;
    for (var tries = 5; tries > 0 && _want != _shown; tries--) {
      try {
        await _follow();
      } catch (_) {
        _shown = ''; // weak Wi-Fi lost it for half a minute: again soon
        await Future.delayed(const Duration(seconds: 3));
      }
    }
    _changing = false;
  }

  Future<void> _follow() async {
    while (_want != _shown) {
      if (_want == 'idle') {
        await Future.delayed(const Duration(milliseconds: 900)); // between hearing, thinking and speaking there are gaps
        if (_want != 'idle') continue;
      }
      final now = _shown = _want;
      if (!inRange || !on || !greet()) continue;
      final both = await _http(ip, '/json/si') as Map;
      final s = both['state'] as Map;
      if (s['on'] != true || (both['info'] as Map?)?['live'] == true || !_usual(s)) continue;
      if (((s['seg'] as List).first as Map)['n'] == picture(now)) continue;
      final counting = (s['nl'] as Map?)?['on'] == true; // "keep the lights on" stopped the timer: leave it stopped
      await _http(ip, '/json/state', {'seg': {'id': 0, 'n': picture(now)}, if (counting) 'nl': {'on': false}});
      if (counting) {
        await Future.delayed(const Duration(milliseconds: 300));
        await _http(ip, '/json/state', {'nl': {'on': true, 'dur': idleMinutes, 'mode': 0, 'tbri': 0}});
      }
    }
  }

  Future<void> _wear(Map<String, Object> what, [Map<String, dynamic>? before]) async {
    before ??= await _http(ip, '/json/state') as Map<String, dynamic>;
    if (!_usual(before)) {
      await _keep({
        'before': {
          'bri': before['bri'],
          'seg': [
            for (final s in before['seg'] as List)
              {for (final k in ['id', 'n', 'col', 'fx', 'sx', 'ix', 'pal']) if ((s as Map).containsKey(k)) k: s[k]},
          ],
        },
      });
    }
    final fx = await _effect(what['fx'].toString());
    await _put({'on': true, 'transition': 10, 'seg': {...what, 'fx': fx?.$1 ?? 0}});
  }

  /// Do it, look again, and say only what was seen.
  Future<String> reply(String action, [String value = '']) async {
    if (action == 'effect' && value.isEmpty) return 'Which effect would you like for the lights, sir? Rainbow, Plasma and Color Clouds are good ones.';
    if (action == 'effect' && const ['default', 'usual', 'normal', 'original', 'standard'].contains(value.toLowerCase())) action = 'default';
    if (!await look()) return "The WLED isn't in range, sir.";
    try {
      switch (action) {
        case 'status':
          final s = await _http(ip, '/json/state') as Map;
          return "The WLED is in range, sir; it is ${s['on'] == true ? 'on' : 'off'}, brightness ${((s['bri'] as num) / 2.55).round()}%.";
        case 'on' || 'off':
          final got = await _put({'on': action == 'on'});
          if (on && _starting(got)) await _wear(defaultLook, got); // just powered up: Jarvis's look, not the strip's
          return "The lights are ${on ? 'on' : 'off'}, sir.";
        case 'stay':
          await _put({'on': true, 'nl': {'on': false}});
          return 'The lights will stay on until you turn them off, sir.';
        case 'jarvis':
          await _wear(defaultLook, _state);
          return 'The lights are in my colours, sir.';
        case 'default':
          await _wear(defaultLook, _state);
          return 'The lights are back on their default look, sir.';
        case 'restore':
          final old = _kept?['before'];
          if (old is! Map) return "I couldn't do that, sir: there is no earlier look saved.";
          await _put({'on': true, ...old.cast<String, dynamic>()});
          return 'The lights are back as they were, sir.';
        case 'brightness':
          final bri = ((await _http(ip, '/json/state'))['bri'] ?? 128) as num;
          final want = value == 'up' ? bri + 51 : value == 'down' ? bri - 51 : num.parse(value) * 2.55;
          final got = await _put({'on': true, 'bri': want.round().clamp(3, 255)});
          return 'Brightness is ${((got['bri'] as num) / 2.55).round()}%, sir.';
        case 'colour':
          final rgb = colours[value.toLowerCase()];
          if (rgb == null) return "I couldn't do that, sir: I have no colour called $value.";
          final got = await _put({'on': true, 'seg': {'col': [rgb], 'fx': 0, 'pal': 0}});
          return listEquals(_colour(got), rgb) ? 'The lights are ${value.toLowerCase()}, sir.' : 'The strip kept its colour, sir.';
        case 'effect' when value.toLowerCase() == 'aurora':
          await _wear({...auroraLook, 'sx': 25}, _state); // asked for, so not taken for the strip's own start
          return 'The lights are running Aurora, sir.';
        case 'effect':
          final fx = await _effect(value);
          if (fx == null) return "I couldn't do that, sir: the strip has no effect called $value.";
          await _put({'on': true, 'seg': {'fx': fx.$1, 'pal': 0}}); // its own colours, not Jarvis's gold
          return 'The lights are running ${fx.$2}, sir.';
      }
    } catch (_) {}
    return "I couldn't do that, sir: the strip did not take it.";
  }
}

/// His last words gave guests a line to say (brain/demo.py on the laptop).
bool inShow(String reply) => RegExp(r'try saying: "[^"]+"\s*$', caseSensitive: false).hasMatch(reply);
