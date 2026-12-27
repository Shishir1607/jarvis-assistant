// Opt-in live integration checks against a running laptop server (skipped unless
// JARVIS_TOKEN / JARVIS_FP / JARVIS_AUDIO_DIR are set in the environment).
import 'dart:io';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:jarvis/api.dart';
import 'package:jarvis/link.dart';
import 'package:jarvis/session.dart';

void main() {
  final env = Platform.environment;
  final token = env['JARVIS_TOKEN'], fp = env['JARVIS_FP'], dir = env['JARVIS_AUDIO_DIR'];
  TestWidgetsFlutterBinding.ensureInitialized();

  setUp(() {
    HttpOverrides.global = null;
    FlutterSecureStorage.setMockInitialValues({'token': token ?? '', 'fp': fp ?? ''});
  });

  test('brief, history and speech come back from the laptop', () async {
    expect(await Api.instance.loadToken(), isNotEmpty);
    final brief = await Api.instance.brief();
    expect(brief['screen'], isA<String>());
    expect(await Api.instance.history(), isA<List>());
    final mp3 = await Api.instance.speak('Systems nominal.');
    expect(mp3!.length, greaterThan(2000));
  }, skip: token == null);

  test('a wrong token is refused and reported', () async {
    FlutterSecureStorage.setMockInitialValues({'token': 'wrong'});
    final api = Api.instance;
    await api.forget();
    var told = false;
    api.onUnauthorised = () => told = true;
    await expectLater(api.brief(), throwsA(isA<Unauthorised>()));
    expect(told, isTrue);
  }, skip: token == null);

  test('a full chat turn over the socket', () async {
    await Api.instance.forget();
    FlutterSecureStorage.setMockInitialValues({'token': token!});
    await Api.instance.loadToken();
    final s = Session()..muted = true;
    s.start();
    for (var i = 0; i < 100 && !s.connected; i++) {
      await Future.delayed(const Duration(milliseconds: 100));
    }
    expect(s.connected, isTrue, reason: 'socket never opened');
    s.send('Reply with exactly one word: ready');
    expect(s.busy, isTrue);
    for (var i = 0; i < 600 && s.busy; i++) {
      await Future.delayed(const Duration(milliseconds: 100));
    }
    expect(s.busy, isFalse, reason: 'no reply within 60 s');
    expect(s.caption.toLowerCase(), contains('ready'));
    expect(s.caption.toLowerCase(), isNot(contains('good evening')));
    s.dispose();
  }, skip: token == null, timeout: const Timeout(Duration(seconds: 90)));

  test('the laptop is found, and both recording formats are understood', () async {
    expect(await Api.instance.loadToken(), isNotEmpty);
    final found = await Link.instance.discover();
    expect(found, isNotNull, reason: 'laptop not found by UDP discovery');
    expect(found!.fp, fp, reason: 'certificate fingerprint does not match the pinned one');
    await Link.instance.remember(found);
    Link.instance.mode = LinkMode.wifi;

    final wav = await File('$dir/open_chrome.wav').readAsBytes();
    final m4a = await File('$dir/open_chrome.m4a').readAsBytes();
    final a = await Api.instance.listen(wav, format: 'wav');
    final b = await Api.instance.listen(m4a, format: 'm4a');
    expect(a.toLowerCase(), contains('chrome'));
    expect(b.toLowerCase(), contains('chrome'));

    final mp3 = await Api.instance.speak('Systems nominal, sir.');
    expect(mp3, isNotNull);
    expect(mp3!.length, greaterThan(2000));
  }, skip: token == null || fp == null || dir == null, timeout: const Timeout(Duration(seconds: 60)));

  test('a reply cut off mid-turn is recovered after reconnecting', () async {
    expect(await Api.instance.loadToken(), isNotEmpty);
    final s = Session()..muted = true;
    s.start();
    for (var i = 0; i < 150 && !s.connected; i++) {
      await Future.delayed(const Duration(milliseconds: 100));
    }
    expect(s.connected, isTrue, reason: 'never connected');
    s.send('Connection test: reply with exactly the words "link recovered".');
    await Future.delayed(const Duration(milliseconds: 600));
    expect(s.busy, isTrue);
    s.dropLinkForTest();
    for (var i = 0; i < 900 && (s.busy || !s.connected); i++) {
      await Future.delayed(const Duration(milliseconds: 100));
    }
    expect(s.connected, isTrue, reason: 'did not reconnect');
    expect(s.busy, isFalse, reason: 'reply never recovered');
    expect(s.error, isNull);
    expect(s.caption.toLowerCase(), contains('link recovered'));
    s.dispose();
  }, skip: token == null || fp == null, timeout: const Timeout(Duration(seconds: 120)));
}
