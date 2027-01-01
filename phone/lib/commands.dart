// commands.dart: what the phone does at once, by itself: torch, volume, battery, timers, alarms, its
// own apps, and routines ("when I say movie time, volume 40 and open Netflix"). No model, no
// internet and no laptop needed. The idea of routines is from Open Ultron (Apache 2.0,
// github.com/codeWithNitish01/OpenUltron); the code is Jarvis's own.
import 'package:flutter/services.dart';

import 'alarm_clock.dart';
import 'wled.dart' as wled;

typedef Step = (String, String); // (what, value)

const _polite = r"^(?:(?:hey|ok|okay)[ ,]+)?(?:jarvis[ ,.!]+)?(?:(?:can|could|will|would) you )?(?:please )?";
const _end = r"(?: (?:now|please|jarvis|sir|for me))*[ .!?]*$";
const _here = r"(?: (?:on|of|in) (?:my|the|this) (?:phone|mobile))?";
RegExp _r(String body) => RegExp('$_polite(?:$body)$_here$_end', caseSensitive: false);

const _torch = '(?:the |my )?(?:phone(?:\'s)? )?(?:torch|flash ?light|flash)';
const _vol = '(?:the |my )?(?:phone(?:\'s)? )?(?:volume|sound)';
final _torchOn = _r('(?:turn|switch|put) (?:on $_torch|$_torch on)|$_torch on');
final _torchOff = _r('(?:turn|switch|put) (?:off $_torch|$_torch off)|$_torch off');
final _volume = _r('(?:(?:set|turn|put|change|make) )?$_vol (?:up |down )?(?:to |at )?(\\d{1,3}) ?(?:%|percent)?');
final _louder = _r('(?:turn|put) (?:up $_vol|$_vol up)|$_vol up|(?:increase|raise) $_vol');
final _quieter = _r('(?:turn|put) (?:down $_vol|$_vol down)|$_vol down|(?:decrease|lower|reduce) $_vol');
final _battery = _r(
    "(?:what(?:'s| is)|how(?:'s| is)|check|tell me) (?:the |my )?(?:phone(?:'s)? )?battery(?: (?:level|percentage|status))?|(?:phone )?battery (?:level|percentage|status)|how much (?:battery|charge) (?:is|do i have|have i)(?: left)?");
const _number = r'(\d{1,4}(?:\.\d)?|an?|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty|forty[- ]five|fifty|sixty|half an)';
final _timer = _r('(?:(?:set|start|put|make|give me) )?(?:an? |the )?timer (?:for |of )?$_number ?-?(seconds?|secs?|minutes?|mins?|hours?|hrs?)'
    '|(?:set|start|put|make|give me) (?:an? )?$_number[ -]?(seconds?|secs?|minutes?|mins?|hours?|hrs?) timer');
final _open = _r(r'(?:open|launch|start) (?:up )?(?:the |my )?([a-z0-9][\w .&+-]{1,28}?)(?: app)?');
const _words = {
  'a': 1.0, 'an': 1.0, 'one': 1.0, 'two': 2.0, 'three': 3.0, 'four': 4.0, 'five': 5.0, 'six': 6.0, 'seven': 7.0,
  'eight': 8.0, 'nine': 9.0, 'ten': 10.0, 'fifteen': 15.0, 'twenty': 20.0, 'thirty': 30.0, 'forty': 40.0,
  'forty five': 45.0, 'fifty': 50.0, 'sixty': 60.0, 'half an': 0.5,
};

final _laptop = RegExp(r'\b(?:laptop|computer|pc|desktop)\b', caseSensitive: false);

/// The one thing [text] asks of this phone, or null. "open" is only a wish: the app must be here.
Step? parse(String text, {DateTime? now}) {
  text = text.trim();
  if (text.length > 80 || _laptop.hasMatch(text)) return null;
  if (_torchOn.hasMatch(text)) return ('torch', 'on');
  if (_torchOff.hasMatch(text)) return ('torch', 'off');
  final v = _volume.firstMatch(text);
  if (v != null) return int.parse(v[1]!) <= 100 ? ('volume', v[1]!) : null;
  if (_louder.hasMatch(text)) return ('louder', '1');
  if (_quieter.hasMatch(text)) return ('louder', '-1');
  if (_battery.hasMatch(text)) return ('battery', '');
  final t = _timer.firstMatch(text);
  if (t != null) {
    final n = (t[1] ?? t[3])!.toLowerCase().replaceAll('-', ' '), unit = (t[2] ?? t[4])!.toLowerCase();
    final secs = ((_words[n] ?? double.tryParse(n) ?? 0) * (unit.startsWith('h') ? 3600 : unit.startsWith('m') ? 60 : 1)).round();
    return secs >= 1 && secs <= 86400 ? ('timer', '$secs') : null;
  }
  final a = alarm(text, now: now);
  if (a != null) return a;
  final o = _open.firstMatch(text);
  if (o != null && !RegExp(r'\b(?:and|then|timer|file|folder|website|tab)\b', caseSensitive: false).hasMatch(o[1]!)) {
    return ('open', o[1]!.trim());
  }
  return null;
}

/// The phone's own player, for when the laptop is not there to be told.
Step? player(String text) {
  for (final (value, body) in const [
    ('pause', r'(?:pause|stop)(?: (?:the |this |my )?(?:music|song|video|playback))'),
    ('play', r'(?:resume|continue|unpause|play)(?: (?:the |this |my )?(?:music|song|video|playback))'),
    ('next', r'(?:play )?(?:the )?next (?:song|track|one)|skip(?: (?:this|the) (?:song|track))?'),
    ('previous', r'(?:play )?(?:the )?(?:previous|last) (?:song|track|one)'),
  ]) {
    if (_r(body).hasMatch(text.trim())) return ('player', value);
  }
  return null;
}

// "I couldn't open YouTube music").
String _plain(String s) => s.toLowerCase().replaceAll(RegExp(r'[^a-z0-9]+'), '').replaceFirst(RegExp(r'^ytmusic'), 'youtubemusic');

/// The installed app he means: the same name, or the only one that starts with it.
(String, String)? appFor(String name, List<(String, String)> apps) {
  final want = _plain(name);
  if (want.length < 2) return null;
  for (final a in apps) {
    if (_plain(a.$1) == want) return a;
  }
  final near = apps.where((a) => want.length >= 4 && _plain(a.$1).startsWith(want)).toList();
  return near.length == 1 ? near.single : null;
}

// ── Pilot: things done inside this phone's other apps ───────────────────────

final _pilot = RegExp('$_polite(?:use |with )?pilot(?: mode)?[ ,.:]+(?:to |and )?(.{4,300})\$', caseSensitive: false, dotAll: true);
final _use = RegExp('$_polite(?:use|using) (?:the |my )?([a-z0-9][\\w .&+-]{1,28}?)(?: app)? (?:to|and) .{3,300}\$', caseSensitive: false, dotAll: true);
final _openAnd = RegExp('$_polite(?:open|launch|start) (?:the |my )?([a-z0-9][\\w .&+-]{1,28}?)(?: app)?(?:,| and| then|, and|, then) .{3,300}\$', caseSensitive: false, dotAll: true);
final _onPhone = RegExp(r'\bon (?:my|the|this) (?:phone|mobile)\b', caseSensitive: false);
final _allow = _r('(?:allow|switch on|turn on|enable|set up) (?:the )?(?:phone )?pilot');

bool allowsPilot(String text) => _allow.hasMatch(text.trim());

/// What [text] wants done inside an app of this phone, or null. "Pilot, ..." always means the phone in
/// his hand; without that word the app he names must be on it.
String? pilotTask(String text, List<(String, String)> apps) {
  text = text.trim();
  if (text.length > 400 || _laptop.hasMatch(text)) return null;
  if (_pilot.firstMatch(text) case final m?) return m[1]!.trim();
  text = text.replaceAll(_onPhone, '').replaceAll(RegExp(' {2,}'), ' ').trim();
  final m = _use.firstMatch(text) ?? _openAnd.firstMatch(text);
  return m == null || appFor(m[1]!, apps) == null ? null : text;
}

// ── routines ────────────────────────────────────────────────────────────────

String routineKey(String s) => s
    .toLowerCase()
    .replaceFirst(RegExp(r'^(?:(?:hey|ok|okay)[ ,]+)?jarvis[ ,.!]+'), '')
    .replaceAll(RegExp(r"[^a-z0-9' ]+"), ' ')
    .replaceAll(RegExp(r'\s+'), ' ')
    .trim();

final _when = RegExp(r'^(?:(?:hey|ok|okay)[ ,]+)?(?:jarvis[ ,.!]+)?(?:when|whenever|if) i (?:just )?say[ ,]+["“]?(.{2,40}?)["”]?(?:, | then | you should |: )+(.{3,200}?)[ .!]*$', caseSensitive: false);
final _drop = RegExp(r'^(?:(?:hey|ok|okay)[ ,]+)?(?:jarvis[ ,.!]+)?(?:please )?(?:forget|delete|remove|cancel) (?:the |my )?(.{2,40}?) routine[ .!]*$', caseSensitive: false);
final _list = _r(r'(?:what are|list|show me|tell me|what) (?:all )?(?:my |the )?routines(?: do i have)?');

/// One step of a routine: something the phone does, or the lights.
bool _doable(String s) => parse(s) != null || player(s) != null || wled.wanted(s) != null;

/// [text] cut into steps, or null when some part is nothing the phone can do.
List<String>? steps(String text) {
  final parts = text.split(RegExp(r'\s*(?:,|;|\band then\b|\bthen\b|\band\b)\s*', caseSensitive: false)).where((p) => p.isNotEmpty).toList();
  if (parts.isEmpty || parts.length > 8 || !parts.every(_doable)) return null;
  return parts;
}

/// What he wants done with routines: ('make', phrase, steps), ('bad', …), ('drop', phrase), ('list'), or null.
(String, String, List<String>)? routine(String text) {
  // "When I say cinema mode, from now on I want you to ...": those words are not part of the phrase.
  text = text.trim().replaceFirstMapped(RegExp(r'[\s,]*\bfrom now on(?:wards)?\b[\s,]*', caseSensitive: false), (m) => m.start == 0 ? '' : ', ');
  final m = _when.firstMatch(text);
  if (m != null) {
    // "When I say movie time volume 40, open Netflix": no pause after the phrase.
    final words = m[1]!.split(' ');
    for (var n = 1; n < words.length; n++) {
      final first = steps(words.sublist(n).join(' ')), rest = steps(m[2]!);
      if (first != null) {
        final say = words.sublist(0, n).join(' ');
        return rest == null || first.length + rest.length > 8 ? ('bad', say, const []) : ('make', say, [...first, ...rest]);
      }
    }
    final got = _laptop.hasMatch(text) ? null : steps(m[2]!);
    // A phrase that already means something would never be reached.
    if (routineKey(m[1]!).isEmpty || _doable(m[1]!)) return ('taken', m[1]!, const []);
    return got == null ? ('bad', m[1]!, const []) : ('make', m[1]!, got);
  }
  final d = _drop.firstMatch(text);
  if (d != null) return ('drop', d[1]!, const []);
  return _list.hasMatch(text) ? ('list', '', const []) : null;
}

// ── doing it ────────────────────────────────────────────────────────────────

typedef _Call = Future<T?> Function<T>(String m, [Map<String, Object>? a]);

class Phone {
  Phone._();
  static final Phone instance = Phone._();
  static const _channel = MethodChannel('jarvis/phone');
  List<(String, String)> apps = [];
  bool pilot = false; // whether this build can work in other apps at all

  Future<void> loadApps() async {
    try {
      pilot = !const ['none', 'old'].contains(await _channel.invokeMethod<String>('pilot') ?? 'none');
    } catch (_) {}
    try {
      final got = await _channel.invokeListMethod<List>('apps') ?? const [];
      apps = [for (final a in got) (a[0].toString(), a[1].toString())];
    } catch (_) {}
  }

  /// Whether this phone can do [s]: an app that is not here is left to the laptop.
  bool can(Step? s) => s != null && (s.$1 != 'open' || appFor(s.$2, apps) != null);

  /// Do something in another app (PilotService.kt). [key] is the free AI key it plans with.
  Future<String> fly(String task, String key) async {
    try {
      final state = await _channel.invokeMethod<String>('pilot');
      if (state == 'old') return 'That needs Android 11 or newer, sir.';
      if (state == 'none') return noPilot;
      if (state != 'ready') return needsLeave;
      if (key.isEmpty) return 'I need the laptop once first, sir, to fetch my AI key.';
      final said = await _channel.invokeMethod<String>('fly', {'text': task, 'key': key});
      return said == null || said == 'off' ? needsLeave : said;
    } catch (_) {
      return 'I ran into a problem doing that, sir.';
    }
  }

  static const noPilot = 'This version of my phone app cannot use other apps, sir. I can still open them, and work in apps on the laptop.';

  static const needsLeave = 'I need your permission to use other apps, sir. Say "allow pilot" and I will open the page: '
      'choose Jarvis there and switch it on.';

  Future<String> allow() async {
    if (await _channel.invokeMethod<bool>('allow') == false) return noPilot;
    return 'Find Jarvis in this list, sir, and switch it on. If it is greyed out, open Jarvis under Settings, Apps, '
        'tap the three dots and allow restricted settings first.';
  }

  /// (percent, charging), or null.
  Future<(int, bool)?> battery() async {
    try {
      final b = await _channel.invokeMethod<List>('battery');
      return b == null ? null : (b[0] as int, b[1] == 1);
    } catch (_) {
      return null;
    }
  }

  void halt() => _channel.invokeMethod('halt').catchError((_) => null);

  /// Do it, and say what really happened.
  Future<String> run(Step s) async {
    final (what, value) = s;
    Future<T?> call<T>(String m, [Map<String, Object>? a]) => _channel.invokeMethod<T>(m, a ?? const <String, Object>{});
    try {
      switch (what) {
        case 'torch':
          return await call<bool>('torch', {'n': value == 'on' ? 1 : 0}) == true ? 'Torch $value, sir.' : 'This phone has no torch I can use, sir.';
        case 'volume':
          return 'Phone volume at ${await call<int>('volume', {'n': int.parse(value)})}%, sir.';
        case 'louder':
          return 'Phone volume at ${await call<int>('louder', {'n': int.parse(value)})}%, sir.';
        case 'battery':
          final b = await call<List>('battery') ?? const [0, 0];
          return 'The phone is at ${b[0]}%${b[1] == 1 ? ' and charging' : ''}, sir.';
        case 'timer':
          await call<bool>('timer', {'n': int.parse(value)});
          return 'Timer set for ${span(int.parse(value))}, sir.';
        case 'alarm':
          return await _setAlarm(value.split('|'), call);
        case 'unalarm':
          return await _alarmOff(value, call);
        case 'alarms':
          if (value == 'show') {
            return await call<bool>('alarms') == true ? 'Your alarms are on the screen, sir.' : "I couldn't open your phone's alarms, sir.";
          }
          final (at, mine) = await _nextAlarm(call);
          return at == null
              ? 'No alarm is set on the phone, sir.'
              : 'The next one is ${ringWords(at, const [], DateTime.now())}, sir${mine ? ', and it is a reminder of mine' : ''}.';
        case 'player':
          if (value == 'pause' && await call<bool>('playing') != true) return 'Nothing is playing on the phone, sir.';
          await call<bool>('key', {'n': const {'pause': 127, 'play': 126, 'next': 87, 'previous': 88}[value]!});
          return const {'pause': 'Paused, sir.', 'play': 'Asked the phone to play, sir.', 'next': 'Next one, sir.', 'previous': 'The one before, sir.'}[value]!;
        case 'open':
          final app = appFor(value, apps);
          return app != null && await call<bool>('open', {'text': app.$2}) == true ? 'Opening ${app.$1} on your phone, sir.' : "I couldn't open $value on the phone, sir.";
      }
    } catch (_) {}
    return "The phone wouldn't do that one, sir.";
  }

  /// How long the Clock app is given to take an alarm in (a test shortens it).
  static Duration patience = const Duration(milliseconds: 2500);

  /// The next alarm Android will ring, whichever app set it, and whether it is one of Jarvis's reminders.
  Future<(DateTime?, bool)> _nextAlarm(_Call call) async {
    final got = await call<List>('next');
    return got == null ? (null, false) : (DateTime.fromMillisecondsSinceEpoch(got[0] as int), got[1] == 1);
  }

  /// The Clock app never says whether it took an alarm, so Android is asked what will ring next.
  Future<String> _setAlarm(List<String> v, _Call call) async {
    final [h, m] = [for (final x in v[0].split(':')) int.parse(x)];
    final days = [for (final d in v[1].split(',')) if (d.isNotEmpty) int.parse(d)];
    final now = DateTime.now(), at = nextRing(h, m, days, now), words = ringWords(at, days, now);
    await call<bool>('alarm', {'n': h * 60 + m, 'text': v[2].isEmpty ? 'Jarvis' : v[2], 'days': [for (final d in days) d % 7 + 1]});
    final until = now.add(patience);
    while (true) {
      final (next, _) = await _nextAlarm(call);
      if (next != null && next.difference(at).inSeconds.abs() < 60) return 'Alarm set for $words, sir.';
      // Another one rings before it, so Android cannot tell about this one.
      if (next != null && next.isBefore(at)) return "I've asked your phone's clock for $words, sir. ${clock(next)} rings before it.";
      if (DateTime.now().isAfter(until)) break;
      await Future.delayed(const Duration(milliseconds: 250));
    }
    return "I asked your phone's clock for $words, sir, but I can't see the alarm there. Please check it.";
  }

  Future<String> _alarmOff(String which, _Call call) async {
    final (before, mine) = await _nextAlarm(call);
    if (before == null) return 'No alarm is set on the phone, sir.';
    if (which == 'next' && mine) {
      return 'The next to ring is a reminder of mine, at ${ringWords(before, const [], DateTime.now())}, sir. Say "cancel my reminder" for that one.';
    }
    final t = which.contains(':') ? [for (final x in which.split(':')) int.parse(x)] : const <int>[];
    if (await call<bool>('unalarm', {'n': t.isEmpty ? (which == 'all' ? -2 : -1) : t[0] * 60 + t[1]}) != true) {
      return "Your phone's clock doesn't let me switch alarms off, sir. Your alarms are on the screen.";
    }
    final until = DateTime.now().add(patience);
    while (DateTime.now().isBefore(until)) {
      await Future.delayed(const Duration(milliseconds: 250));
      final (after, _) = await _nextAlarm(call);
      if (after == null) return 'Done, sir. No alarm is set now.';
      if (after != before) return 'Done, sir. The next to ring is ${ringWords(after, const [], DateTime.now())}.';
    }
    return "I asked your phone's clock to switch it off, sir, but I can't see that it did. Say \"show my alarms\" to check.";
  }
}

String span(int s) => [
      for (final (n, w) in [(s ~/ 3600, 'hour'), (s ~/ 60 % 60, 'minute'), (s % 60, 'second')])
        if (n > 0) '$n $w${n == 1 ? '' : 's'}',
    ].join(' ');
