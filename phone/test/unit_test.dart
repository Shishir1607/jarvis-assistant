// The phone's tests: alarms, Bluetooth framing, what is read aloud, how Jarvis is drawn,
// and that nothing on the screen overlaps.
import 'dart:convert';
import 'dart:io';
import 'dart:ui' show PictureRecorder;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:jarvis/alarms.dart';
import 'package:jarvis/home.dart';
import 'package:jarvis/link.dart';
import 'package:jarvis/reactor.dart';
import 'package:jarvis/session.dart';
import 'package:jarvis/smooth.dart';
import 'package:jarvis/theme.dart';
import 'package:jarvis/voice.dart';
import 'package:jarvis/words.dart';

void main() {
  group('alarms', () {
    test('a server row becomes an absolute-time alarm', () {
      final a = ReminderAlarm.fromJson(
          {'id': 7, 'text': 'Call the shop', 'due_ts': 1793557904, 'done': false});
      expect(a, isNotNull);
      expect(a!.id, 7);
      expect(a.text, 'Call the shop');
      expect(a.dueMs, 1793557904000);
    });

    test('rows without an id or a time are ignored, not guessed', () {
      expect(ReminderAlarm.fromJson({'text': 'x', 'due_ts': 5}), isNull);
      expect(ReminderAlarm.fromJson({'id': 1, 'text': 'x'}), isNull);
      expect(ReminderAlarm.fromJson('nonsense'), isNull);
    });
  });

  group('Bluetooth framing', () {
    test('a rupee sign split across two chunks arrives intact', () async {
      final ble = BleLink();
      final got = <String>[];
      final sub = ble.chat.listen(got.add);
      final bytes = utf8.encode(
          '${jsonEncode({'t': 'ws', 'data': {'type': 'token', 'text': 'Wipro is at ₹1,320.00, sir.'}})}\n');
      final cut = bytes.indexOf(0xE2) + 1;
      ble.receiveForTest(bytes.sublist(0, cut));
      ble.receiveForTest(bytes.sublist(cut));
      await Future<void>.delayed(Duration.zero);
      expect(got, hasLength(1));
      expect(jsonDecode(got.single)['text'], 'Wipro is at ₹1,320.00, sir.');
      await sub.cancel();
    });

    test('two messages in one chunk, and one message over many chunks', () async {
      final ble = BleLink();
      final got = <String>[];
      final sub = ble.chat.listen(got.add);
      final a = '${jsonEncode({'t': 'ws', 'data': {'type': 'token', 'text': 'Good '}})}\n';
      final b = '${jsonEncode({'t': 'ws', 'data': {'type': 'token', 'text': 'morning, sir.'}})}\n';
      ble.receiveForTest(utf8.encode(a + b));
      final c = utf8.encode('${jsonEncode({'t': 'ws', 'data': {'type': 'done'}})}\n');
      for (var i = 0; i < c.length; i += 7) {
        ble.receiveForTest(c.sublist(i, (i + 7).clamp(0, c.length)));
      }
      await Future<void>.delayed(Duration.zero);
      expect(got.map((s) => jsonDecode(s)['type']).toList(), ['token', 'token', 'done']);
      await sub.cancel();
    });
  });

  group('speech cleanup', () {
    test('markdown and links are not read out', () {
      expect(speakable('**Two** openings at [Acme](https://nvidia.com/x) — see https://a.b/c'),
          'Two openings at Acme — see the link on screen.');
    });

    test('code and tables are skipped', () {
      expect(speakable('Here:\n```c\nint x = 1;\n```\nDone.'), 'Here: Done.');
      expect(speakable('| a | b |\n|---|---|\nTotal ₹500'), 'Total ₹500.');
      expect(speakable('Start\n```python\nprint(1)'), 'Start.');
    });

    test('code split across stream chunks is never spoken', () {
      const reply = 'Here is the pair.\n\n```verilog\nmodule a;\n  initial \$finish;\nendmodule\n```\n\nRun it. Say the word.';
      for (final size in [1, 2, 3, 7, 1000]) {
        final f = CodeFilter();
        var out = '';
        for (var i = 0; i < reply.length; i += size) {
          out += f.push(reply.substring(i, i + size > reply.length ? reply.length : i + size));
        }
        out += f.push('', flush: true);
        expect(out.contains('module'), isFalse, reason: 'size \$size');
        expect(out.contains('finish'), isFalse);
        expect(out.contains('Here is the pair'), isTrue);
        expect(out.contains('Run it'), isTrue);
        expect(f.saw, isTrue);
      }
    });

    test('list markers go, the words stay', () {
      expect(speakable('- Dr. Rao\n- Dr. Iyer'), 'Dr. Rao. Dr. Iyer.');
    });
  });

  group('Jarvis, drawn', () {
    for (final (name, state, shape) in const [
      ('idle', HudState.idle, 'home'),
      ('listening', HudState.listening, 'home'),
      ('thinking', HudState.thinking, 'home'),
      ('speaking', HudState.speaking, 'home'),
      ('offline', HudState.offline, 'home'),
      ('chip', HudState.speaking, 'chip'),
      ('globe', HudState.speaking, 'globe'),
      ('slides', HudState.speaking, 'slides'),
      ('smile', HudState.speaking, 'smile'),
    ]) {
      testWidgets(name, (t) async {
        await t.binding.setSurfaceSize(const Size(360, 360));
        await t.pumpWidget(MaterialApp(
          theme: jarvisTheme(),
          home: Scaffold(
            body: Stack(children: [
              const Positioned.fill(child: Dust()),
              Center(child: Reactor(state: state, level: ValueNotifier(0.12), size: 340, shape: shape)),
            ]),
          ),
        ));
        for (var i = 0; i < 130; i++) {
          await t.pump(const Duration(milliseconds: 16));
        }
        await expectLater(find.byType(Scaffold), matchesGoldenFile('goldens/jarvis_$name.png'));
      });
    }

    test('smooth or still, never a few frames a second', () {
      // "it is moving 1 frame per second"
      expect(frameGap(busy: true, visible: true, resting: false), 0);
      expect(frameGap(busy: false, visible: true, resting: false), 28);     // 30 a second
      expect(frameGap(busy: false, visible: true, resting: true), null);
      expect(frameGap(busy: true, visible: false, resting: false), null);
    });

    test('a picture takes little time to work out', () {
      final l = Light();
      void draw(int n) {
        for (var i = 0; i < n; i++) {
          l.step(.016, 1, HudState.speaking, 0);
          final rec = PictureRecorder();
          l.paint(Canvas(rec), 140);
          rec.endRecording().dispose();
        }
      }

      draw(200);
      final w = Stopwatch()..start();
      draw(200);
      final ms = w.elapsedMicroseconds / 200000;
      // ignore: avoid_print
      print('one picture: ${ms.toStringAsFixed(2)} ms');
      expect(ms, lessThan(2));                                              // it was 3 on a laptop
      l.dispose();
    });

    test('a phone at 50 to 84 a second keeps every line', () {
      final k = Keeper();
      for (final (fps, busy) in [(29.7, false), (38.3, false), (77.1, true), (50.7, false), (83.6, true), (59.5, true),
          (59.1, true), (58.3, false), (52.7, true)]) {
        k.look(fps, busy);
        expect(k.level, 0);
      }
    });

    test('a phone that cannot keep up gets less, and gets it back', () {
      final k = Keeper()..look(1, true);                                    // 1 a second: at once
      expect(k.level, 3);
      for (var i = 0; i < 60; i++) {
        k.look(60, true);
      }
      expect(k.level, 0);
      k.look(30, true);
      expect(k.level, 0);                                                   // one slow moment is nothing
      k.look(30, true);
      expect(k.level, 1);                                                   // twice running: the glow goes first
      // Slow only with the glow: it must settle, not blink on and off.
      var changes = 0, was = k.level;
      for (var i = 0; i < 240; i++) {                                       // ten minutes
        k.look(k.level == 0 ? 30 : 60, true);
        if (k.level != was) changes++;
        was = k.level;
      }
      expect(changes, lessThan(16));
    });

    test('the version in the report is the real one', () {
      expect(File('pubspec.yaml').readAsStringSync(), contains('version: $kVersion+'));
    });

    testWidgets('left alone he comes to rest, and a touch wakes him', (t) async {
      await t.pumpWidget(MaterialApp(
          home: Reactor(state: HudState.idle, level: ValueNotifier(0), size: 200)));
      var drawn = 0;
      t.widget<CustomPaint>(find.descendant(of: find.byType(Reactor), matching: find.byType(CustomPaint)))
          .painter!
          .addListener(() => drawn++);
      Future<int> inOneSecond() async {
        drawn = 0;
        for (var i = 0; i < 60; i++) {
          await t.pump(const Duration(microseconds: 16667));
        }
        return drawn;
      }

      await t.pump(const Duration(seconds: 3));
      expect(await inOneSecond(), inInclusiveRange(28, 61));                // steady, never 6 a second
      for (var i = 0; i < 70 * 34; i++) {
        await t.pump(const Duration(milliseconds: 30));
      }
      expect(await inOneSecond(), 0);
      await t.tapAt(const Offset(5, 5));
      expect(await inOneSecond(), greaterThan(27));
      await t.pumpWidget(const SizedBox());
    });
  });

  // "check for overlaps, both in phone and laptop".
  test('each headline is said on its own, with a pause before it', () {
    // "there is no break in between 2 points while it's telling it"
    final c = Cutter();
    final got = <Piece>[
      for (final bit in ['- Fog shuts Delhi\n- Mine PIL in', ' court\n', '- Hasina plans to return home on Saturday, her aide says'])
        ...c.push(bit),
      ...c.push('', last: true),
    ];
    expect(got.map((p) => p.text), ['Fog shuts Delhi.', 'Mine PIL in court.', 'Hasina plans to return home on Saturday, her aide says.']);
    expect(got.map((p) => p.pause), [false, true, true]);
    final n = (Cutter()..reset()).push('Steps:\n1. Open it\n2. Press save\n', last: true);
    expect(n.map((p) => p.text), ['Steps:', '1. Open it.', '2. Press save.']);
    final prose = Cutter().push('Good morning, sir. It is nine. Dr. Rao called about the lab.', last: true);
    expect(prose.any((p) => p.pause), isFalse);
  });

  group('nothing overlaps', () {
    final long = List.filled(30, 'The sweep must be linear, sir, or the peak smears.').join(' ');
    for (final size in const [Size(320, 568), Size(360, 640), Size(412, 915), Size(800, 360)]) {
      for (final (name, heard, caption) in [
        ('start', '', ''),
        ('short', 'What is on today', 'You have the dentist at 10:30 AM, sir.'),
        ('long', long, long),
      ]) {
        testWidgets('$name ${size.width.toInt()}x${size.height.toInt()}', (t) async {
          await t.binding.setSurfaceSize(size);
          await t.pumpWidget(MaterialApp(
            theme: jarvisTheme(),
            home: Scaffold(
              body: HomeLayout(
                top: const SizedBox(key: Key('top'), height: 54, width: double.infinity),
                jarvis: (s) => SizedBox.square(key: const Key('jarvis'), dimension: s),
                words: Words(key: const Key('words'), heard: heard, caption: caption, error: 'No laptop found', onDetails: () {}),
                bottom: const SizedBox(key: Key('bottom'), height: 98, width: double.infinity),
              ),
            ),
          ));
          expect(t.takeException(), isNull);                                  // no overflow stripes
          final r = [for (final k in ['top', 'jarvis', 'words', 'bottom']) t.getRect(find.byKey(Key(k)))];
          for (var i = 0; i < 3; i++) {
            expect(r[i].bottom, lessThanOrEqualTo(r[i + 1].top + .01));
          }
          expect(r[1].width, greaterThan(60));
          expect(r[3].bottom, lessThanOrEqualTo(size.height + .01));
        });
      }
    }
  });

  test('the light becomes what he is talking about', () {
    expect(topicOf('remind me', "Done, sir. I'll remind you at 10:30 AM."), '10:30');
    expect(topicOf('weather today', 'It is 27.4°C and clear'), '27°');
    expect(topicOf('price of gold', 'Gold is ₹12,450, sir.'), '₹12,450');
    expect(topicOf('news', 'The top story'), 'globe');
    expect(topicOf('what is life', '42, at 5:30'), 'home');
  });

  test("off screen, the laptop is looked for every 5 minutes, not every 10 s", () {
    expect(Session.retryWait(10000, false, false), 10000);
    expect(Session.retryWait(1000, true, false), 300000);
    expect(Session.retryWait(1000, true, true), 1000);     // a reply was cut off
  });
}
