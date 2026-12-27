// What the phone does by itself, and what it must leave to Jarvis.
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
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
      'Remind me in ten minutes to check the oven', 'Set an alarm for 7', 'How do I turn on the torch on an iPhone?',
      'What is the volume of a sphere?', 'Open the report and read it', 'What is battery chemistry?', 'open the downloads folder',
      'Turn on the lights', 'How are you?', 'tell me about the battery in my project',
    ]) {
      expect(parse(said), isNull, reason: said);
    }
    expect(player('play Moonlight Sonata'), isNull);
    expect(player('Next song'), ('player', 'next'));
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
    expect(isSecret('cgpa', '8.6'), isFalse);
  });
}
