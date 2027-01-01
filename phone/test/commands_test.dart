// What the phone does by itself, and what it must leave to Jarvis.
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:jarvis/alarm_clock.dart';
import 'package:jarvis/brief.dart';
import 'package:jarvis/commands.dart';
import 'package:jarvis/solo.dart';
import 'package:jarvis/update.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const channel = MethodChannel('jarvis/phone');
  final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;

  test('plain requests are understood', () {
    const cases = {
      'Turn on the torch.': ('torch', 'on'),
      'Jarvis, turn the flashlight off please': ('torch', 'off'),
      'flash light on': ('torch', 'on'),
      'Volume 40': ('volume', '40'),
      'Set the volume to 65 percent.': ('volume', '65'),
      'Can you turn up the volume?': ('louder', '1'),
      'volume down': ('louder', '-1'),
      "What's my phone's battery?": ('battery', ''),
      'How much battery do I have left?': ('battery', ''),
      'Set a timer for 10 minutes.': ('timer', '600'),
      'start a five minute timer': ('timer', '300'),
      'timer for half an hour': ('timer', '1800'),
      'Set a timer for forty-five seconds': ('timer', '45'),
      'Open LinkedIn.': ('open', 'LinkedIn'),
      'open YouTube on my phone': ('open', 'YouTube'),
    };
    cases.forEach((said, want) => expect(parse(said), want, reason: said));
  });

  test('everything else is left to Jarvis', () {
    for (final said in [
      'Open LinkedIn on the laptop', 'turn up the laptop volume', 'What is a flash memory?', 'Set the volume to 400',
      'Remind me in ten minutes to check the oven', 'Set an alarm', 'How do I turn on the torch on an iPhone?',
      'What is the volume of a sphere?', 'Open the report and read it', 'What is battery chemistry?', 'open the downloads folder',
      'Turn on the lights', 'How are you?', 'tell me about the battery in my project',
    ]) {
      expect(parse(said), isNull, reason: said);
    }
    expect(player('play Moonlight Sonata'), isNull);
    expect(player('Next song'), ('player', 'next'));
  });

  final noon = DateTime(2027, 1, 4, 12, 0); // a Monday
  final late = DateTime(2027, 1, 4, 23, 15);

  test('alarms: the time he means', () {
    final cases = <(String, DateTime), (String, String)?>{
      ('Set an alarm for 7 AM.', noon): ('alarm', '07:00||'),
      ('Jarvis, set an alarm for 7:30 p.m. please', noon): ('alarm', '19:30||'),
      ('set an alarm for 7', noon): ('alarm', '19:00||'), // the next 7 o'clock
      ('set an alarm for 7', late): ('alarm', '07:00||'),
      ('wake me up at 7', noon): ('alarm', '07:00||'), // waking is for the morning
      ('Wake me up at six thirty', noon): ('alarm', '06:30||'),
      ('wake me at half past five', late): ('alarm', '05:30||'),
      ('set an alarm for quarter to 7 in the evening', noon): ('alarm', '18:45||'),
      ('set a 6 am alarm', noon): ('alarm', '06:00||'),
      ('set an alarm for 730 tomorrow morning', noon): ('alarm', '07:30||'),
      ('set an alarm for tomorrow at 7', noon): ('alarm', '07:00||'),
      ('set an alarm for 18:45', noon): ('alarm', '18:45||'),
      ('set an alarm for midnight', noon): ('alarm', '00:00||'),
      ('set an alarm for 12 tonight', noon): ('alarm', '00:00||'),
      ('set an alarm for 10 tonight', noon): ('alarm', '22:00||'),
      ('set an alarm for 6 every day', noon): ('alarm', '06:00|1,2,3,4,5,6,7|'),
      ('wake me up at 6:15 on weekdays', noon): ('alarm', '06:15|1,2,3,4,5|'),
      ('set an alarm every Monday and Friday at 8 am', noon): ('alarm', '08:00|1,5|'),
      ('set an alarm for 9 pm to take my medicine', noon): ('alarm', '21:00||take my medicine'),
      ('wake me up in 20 minutes', noon): ('timer', '1200'),
      ('set an alarm in half an hour', noon): ('timer', '1800'),
      // The clock knows no dates: these would ring on the wrong day, so they are reminders.
      ('set an alarm for 3 pm tomorrow', noon): null,
      ('set an alarm for 9 am today', noon): null,
      // Not for the clock, or more than one thing.
      ('set an alarm for 7 and turn on the torch', noon): null,
      ('set an alarm for 25', noon): null,
      ('set an alarm for 7 on the laptop', noon): null,
      ('set an alarm for the 5th of March', noon): null,
      ('wake me up when the match starts', noon): null,
      ('alarm systems for a house', noon): null,
      ('what is an alarm clock', noon): null,
      ('cancel my alarm', noon): ('unalarm', 'next'),
      ('Stop the alarm.', noon): ('unalarm', 'next'),
      ('turn off all my alarms', noon): ('unalarm', 'all'),
      ('delete the 7:30 alarm', noon): ('unalarm', '07:30'),
      ('cancel my alarm for 9 pm', noon): ('unalarm', '21:00'),
      ("when's my next alarm?", noon): ('alarms', 'next'),
      ('what alarms do I have', noon): ('alarms', 'next'),
      ('show my alarms', noon): ('alarms', 'show'),
      ('stop the alarm company from calling', noon): null,
    };
    cases.forEach((said, want) => expect(parse(said.$1, now: said.$2), want, reason: said.$1));
    expect(ringWords(nextRing(7, 0, const [], noon), const [], noon), '7:00 AM tomorrow');
    expect(ringWords(nextRing(8, 0, const [1, 5], noon), const [1, 5], noon), '8:00 AM every Monday and Friday');
    expect(nextRing(8, 0, const [1, 5], noon).weekday, 5);
  });

  test('an alarm is called set only when Android says it will ring', () async {
    Phone.patience = const Duration(milliseconds: 300);
    final now = DateTime.now(), at = nextRing(7, 0, const [], now);
    List? next;
    Map? asked;
    var knows = true;
    messenger.setMockMethodCallHandler(channel, (c) async {
      if (c.method == 'alarm') {
        asked = c.arguments as Map;
        if (knows) next = [at.millisecondsSinceEpoch, 0];
      }
      if (c.method == 'unalarm') {
        next = knows ? null : next;
        return true;
      }
      return c.method == 'next' ? next : true;
    });
    final p = Phone.instance;
    expect(await p.run(('alarm', '07:00||')), startsWith('Alarm set for 7:00 AM'));
    expect([asked!['n'], asked!['text'], asked!['days']], [420, 'Jarvis', isEmpty]);
    expect(await p.run(('alarms', 'next')), contains('7:00 AM'));
    expect(await p.run(('unalarm', 'next')), contains('No alarm is set now'));
    knows = false; // a clock that took nothing
    expect(await p.run(('alarm', '07:00|1,7|tea')), contains("can't see the alarm"));
    expect(asked!['days'], [2, 1]); // Android counts from Sunday
    next = [now.add(const Duration(seconds: 90)).millisecondsSinceEpoch, 1];
    expect(await p.run(('alarm', '${at.hour}:00||')), startsWith("I've asked"));
    expect(await p.run(('unalarm', 'next')), contains('reminder of mine'));
    expect(await p.run(('unalarm', 'all')), contains("can't see that it did"));
    messenger.setMockMethodCallHandler(channel, null);
  });

  test('a model alone cannot claim an alarm it did not set', () {
    for (final s in ["I've set an alarm for 7 AM, sir.", 'Your alarm is set for 7.', 'Alarm set for 7 AM, sir.', 'The reminder has been set, sir.']) {
      expect(claimsAlarm(s), isTrue, reason: s);
    }
    for (final s in ['I can set an alarm if you give me a time, sir.', 'An alarm clock was patented in 1876.']) {
      expect(claimsAlarm(s), isFalse, reason: s);
    }
  });

  test('the brief alone: the same wordings as the laptop', () {
    for (final t in ['Morning brief', 'Good morning Jarvis, give me my morning brief', 'brief me', 'How does my day look?', "today's briefing please"]) {
      expect(asksForBrief(t), isTrue, reason: t);
    }
    for (final t in ['Write a project brief', 'How was your day?', 'briefly explain op-amps', 'What is a briefing document?']) {
      expect(asksForBrief(t), isFalse, reason: t);
    }
  });

  const rss = '<rss><channel><title>Top</title>'
      '<item><title>Rain &amp; wind - The Paper</title><pubDate>Mon, 04 Jan 2027 01:00:00 GMT</pubDate></item>'
      '<item><title>Old one - X</title><pubDate>Mon, 21 Dec 2026 01:00:00 GMT</pubDate></item></channel></rss>';
  final eight = DateTime(2027, 1, 4, 8, 0);
  final plans = {
    'until': '2027-01-10T00:00:00', 'seen': '2027-01-03T21:00:00',
    'events': [
      {'at': '2027-01-04T07:00:00', 'whole': false, 'title': 'Gone'},
      {'at': '2027-01-04T10:00:00', 'whole': false, 'title': 'Lab'},
      {'at': '2027-01-05T10:00:00', 'whole': false, 'title': 'Tomorrow'},
    ],
  };

  test('the brief alone: what is on, the weather and the news', () async {
    final c = MockClient((r) async => r.url.host == 'news.google.com'
        ? http.Response(rss, 200)
        : http.Response('{"current":{"temperature_2m":21.4,"weather_code":2},"daily":{"temperature_2m_max":[28.2],"temperature_2m_min":[16.0],"precipitation_probability_max":[10]}}', 200));
    final said = await brief(place: {'name': 'Pune', 'lat': 18.5, 'lon': 73.8}, plans: plans, at: eight, client: c, battery: (20, false),
        reminders: [{'text': 'Call the bank', 'due_ts': DateTime(2027, 1, 4, 15, 0).millisecondsSinceEpoch ~/ 1000}]);
    expect(said, "Good morning, sir. It's Monday, 4 January, 8:00 AM. It's 21 degrees and partly cloudy in Pune. Today goes from 16 to 28, "
        'with a chance of rain of 10 percent. On your calendar, when I last saw it on Sunday: Lab at 10:00 AM. Reminders: Call the bank at 3:00 PM. '
        'The phone is at 20 percent and not charging.\nIn the news:\n- Rain & wind');
  });

  test('the brief alone: no internet, no calendar, an old calendar', () async {
    final dead = MockClient((r) async => throw http.ClientException('no'));
    final said = await brief(at: eight, client: dead);
    expect(said, contains('nothing noted'));
    expect(said, contains("couldn't reach"));
    expect(plansToday({...plans, 'until': '2027-01-04T00:00:00'}, const [], eight), contains('nothing noted'));
    expect(plansToday({...plans, 'events': [], 'seen': '2027-01-04T07:00:00'}, const [], eight), 'Your calendar is clear.');
  });

  test('an app is opened only when it is really here', () {
    const apps = [('LinkedIn', 'com.linkedin'), ('YouTube', 'yt'), ('YouTube Music', 'ytm'), ('Google Maps', 'maps')];
    expect(appFor('linked in', apps)?.$2, 'com.linkedin');
    expect(appFor('YouTube', apps)?.$2, 'yt');
    expect(appFor('Google Map', apps)?.$2, 'maps');
    expect(appFor('Chrome', apps), isNull);
    expect(appFor('you', apps), isNull);
  });

  test('routines are made from things the phone can do', () {
    final r = routine('When I say movie time, set the volume to 25, turn off the torch and open Netflix.')!;
    expect((r.$1, r.$2), ('make', 'movie time'));
    expect(r.$3, ['set the volume to 25', 'turn off the torch', 'open Netflix']);
    expect(routine('Jarvis, when I say reading time, turn the lights blue and volume 10')?.$1, 'make');
    expect(routine('when I say movie time, order a pizza')?.$1, 'bad');
    expect(routine('when I say volume 25, open Netflix')?.$1, 'taken');
    expect(routine('Forget the movie time routine')?.$2, 'movie time');
    expect(routine('What are my routines?')?.$1, 'list');
    expect(routine('When I say hello people ignore me'), isNull);
    expect(routine('What is a good morning routine?'), isNull);
  });

  test('updates over Wi-Fi: only newer ones, and only when asked', () async {
    expect(newer('3.10.0', '3.9.2'), isTrue);
    expect(newer('3.5.4', '3.5.4'), isFalse);
    expect(newer('3.5.3', '3.5.4'), isFalse);
    expect(newer('rubbish', '3.5.4'), isFalse);
    for (final t in ['Update yourself.', 'Jarvis, update the app please', 'Is there a new version?', 'check for updates']) {
      expect(asksForUpdate(t), isTrue, reason: t);
    }
    for (final t in ['Any updates on the match?', 'update my resume', 'What is new in the news?']) {
      expect(asksForUpdate(t), isFalse, reason: t);
    }
    expect(await Update.instance.run((_) {}), contains('same Wi-Fi')); // no laptop: nothing is fetched
  });

  test('routines made in one sentence', () {
    expect(appFor('YouTube music', const [('YouTube', 'yt'), ('YT Music', 'ytm')])?.$2, 'ytm');
    final r = routine('When I say movie time volume 25, open Netflix')!;
    expect((r.$1, r.$2, r.$3.length), ('make', 'movie time', 2));
    final v = routine('Whenever I say cinema time set the volume to 35, open YouTube and dance on my screen.')!;
    expect((v.$1, v.$2), ('bad', 'cinema time'));
    expect(routine('Whenever I say film time, I want you to open YouTube in my laptop. Set the volume to 35')?.$1, 'bad');
  });

  test('"from now on" is not part of the phrase', () {
    final r = routine('When I say film mode, from now on volume 40, open Netflix')!;
    expect((r.$1, r.$2), ('make', 'film mode'));
    expect(r.$3, ['volume 40', 'open Netflix']);
    expect(routine('From now on when I say film mode, volume 40')?.$2, 'film mode');
  });

  test('a routine is kept, found by its phrase, and forgotten', () async {
    final s = Solo.instance;
    await s.routineReply(('make', 'Movie time', const ['volume 25', 'open Netflix']));
    expect(s.routineFor('Jarvis, movie time!'), ['volume 25', 'open Netflix']);
    expect(s.routineFor('what movie time is it'), isNull);
    expect(await s.routineReply(('list', '', const [])), contains('Movie time'));
    expect(await s.routineReply(('drop', 'movie time', const [])), contains('gone'));
    expect(s.routineFor('movie time'), isNull);
  });

  test('it says what the phone reports, and owns up to a failure', () async {
    messenger.setMockMethodCallHandler(channel, (c) async => switch (c.method) {
          'volume' => 40,
          'battery' => [81, 1],
          'torch' => false,
          'playing' => false,
          _ => throw PlatformException(code: 'phone'),
        });
    final p = Phone.instance;
    expect(await p.run(('volume', '41')), 'Phone volume at 40%, sir.');
    expect(await p.run(('battery', '')), 'The phone is at 81% and charging, sir.');
    expect(await p.run(('torch', 'on')), contains('no torch'));
    expect(await p.run(('player', 'pause')), contains('Nothing is playing'));
    expect(await p.run(('timer', '600')), contains("wouldn't"));
    messenger.setMockMethodCallHandler(channel, null);
    expect(span(5400), '1 hour 30 minutes');
  });

  test('Pilot is for the apps on this phone, and only when asked', () {
    const apps = [('Clock', 'c'), ('WhatsApp', 'w'), ('YouTube', 'y')];
    expect(pilotTask('Open Clock and set an alarm for 7', apps), 'Open Clock and set an alarm for 7');
    expect(pilotTask('Use WhatsApp to tell Asha I am late', apps), isNotNull);
    expect(pilotTask('Pilot, scroll down and like it', apps), 'scroll down and like it');
    expect(pilotTask('open YouTube on my phone and search for lo-fi', apps), 'open YouTube and search for lo-fi');
    expect(pilotTask('On the laptop, open Clock and set an alarm', apps), isNull);
    expect(pilotTask('Open Notepad and write hello', apps), isNull); // not here: the laptop's
    expect(pilotTask('What is a pilot?', apps), isNull);
    expect(pilotTask('Open Clock', apps), isNull);
    expect(allowsPilot('Allow pilot'), isTrue);
  });

  test('Pilot asks for permission instead of pretending', () async {
    var state = 'off';
    messenger.setMockMethodCallHandler(channel, (c) async => c.method == 'pilot' ? state : 'The alarm is set.');
    expect(await Phone.instance.fly('x', 'k'), Phone.needsLeave);
    state = 'none'; // the everyday build has no Pilot in it
    expect(await Phone.instance.fly('x', 'k'), Phone.noPilot);
    state = 'ready';
    expect(await Phone.instance.fly('x', ''), contains('laptop once'));
    expect(await Phone.instance.fly('x', 'k'), 'The alarm is set.');
    messenger.setMockMethodCallHandler(channel, null);
  });

  test('passwords and cards are not kept as facts', () {
    expect(isSecret('bank_password', 'x'), isTrue);
    expect(isSecret('card', '4111 1111 1111 1111'), isTrue);
    expect(isSecret('pin_code', '400001'), isFalse);
    expect(isSecret('score', '8.1'), isFalse);
  });
}
