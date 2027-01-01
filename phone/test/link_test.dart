// The lid was shut and he could not talk to Jarvis until every way to the laptop had failed.
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:jarvis/link.dart';
import 'package:jarvis/remote.dart';
import 'package:jarvis/session.dart';
import 'package:jarvis/solo.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('the phone answers alone while it still looks', () async {
    final link = Link.instance..pinnedFp = 'no such laptop';
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(
        const MethodChannel('dev.fluttercommunity.plus/network_info'), (_) async => null);
    Setup.instance.groq = 'x';
    final started = DateTime.now();
    Duration? after;
    try {
      await link.connect(token: '', alone: () {
        after = DateTime.now().difference(started);
        expect(link.mode, LinkMode.solo);
      }).timeout(const Duration(seconds: 15));
    } catch (_) {} // Bluetooth does not exist here
    expect(after, isNotNull);
    expect(after!.inSeconds, lessThan(5));
  });

  // a laptop that woke was noticed almost two minutes later.
  group('the laptop waking is noticed at once', () {
    final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    final link = Link.instance;
    final laptop = Laptop('127.0.0.1', 9, 'fp', 'laptop', '');
    setUp(() {
      HttpOverrides.global = null;
      for (final name in const ['plugins.it_nomads.com/flutter_secure_storage', 'dev.fluttercommunity.plus/network_info', 'jarvis/phone']) {
        messenger.setMockMethodCallHandler(MethodChannel(name), (_) async => null);
      }
      Setup.instance
        ..groq = 'x'
        ..key = const []
        ..brokers = const [];
    });
    tearDown(() => link.finderForTest = null);

    test('while the slower ways are still being tried', () async {
      final mute = await ServerSocket.bind('127.0.0.1', 0); // a relay that never answers: 6 s to give up
      final held = <Socket>[];
      mute.listen(held.add);
      Setup.instance
        ..key = Uint8List(32)
        ..brokers = ['ws://127.0.0.1:${mute.port}'];
      final from = DateTime.now();
      Duration since() => DateTime.now().difference(from);
      link.finderForTest = (_) async {
        await Future<void>.delayed(const Duration(milliseconds: 300));
        return since().inMilliseconds > 1500 ? laptop : null;
      };
      var seen = false;
      final mode = await link.connect(token: '', alone: () {}, seen: () => seen = true);
      expect((mode, seen), (LinkMode.wifi, true));
      expect(since().inMilliseconds, lessThan(3500));
      for (final h in held) {
        h.destroy();
      }
      await mute.close();
    });

    test('between tries, even while he is being answered', () async {
      var awake = false;
      link.finderForTest = (_) async {
        await Future<void>.delayed(const Duration(milliseconds: 100));
        return awake ? laptop : null;
      };
      final s = Session();
      addTearDown(s.dispose);
      s.start();
      await Future<void>.delayed(const Duration(milliseconds: 1500));
      expect(s.link, LinkMode.solo);
      s.busy = true; // an answer in progress must finish on the phone
      awake = true;
      await Future<void>.delayed(const Duration(milliseconds: 1600));
      expect((s.link, s.laptopNote), (LinkMode.solo, 'Laptop awake, joining it'));
      s.busy = false;
      final from = DateTime.now();
      while (s.link == LinkMode.solo && DateTime.now().difference(from).inSeconds < 5) {
        await Future<void>.delayed(const Duration(milliseconds: 50));
      }
      expect(s.link, isNot(LinkMode.solo));
      expect(DateTime.now().difference(from).inMilliseconds, lessThan(1500));
    });
  });

  test('alone, he never says the lights did something', () {
    for (final t in ['Let the lights follow the screen.', 'follow the music', 'Make the LEDs follow the screen']) {
      expect(laptopOnly(t), true, reason: t);
    }
    for (final t in ['What is an LED strip?', 'Play some music', 'How do lights follow a script in theatre?', 'Turn on the lights']) {
      expect(laptopOnly(t), false, reason: t);
    }
    expect(falseClaim('Cinema mode is now active, sir. The LEDs will respond to the video.'), true);
    expect(falseClaim('Cinema mode is already active, sir; the LEDs will continue.'), true);
    expect(falseClaim("I've set the lights to blue, sir."), true);
    // he was told these, and nothing had happened.
    expect(falseClaim('The lights have been changed, sir. It is 9:15 PM.'), true);
    expect(falseClaim('The WhatsApp window is now open, sir.'), true);
    for (final t in ['An LED is on when current flows through it, sir.', "I can't change the lights from here, sir.", 'Stockholm is the capital of Sweden, sir.']) {
      expect(falseClaim(t), false, reason: t);
    }
  });
}
