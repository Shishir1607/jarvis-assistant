// The light strip from the phone, against a pretend one over real HTTP. The phrases are the
// laptop's own (tests/test_wled.py), so both understand the same words.
import 'dart:convert';
import 'dart:io';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:jarvis/wled.dart';

void main() {
  late HttpServer srv;
  late Map<String, dynamic> state;
  final asked = <String>[];
  var brand = 'WLED', live = false, count = 0, lose = 0; // of every three messages, this many get no answer

  setUp(() async {
    FlutterSecureStorage.setMockInitialValues({});
    brand = 'WLED';
    live = false;
    count = lose = 0;
    state = jsonDecode('{"on":true,"bri":100,"seg":[{"id":0,"col":[[1,2,3],[0,0,0],[0,0,0]],"fx":1}]}') as Map<String, dynamic>;
    srv = await HttpServer.bind('127.0.0.1', 0);
    srv.listen((r) async {
      Object out = {'success': true};
      if (r.method == 'POST') {
        final b = jsonDecode(await utf8.decodeStream(r)) as Map<String, dynamic>;
        final seg = b.remove('seg');
        for (final p in seg is List ? seg : [?seg]) {
          final col = (p as Map).remove('col') as List? ?? [];
          final s = (state['seg'] as List).first as Map;
          (s['col'] as List).setRange(0, col.length, col);
          s.addAll(p);
        }
        state.addAll(b);
      } else {
        asked.add(r.uri.path);
        out = switch (r.uri.path) {
          '/json/info' => {'brand': brand, 'uptime': 30, 'live': live, 'leds': {'count': 104}},
          '/json/effects' => ['Solid', 'Blink', 'Breathe', 'Rainbow', 'Colorwaves', 'Aurora', 'Plasma', 'Image'],
          '/json/si' => {'state': state, 'info': {'live': live}},
          _ => state,
        };
      }
      if (++count % 3 != 0 && count % 3 <= lose || lose == 3) {
        (await r.response.detachSocket(writeHeaders: false)).destroy();
        return;
      }
      r.response.write(jsonEncode(out));
      await r.response.close();
    });
  });
  tearDown(() => srv.close(force: true));

  List colour() => ((state['seg'] as List).first['col'] as List).first as List;

  test('comes into range, takes his colours once, and obeys', () async {
    final w = Wled.forTest(() async => ['127.0.0.1:${srv.port}']);
    expect(await w.look(), isTrue);
    final seg = (state['seg'] as List).first as Map;
    expect([seg['fx'], seg['n']], [7, 'jv2-idle.gif']); // Jarvis's own light, filmed
    expect(state['nl'], {'on': true, 'dur': idleMinutes, 'mode': 0, 'tbri': 0});
    expect(await w.reply('colour', 'teal'), 'The lights are teal, sir.');
    await w.look();
    expect(colour(), colours['teal']);
    expect(await w.reply('brightness', '50'), 'Brightness is 50%, sir.');
    expect(await w.reply('restore'), 'The lights are back as they were, sir.');
    expect(colour(), [1, 2, 3]);
    expect(await w.reply('off'), 'The lights are off, sir.');
    await w.look(now: DateTime.now().add(const Duration(hours: 1)));
    expect(state['on'], isFalse); // switched off by him: stays off
    brand = 'Printer';
    expect(await w.reply('on'), "The WLED isn't in range, sir.");
    expect(state['on'], isFalse);
  });

  test('an effect he picked stays when the app opens or closes', () async {
    final w = Wled.forTest(() async => ['127.0.0.1:${srv.port}']);
    await w.look();
    expect(await w.reply('effect', 'rainbow'), 'The lights are running Rainbow, sir.');
    await w.look();
    expect(((state['seg'] as List).first as Map)['fx'], 3);
  });

  test('default does not ask for the long list again', () async {
    final w = Wled.forTest(() async => ['127.0.0.1:${srv.port}']);
    await w.look();
    asked.clear();
    expect(await w.reply('default'), 'The lights are back on their default look, sir.');
    expect(((state['seg'] as List).first as Map)['fx'], 7);
    expect(asked, ['/json/info', '/json/state', '/json/state']); // here? how was it? how is it now?
  });

  test('the lights show what he is doing, and a colour he picked stays', () async {
    final w = Wled.forTest(() async => ['127.0.0.1:${srv.port}']);
    await w.look();
    final seg = (state['seg'] as List).first as Map;
    for (final doing in ['listening', 'thinking', 'speaking', 'idle']) {
      await w.mood(doing);
      expect(seg['n'], 'jv2-$doing.gif');
    }
    expect((state['nl'] as Map)['on'], true); // still goes dark if left alone
    await w.reply('colour', 'teal');
    await w.mood('speaking');
    expect(seg['fx'], 0);
    for (final k in ['sx', 'ix', 'pal']) {
      seg[k] = auroraLook[k];
    }
    seg['fx'] = 5; // as the strip starts by itself
    expect(await w.reply('on'), 'The lights are on, sir.');
    expect(seg['fx'], 7);
    expect(await w.reply('effect', 'Aurora'), 'The lights are running Aurora, sir.');
    expect(seg['fx'], 5);
  });

  test('off the screen the lights go back to his Aurora, and to Jarvis when he returns', () async {
    final w = Wled.forTest(() async => ['127.0.0.1:${srv.port}']);
    await w.look();
    final seg = (state['seg'] as List).first as Map;
    expect(seg['fx'], 7);
    await w.stop();
    expect([seg['fx'], seg['sx'], seg['pal'], seg['n']], [5, 24, 50, '']);
    w.start();
    await w.look();
    expect(seg['n'], 'jv2-idle.gif');
    await w.reply('colour', 'teal'); // his own choice stays
    await w.stop();
    expect(seg['fx'], 0);
  });

  test('a test never finds the real strip', () async {
    expect(await Wled.instance.look(), false);
  });

  test('weak Wi-Fi is tried again', () async {
    final w = Wled.forTest(() async => ['127.0.0.1:${srv.port}']);
    lose = 2;
    expect(await w.reply('colour', 'teal'), 'The lights are teal, sir.');
    expect(await w.reply('brightness', 'up'), 'Brightness is 59%, sir.'); // one step, not three
    lose = 3;
    expect(await w.reply('on'), "The WLED isn't in range, sir.");
  });

  test('leaves the colours to the laptop when it is there', () async {
    final w = Wled.forTest(() async => ['127.0.0.1:${srv.port}'])..greet = () => false;
    expect(await w.look(), isTrue);
    expect(colour(), [1, 2, 3]);
  });

  test('leaves it alone while a film or a song is driving it', () async {
    live = true;
    final w = Wled.forTest(() async => ['127.0.0.1:${srv.port}']);
    expect(await w.look(), isTrue);
    expect(colour(), [1, 2, 3]);
  });

  test('only a home address is ever contacted', () async {
    expect(await Wled.forTest(() async => ['8.8.8.8', 'rubbish']).look(), isFalse);
  });

  test('"it" means the lights right after them', () {
    expect(wanted('Change it to default color.', ['x', 'The lights are blue, sir.']), ('default', ''));
    expect(wanted('Make it red', ['x', 'The lights are blue, sir.']), ('colour', 'red'));
    expect(wanted('Turn it off', ['x', 'Playing your song again, sir.']), isNull);
    expect(wanted('Change it to default color.'), isNull);
    final talk = ['Set the lights to teal', 'Done, sir.', 'Something warmer please', 'A warm amber, sir.'];
    expect(wanted('Change it to default', talk), ('default', ''));
    expect(wanted('Turn it off', talk), isNull);
  });

  test('a guest saying a line goes to the laptop', () {
    expect(inShow('Look at the LED strip.\n\nNext, try saying: "Tell me a joke"'), true);
    expect(inShow('The lights are blue, sir.'), false);
  });

  test('his words', () {
    for (final (said, want) in <(String, (String, String)?)>[
      ('Is the WLED in range?', ('status', '')), ('Jarvis, are the lights on?', ('status', '')),
      ('Turn off the lights', ('off', '')), ('Hey Jarvis, turn the LED strip on please', ('on', '')),
      ('Set the lights to blue', ('colour', 'blue')), ('Change the strip colour to warm white', ('colour', 'warm white')),
      ('Set the WLED to 40 percent', ('brightness', '40')), ('Dim the lights', ('brightness', 'down')),
      ('Set the brightness of the lights to 50 percent', ('brightness', '50')),
      ('Set the lights to your colours', ('jarvis', '')), ('Put the lights back to normal', ('restore', '')),
      ('Change our light colors to rainbow.', ('effect', 'rainbow')), ('Make the lights plasma', ('effect', 'plasma')), ('Rainbow lights', ('effect', 'rainbow')), ('Set my light colours to blue', ('colour', 'blue')),
      ('Set the lights to rainbow effect', ('effect', 'rainbow')), ('Keep the lights on', ('stay', '')),
      ("Don't turn off the lights", ('stay', '')),
      ('Play the default effect on the lights', ('default', '')), ('Start lights default effect', ('default', '')), ('Set the lights to normal mode', ('effect', 'normal')), ('Lights to default', ('default', '')), ('Default lights', ('default', '')), ('Change the effect of the light.', ('effect', '')), ('Change the lights effect', ('effect', '')),
      ('Turn off the music', null), ('What is an LED strip?', null), ('How do traffic lights work', null),
      ('Explain the WLED firmware', null),
    ]) {
      expect(wanted(said), want, reason: said);
    }
  });
}
