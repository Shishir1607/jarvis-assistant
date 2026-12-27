// The laptop from anywhere, and the phone on its own. The reference values come from the
// laptop's Python (interfaces/remote.py and edge-tts), so the two cannot drift apart.
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:jarvis/edge_tts.dart';
import 'package:jarvis/remote.dart';
import 'package:jarvis/solo.dart';

void main() {
  final key = [for (var i = 0; i < 32; i++) i];

  test("opens what the laptop sealed, and nothing forged", () {
    final packet = base64Decode(
        'pk6PZr4N+4CucBt38cCWOWPRHE8xa9b6+g5krb+9nkyd9q5dqa60T7GsfC5zM0QuQB4Deswuy3Y6VpV3OVfFubmfr7tMwxs+oDAHbQI=');
    final m = unseal(key, 'down', packet)!;
    expect(m.$1, 1700000000.0);
    expect(utf8.decode(m.$2), '{"t":"pong"}\n');
    expect(unseal(key, 'up', packet), isNull);
    expect(unseal(key, 'down', [...packet]..[20] ^= 1), isNull);
    expect(unseal(key, 'up', seal(key, 'up', utf8.encode('x\n'), now: 5))!.$1, 5);
    expect(relayTopic(key, 'up'), 'jv/714f19029722c7ce079b14df24552ae0/up');
  });

  test('MQTT packets split anywhere come out whole', () {
    final data = [0x30, 3, 1, 2, 3, 0xD0, 0];
    final buf = <int>[];
    final got = <int>[];
    for (final b in data) {
      buf.add(b);
      got.addAll(mqttTake(buf).map((p) => p.$1));
    }
    expect(got, [0x30, 0xD0]);
  });

  test("the voice service's token matches edge-tts", () {
    expect(secMsGec(1700000000), '2CD23A2CA0B2595A-F3C846C370E05F9CC83ACC5F995C5F5D87A4D0F14CE8936A0F902E64099E38A2');
    expect(secMsGec(1798130000), '229705E93026E070-C3D9F606C852BC20FE03F43D367850CC85D95FCE43319B2B949F31BF80058313');
    expect(secMsGec(1798200000), 'EAA3B07E082343AF-1C5D2611D502B31E156F31EA967ACF4637820D3AFD47324E447C38AFE7EB553E');
  });

  test("the laptop's state in plain words", () {
    expect(laptopSays('awake', 10), 'Laptop awake');
    expect(laptopSays('awake', 600), 'Laptop not reachable');
    expect(laptopSays('sleeping', 90000), 'Laptop asleep');
    expect(laptopSays('restarting', 30), 'Laptop restarting');
    expect(laptopSays('restarting', 4000), 'Laptop not reachable');
    expect(laptopSays('shutting down', 4000), 'Laptop switched off');
  });

  test('on his own, a reminder is set here and queued for the laptop, once, in the future', () {
    final s = Solo.instance;
    final now = DateTime(2026, 12, 24, 20);
    expect(s.run('set_reminder', '{"text":"call","at":"2026-12-25T09:00"}', now: now), startsWith('Reminder set'));
    expect(s.run('set_reminder', '{"text":"call","at":"2026-12-25T09:00"}', now: now), 'Already set.');
    expect(s.run('set_reminder', '{"text":"old","at":"2026-12-24T09:00"}', now: now), startsWith('NOT SET'));
    expect(s.run('set_reminder', 'rubbish', now: now), startsWith('NOT DONE'));
    expect(s.reminders.single['text'], 'call');
    expect(s.outbox.single['kind'], 'reminder');
    expect(spoken('Paris 【3†L1-L4】 is **lovely**, sir.'), 'Paris  is lovely, sir.');
  });
}
