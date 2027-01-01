// alarm_clock.dart: alarms by voice, in the phone's own Clock app. It reads the words only; no model,
// no internet and no laptop needed. What it cannot read for certain is left to Jarvis (null).
// The idea is from Open Ultron (Apache 2.0, github.com/codeWithNitish01/OpenUltron); the code is Jarvis's own.

const _lead = r"^(?:(?:hey|ok|okay)[ ,]+)?(?:jarvis[ ,.!]+)?(?:(?:can|could|will|would) you )?(?:please )?";
RegExp _i(String s) => RegExp(s, caseSensitive: false);

const _hours = {
  'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10, 'eleven': 11, 'twelve': 12,
};
const _mins = {'ten': 10, 'fifteen': 15, 'twenty': 20, 'thirty': 30, 'forty': 40, 'forty five': 45, 'forty-five': 45, 'fifty': 50};
const _dayNames = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];

final _set = _i(_lead + r"(?:(?:set|make|create|put|add|give me|start)(?: me)?(?: up)? (?:an? |the |my |another )?(.{0,24}?)\b ?alarm(?: clock)?|(alarm)|(wake me)(?: up)?)\b[ ,]*(.*)$");
final _off = _i(_lead + r"(?:cancel|delete|remove|stop|dismiss|clear|(?:turn|switch) off) (all )?(?:of )?(?:the |my )?(.{0,24}?)\b ?alarm(s)?\b[ ,]*(.*)$");
final _tell = _i(_lead + r"(?:(?:when(?:'s| is)|what(?:'s| is)|what time is) (?:my|the) (?:next )?alarm(?: set)?(?: for| at)?|(?:what|which) alarms (?:do i have|have i(?: got)?|are (?:set|on))(?: set| on)?|do i have (?:an|any) alarms?(?: set| on)?|(?:is|are) (?:my|the|any) alarms? (?:set|on))(?: on (?:my|the) phone)?\W*$");
final _show = _i(_lead + r"(?:show|open|list)(?: me)? (?:all )?(?:my |the )?alarms(?: on (?:my|the) phone)?\W*$");

final _hour = '(?:\\d{1,2}|${_hours.keys.join('|')})';
final _past = _i('^(half|quarter) (past|to) ($_hour)\\b');
final _time = _i('^($_hour)(?:[:. ]?(\\d{2})(?!\\d)| (forty[- ]five|${_mins.keys.where((k) => !k.contains('five')).join('|')}))?(?: ?o\'? ?clock)?(?: ?(a\\.?m\\b\\.?|p\\.?m\\b\\.?))?(?![\\w%])');
final _inA = _i(r'^(?:in|after) (\d{1,3}|an?|one|two|three|five|ten|fifteen|twenty|thirty|forty|forty[- ]five|half an) (minutes?|mins?|hours?|hrs?)\b(?: from now)?');
final _every = _i(r'^(?:(every ?day|daily|each day|every morning|every night|every evening)|(?:every |on |each )?(weekdays?|weekends?)|(?:every|each) ((?:(?:mon|tues|wednes|thurs|fri|satur|sun)day(?:s)?(?:, and |, | and )?)+))\b');
final _filler = _i(r'^(?:at|for|on my phone|in my phone|on the phone|on|by|please|sir|jarvis|from|me)\b');
final _name = _i(r'^(?:to|called|named|labell?ed|saying) (.{2,40})$');

/// What he said about the time: hour and minute, the half of the day if he gave it, the days, the label.
class _Said {
  int? h, m;
  String half = ''; // am | pm | night
  String day = ''; // today | tomorrow
  List<int> days = []; // repeats, Monday = 1
  String label = '';
  int seconds = 0; // "in twenty minutes"
}

/// Read [s] word group by word group; null when anything is left that is not understood.
_Said? _read(String s) {
  final got = _Said();
  s = s.trim();
  while (s.replaceAll(RegExp(r'[\s,.!?]+'), '').isNotEmpty) {
    s = s.replaceFirst(RegExp(r'^[\s,.!?]+'), '');
    Match? m;
    if ((m = _inA.firstMatch(s)) != null && got.h == null && got.seconds == 0) {
      final w = m![1]!.toLowerCase();
      final n = w == 'half an' ? 0.5 : w.startsWith('a') ? 1.0 : (int.tryParse(w) ?? _mins[w] ?? _hours[w] ?? 0).toDouble();
      got.seconds = (n * (m[2]!.toLowerCase().startsWith('h') ? 3600 : 60)).round();
      if (got.seconds == 0) return null;
    } else if ((m = _i(r'^(?:(?:in|on) the |this )?(morning|afternoon|evening)\b|^(?:at )?(night)\b|^(tonight)\b').firstMatch(s)) != null && got.half.isEmpty) {
      got.half = m![1] == null ? 'night' : m[1]!.toLowerCase() == 'morning' ? 'am' : 'pm';
      if (m[3] != null) got.day = 'today';
    } else if ((m = _i(r'^(today|tomorrow)\b').firstMatch(s)) != null && got.day.isEmpty) {
      got.day = m![1]!.toLowerCase();
    } else if ((m = _every.firstMatch(s)) != null && got.days.isEmpty) {
      final all = (m![1] ?? '').toLowerCase(), part = (m[2] ?? '').toLowerCase(), named = (m[3] ?? '').toLowerCase();
      if (all.contains('morning') && got.half.isEmpty) got.half = 'am';
      if (RegExp('night|evening').hasMatch(all) && got.half.isEmpty) got.half = 'pm';
      got.days = all.isNotEmpty
          ? [1, 2, 3, 4, 5, 6, 7]
          : part.isNotEmpty ? (part.startsWith('weekd') ? [1, 2, 3, 4, 5] : [6, 7])
          : [for (var d = 0; d < 7; d++) if (named.contains(_dayNames[d])) d + 1];
    } else if (got.h == null && got.seconds == 0 && (m = _i(r'^(noon|midday|midnight)\b').firstMatch(s)) != null) {
      final night = m![1]!.toLowerCase() == 'midnight';
      got
        ..h = 12
        ..m = 0
        ..half = night ? 'am' : 'pm';
    } else if (got.h == null && got.seconds == 0 && (m = _past.firstMatch(s)) != null) {
      final h = _hours[m![3]!.toLowerCase()] ?? int.parse(m[3]!);
      if (h < 1 || h > 12) return null;
      final to = m[2]!.toLowerCase() == 'to';
      got
        ..h = to ? (h == 1 ? 12 : h - 1) : h
        ..m = m[1]!.toLowerCase() == 'half' ? 30 : to ? 45 : 15;
    } else if (got.h == null && got.seconds == 0 && (m = _time.firstMatch(s)) != null) {
      got.h = _hours[m![1]!.toLowerCase()] ?? int.parse(m[1]!);
      got.m = m[2] != null ? int.parse(m[2]!) : _mins[m[3]?.toLowerCase()] ?? 0;
      if (got.h! > 23 || got.m! > 59) return null;
      if (m[4] != null) got.half = m[4]!.toLowerCase().startsWith('a') ? 'am' : 'pm';
    } else if ((m = _name.firstMatch(s)) != null) {
      // Two requests in one sentence, or a label that holds the time: Jarvis's to sort out.
      if (_i(r'\b(?:and|then|at \d|alarm)\b').hasMatch(m![1]!)) return null;
      got.label = m[1]!.replaceAll(RegExp(r'[ .!?]+$'), '');
    } else if ((m = _filler.firstMatch(s)) == null) {
      return null;
    }
    s = s.substring(m!.end);
  }
  return got;
}

/// The hour of the day, 0 to 23. With no "am" or "pm": the morning for 4 to 11 when [morning], else the next to come.
int _hourOf(_Said t, DateTime now, {required bool morning}) {
  final h = t.h!, half = h % 12;
  if (h == 0 || h > 12) return h;
  if (t.half == 'am') return half;
  if (t.half == 'pm') return half + 12;
  if (t.half == 'night') return h == 12 || h < 4 ? half : half + 12;
  if (morning) return h >= 4 && h < 12 ? h : half + 12;
  bool ahead(int x) => x * 60 + t.m! > now.hour * 60 + now.minute;
  return ahead(half) ? half : ahead(half + 12) ? half + 12 : half;
}

String _hm(int h, int m) => '${'$h'.padLeft(2, '0')}:${'$m'.padLeft(2, '0')}';

/// ('alarm', 'HH:MM|days|label'), ('timer', seconds), ('unalarm', 'next' | 'all' | 'HH:MM'), ('alarms', 'next' | 'show'), or null.
(String, String)? alarm(String text, {DateTime? now}) {
  text = text.trim();
  now ??= DateTime.now();
  if (_show.hasMatch(text)) return ('alarms', 'show');
  if (_tell.hasMatch(text)) return ('alarms', 'next');
  final o = _off.firstMatch(text);
  if (o != null) {
    final t = _read('${_i(r'^next$').hasMatch(o[2]!) ? '' : o[2]} ${o[4]}');
    if (t == null || t.seconds > 0 || t.label.isNotEmpty || t.day.isNotEmpty || t.days.isNotEmpty) return null;
    if (t.h != null) return o[1] != null ? null : ('unalarm', _hm(_hourOf(t, now, morning: true), t.m!));
    return ('unalarm', o[1] != null || o[3] != null ? 'all' : 'next');
  }
  final s = _set.firstMatch(text);
  if (s == null) return null;
  final t = _read('${s[1] ?? ''} ${s[4] ?? ''}');
  if (t == null) return null;
  if (t.seconds > 0) return t.days.isEmpty && t.day.isEmpty && t.seconds <= 86400 ? ('timer', '${t.seconds}') : null;
  if (t.h == null) return null;
  if (t.days.isNotEmpty && t.day.isNotEmpty) return null;
  final h = _hourOf(t, now, morning: s[3] != null || t.days.isNotEmpty || t.day == 'tomorrow');
  // The Clock app knows no dates, only "the next time it is 7:00". If that is not the day he said, a
  // reminder (which has a date, and rings as an alarm) is the right thing: Jarvis's.
  if (t.days.isEmpty) {
    final next = nextRing(h, t.m!, const [], now), today = next.day == now.day;
    if ((t.day == 'today' && !today && !(t.half == 'night' && h < 4)) || (t.day == 'tomorrow' && today)) return null;
  }
  return ('alarm', '${_hm(h, t.m!)}|${t.days.join(',')}|${t.label}');
}

/// When an alarm at [h]:[m] first rings after [now]; [days] are the days it repeats on.
DateTime nextRing(int h, int m, List<int> days, DateTime now) {
  for (var i = 0; i < 8; i++) {
    final at = DateTime(now.year, now.month, now.day + i, h, m);
    if (at.isAfter(now) && (days.isEmpty || days.contains(at.weekday))) return at;
  }
  return DateTime(now.year, now.month, now.day + 1, h, m);
}

const _long = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

String clock(DateTime t) => '${t.hour % 12 == 0 ? 12 : t.hour % 12}:${'${t.minute}'.padLeft(2, '0')} ${t.hour < 12 ? 'AM' : 'PM'}';

/// "7:00 AM tomorrow", "7:00 AM every weekday".
String ringWords(DateTime at, List<int> days, DateTime now) {
  if (days.isNotEmpty) {
    final d = days.join();
    return '${clock(at)} ${d == '1234567' ? 'every day' : d == '12345' ? 'every weekday' : d == '67' ? 'every weekend' : 'every ${[for (final x in days) _long[x - 1]].join(' and ')}'}';
  }
  final gap = DateTime(at.year, at.month, at.day).difference(DateTime(now.year, now.month, now.day)).inHours;
  return '${clock(at)} ${gap < 12 ? 'today' : gap < 36 ? 'tomorrow' : 'on ${_long[at.weekday - 1]}'}';
}
