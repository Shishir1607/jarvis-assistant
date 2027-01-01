// brief.dart: "morning brief" while the laptop is away: the day, the weather, what is on, the headlines.
// The same parts in the same order as tools/briefing.py, all asked at once, and no model words it. The
// calendar and the town are what the laptop left here at the last connection (interfaces/sync.py). A
// part that does not answer is left out. The idea is Open Ultron's morning brief (Apache 2.0,
// github.com/codeWithNitish01/OpenUltron); the code is Jarvis's own.
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

import 'alarm_clock.dart' show clock;

const _lead = r"^\W*(?:(?:hey|ok|okay) )?(?:jarvis\W+)?(?:good (?:morning|afternoon|evening)\W+(?:jarvis\W+)?(?:and )?)?(?:please )?(?:(?:can|could|will) you )?(?:please )?";
final _ask = RegExp(
    '$_lead(?:(?:give me|read me|read|tell me|start|do|play|what(?:\'s|s| is)|i want|let\'?s have) )?(?:me )?(?:'
    "(?:my |the |a |today'?s )?(?:morning |daily |evening |day'?s |today'?s |news and weather )?(?:brief|briefing|round-?up)(?: (?:for )?(?:today|the day|this morning))?"
    '|brief me(?: (?:on|for|about) (?:today|the day|my day))?'
    '|(?:how|what) (?:does|is|will) my day (?:look(?:ing)?|be)(?: like)?(?: today)?)(?: please| now| jarvis| sir)*\\W*\$',
    caseSensitive: false);

/// The same wordings as briefing.wanted on the laptop (a test holds the same list).
bool asksForBrief(String text) => text.length <= 100 && _ask.hasMatch(text.trim());

const _sky = {
  0: 'clear', 1: 'mostly clear', 2: 'partly cloudy', 3: 'overcast', 45: 'foggy', 48: 'foggy', 51: 'drizzling', 53: 'drizzling',
  55: 'drizzling', 61: 'raining lightly', 63: 'raining', 65: 'raining hard', 71: 'snowing lightly', 73: 'snowing', 75: 'snowing hard',
  80: 'showery', 81: 'showery', 82: 'raining very hard', 95: 'stormy', 96: 'stormy with hail', 99: 'stormy with hail',
};
const _days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const _months = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const _wait = Duration(seconds: 9);

Future<String> _weather(http.Client c, Map? place) async {
  if (place == null || place['lat'] is! num || place['lon'] is! num) return '';
  final r = await c.get(Uri.https('api.open-meteo.com', '/v1/forecast', {
    'latitude': '${place['lat']}', 'longitude': '${place['lon']}', 'timezone': 'auto', 'forecast_days': '1',
    'current': 'temperature_2m,weather_code', 'daily': 'temperature_2m_max,temperature_2m_min,precipitation_probability_max',
  }));
  if (r.statusCode != 200) return '';
  final got = jsonDecode(r.body) as Map, now = got['current'] as Map, day = got['daily'] as Map;
  final t = (now['temperature_2m'] as num).round();
  return "It's $t degree${t.abs() == 1 ? '' : 's'} and ${_sky[now['weather_code']] ?? 'mixed'} in ${place['name']}. "
      'Today goes from ${(day['temperature_2m_min'][0] as num).round()} to ${(day['temperature_2m_max'][0] as num).round()}, '
      'with a chance of rain of ${day['precipitation_probability_max'][0] ?? 0} percent.';
}

String _text(String s) => s
    .replaceAll(RegExp(r'<!\[CDATA\[|\]\]>'), '')
    .replaceAll('&quot;', '"').replaceAll(RegExp('&#0?39;|&apos;'), "'")
    .replaceAll('&lt;', '<').replaceAll('&gt;', '>').replaceAll('&amp;', '&')
    .trim();

/// The first three headlines of a Google News page that are no more than two days old.
List<String> headlines(String rss, DateTime now) {
  final out = <String>[];
  for (final m in RegExp(r'<item>(.*?)</item>', dotAll: true).allMatches(rss)) {
    final title = RegExp(r'<title>(.*?)</title>', dotAll: true).firstMatch(m[1]!)?[1];
    final when = RegExp(r'<pubDate>(.*?)</pubDate>').firstMatch(m[1]!)?[1];
    try {
      if (title == null || now.toUtc().difference(HttpDate.parse(when!.trim())).inHours >= 48) continue;
    } catch (_) {
      continue;
    }
    out.add(_text(title).replaceFirst(RegExp(r'\s+-\s+[^-]+$'), ''));
    if (out.length == 3) break;
  }
  return out;
}

Future<String> _news(http.Client c, DateTime now) async {
  final r = await c.get(Uri.parse('https://news.google.com/rss?hl=en-IN&gl=IN&ceid=IN:en'));
  final got = r.statusCode == 200 ? headlines(utf8.decode(r.bodyBytes, allowMalformed: true), now) : const <String>[];
  return got.isEmpty ? '' : 'In the news:\n${got.map((t) => '- $t').join('\n')}';
}

/// The calendar as the laptop last left it, and the reminders that ring on this phone.
String plansToday(Map? plans, List reminders, DateTime now) {
  final end = DateTime(now.year, now.month, now.day + 1), parts = <String>[];
  final until = DateTime.tryParse('${plans?['until']}'), seen = DateTime.tryParse('${plans?['seen']}');
  if (until != null && seen != null && !until.isBefore(end)) {
    final on = <String>[];
    for (final e in plans!['events'] as List? ?? const []) {
      final at = DateTime.tryParse('${e['at']}'), whole = e['whole'] == true;
      if (at == null || !at.isBefore(end) || (whole ? at.isBefore(DateTime(now.year, now.month, now.day)) : at.isBefore(now))) continue;
      on.add('${e['title']}${whole ? ', all day' : ' at ${clock(at)}'}');
    }
    // It may have changed since, so an old look says how old it is.
    final old = seen.isBefore(DateTime(now.year, now.month, now.day)) ? ', when I last saw it on ${_days[seen.weekday - 1]}' : '';
    parts.add(on.isEmpty
        ? (old.isEmpty ? 'Your calendar is clear.' : 'Your calendar was clear for today$old.')
        : 'On your calendar$old: ${on.take(4).join('; ')}.');
  }
  final due = [
    for (final r in reminders)
      if (r is Map && r['due_ts'] is int) (DateTime.fromMillisecondsSinceEpoch((r['due_ts'] as int) * 1000), '${r['text']}'),
  ].where((r) => r.$1.isAfter(now) && r.$1.isBefore(end)).toList()
    ..sort((a, b) => a.$1.compareTo(b.$1));
  if (due.isNotEmpty) parts.add('Reminders: ${due.take(4).map((r) => '${r.$2} at ${clock(r.$1)}').join('; ')}.');
  return parts.isEmpty ? "I have nothing noted for the rest of today." : parts.join(' ');
}

/// [battery] is (percent, charging) or null.
Future<String> brief({Map? place, Map? plans, List reminders = const [], (int, bool)? battery, http.Client? client, DateTime? at}) async {
  final now = at ?? DateTime.now(), c = client ?? http.Client();
  Future<String> part(Future<String> f) => f.timeout(_wait).catchError((_) => '');
  try {
    final got = await Future.wait([part(_weather(c, place)), part(_news(c, now))]);
    final hello = now.hour < 12 ? 'morning' : now.hour < 17 ? 'afternoon' : 'evening';
    final low = battery != null && !battery.$2 && battery.$1 < 30 ? 'The phone is at ${battery.$1} percent and not charging.' : '';
    final say = [
      "Good $hello, sir. It's ${_days[now.weekday - 1]}, ${now.day} ${_months[now.month - 1]}, ${clock(now)}.",
      got[0], plansToday(plans, reminders, now), low,
      if (got[0].isEmpty && got[1].isEmpty) "I couldn't reach the weather or the news just now.",
    ].where((s) => s.isNotEmpty).join(' ');
    return got[1].isEmpty ? say : '$say\n${got[1]}';
  } finally {
    if (client == null) c.close();
  }
}
