// remote.dart: the laptop from anywhere. The same messages as Bluetooth, sealed and passed
// through a free public relay (interfaces/remote.py explains the packet). The relay also
// keeps the laptop's last word about itself: awake, sleeping, restarting, shutting down.
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'link.dart';

List<int> _h(List<int> key, List<int> data) => Hmac(sha256, key).convert(data).bytes;

Uint8List _stream(List<int> enc, List<int> nonce, List<int> data) {
  final out = Uint8List.fromList(data);
  final mac = Hmac(sha256, enc);
  for (var i = 0, block = 0; i < out.length; i += 32, block++) {
    final pad = mac.convert([...nonce, (block >> 24) & 255, (block >> 16) & 255, (block >> 8) & 255, block & 255]).bytes;
    for (var j = 0; j < 32 && i + j < out.length; j++) {
      out[i + j] ^= pad[j];
    }
  }
  return out;
}

Uint8List seal(List<int> key, String way, List<int> lines, {double? now}) {
  final r = Random.secure();
  final nonce = [for (var i = 0; i < 16; i++) r.nextInt(256)];
  final when = ByteData(8)..setFloat64(0, now ?? DateTime.now().millisecondsSinceEpoch / 1000);
  final body = _stream(_h(key, utf8.encode('enc')), nonce, zlib.encode([...when.buffer.asUint8List(), ...lines]));
  final tag = _h(_h(key, utf8.encode('mac')), [...utf8.encode(way), ...nonce, ...body]);
  return Uint8List.fromList([...nonce, ...body, ...tag]);
}

/// What was in a sealed packet and when it was sent; null if forged or damaged.
(double, List<int>)? unseal(List<int> key, String way, List<int> packet) {
  if (packet.length <= 48) return null;
  final nonce = packet.sublist(0, 16), body = packet.sublist(16, packet.length - 32);
  final tag = packet.sublist(packet.length - 32);
  final want = _h(_h(key, utf8.encode('mac')), [...utf8.encode(way), ...nonce, ...body]);
  var diff = 0;
  for (var i = 0; i < 32; i++) {
    diff |= tag[i] ^ want[i];
  }
  if (diff != 0) return null;
  final plain = Uint8List.fromList(zlib.decode(_stream(_h(key, utf8.encode('enc')), nonce, body)));
  return (ByteData.sublistView(plain, 0, 8).getFloat64(0), plain.sublist(8));
}

String relayTopic(List<int> key, String way) {
  final id = _h(key, utf8.encode('topic')).map((b) => b.toRadixString(16).padLeft(2, '0')).join();
  return 'jv/${id.substring(0, 32)}/$way';
}

// ── the MQTT packets needed ─────────────────────────────────────────────────
List<int> _packet(int kind, List<int> body) {
  final size = <int>[];
  var n = body.length;
  do {
    final digit = n % 128;
    n ~/= 128;
    size.add(digit | (n > 0 ? 128 : 0));
  } while (n > 0);
  return [kind, ...size, ...body];
}

List<int> _str(String s) {
  final b = utf8.encode(s);
  return [b.length >> 8, b.length & 255, ...b];
}

/// Whole packets from the front of [buf] as (kind, body); a part stays in it.
List<(int, List<int>)> mqttTake(List<int> buf) {
  final out = <(int, List<int>)>[];
  while (buf.length >= 2) {
    var n = 0, shift = 0, i = 1;
    while (true) {
      if (i >= buf.length || i > 4) return out;
      final b = buf[i++];
      n |= (b & 127) << shift;
      shift += 7;
      if (b & 128 == 0) break;
    }
    if (buf.length < i + n) return out;
    out.add((buf[0], buf.sublist(i, i + n)));
    buf.removeRange(0, i + n);
  }
  return out;
}

/// What the phone needs to work away from the laptop, handed over while they were together.
class Setup {
  Setup._();
  static final Setup instance = Setup._();
  static const _store = FlutterSecureStorage();

  List<int> key = const [];
  List<String> brokers = const [];
  String groq = '';
  String voice = 'en-GB-ThomasNeural';

  Future<void> load() async => _use(await _store.read(key: 'remote'));

  Future<void> save(Map<String, dynamic> m) async {
    final raw = jsonEncode(m);
    _use(raw);
    await _store.write(key: 'remote', value: raw);
  }

  Future<void> forget() async {
    key = const [];
    groq = '';
    await _store.delete(key: 'remote');
  }

  void _use(String? raw) {
    if (raw == null) return;
    try {
      final m = jsonDecode(raw) as Map<String, dynamic>;
      key = base64Decode(m['key'] as String);
      brokers = [for (final b in m['brokers'] as List) b.toString()];
      groq = (m['groq'] ?? '').toString();
      if ((m['voice'] ?? '').toString().isNotEmpty) voice = m['voice'].toString();
    } catch (_) {}
  }
}

/// The laptop's last word about itself, in words for sir. [age] is how old it is, seconds.
String laptopSays(String state, double age) => switch (state) {
      'sleeping' => 'Laptop asleep',
      'restarting' when age < 300 => 'Laptop restarting',
      'shutting down' when age < 90 => 'Laptop shutting down',
      'shutting down' => 'Laptop switched off',
      'awake' when age < 90 => 'Laptop awake',
      _ => 'Laptop not reachable',
    };

class RemoteLink extends BleLink {
  WebSocket? _ws;
  StreamSubscription? _wsSub;
  Timer? _ping;
  final _buf = <int>[];
  DateTime _heard = DateTime.now();
  String state = '';
  double stateAt = 0;

  String get says => laptopSays(state, DateTime.now().millisecondsSinceEpoch / 1000 - stateAt);

  /// The relay says the laptop cannot answer just now, so there is nothing to wait for.
  bool get away => state.isNotEmpty && says != 'Laptop awake';

  @override
  Future<bool> connect(String token, {String laptopName = ''}) async {
    final setup = Setup.instance;
    if (setup.key.length != 32) return false;
    for (final url in setup.brokers) {
      try {
        if (await _try(url, token)) return true;
      } catch (_) {}
      await disconnect();
      if (away) break;
    }
    return false;
  }

  Future<bool> _try(String url, String token) async {
    final key = Setup.instance.key;
    final ws = await WebSocket.connect(url, protocols: ['mqtt']).timeout(const Duration(seconds: 6));
    _ws = ws;
    _buf.clear();
    final ready = Completer<void>(), told = Completer<void>();
    final down = relayTopic(key, 'down'), status = relayTopic(key, 'status');
    _wsSub = ws.listen((data) {
      if (data is! List<int>) return;
      _buf.addAll(data);
      for (final (kind, body) in mqttTake(_buf)) {
        if (kind == 0x20 && !ready.isCompleted) ready.complete();
        if (kind >> 4 != 3) continue;
        final n = (body[0] << 8) | body[1];
        final topic = utf8.decode(body.sublist(2, 2 + n), allowMalformed: true);
        final packet = body.sublist(2 + n);
        try {
          if (topic == status) {
            final m = unseal(key, 'status', packet);
            if (m == null || m.$1 < stateAt) continue;
            stateAt = m.$1;
            state = (jsonDecode(utf8.decode(m.$2)) as Map)['state'].toString();
            if (!told.isCompleted) told.complete();
            if (connected && state != 'awake') dropped();
          } else if (topic == down) {
            final m = unseal(key, 'down', packet);
            if (m == null || (DateTime.now().millisecondsSinceEpoch / 1000 - m.$1).abs() > 120) continue;
            _heard = DateTime.now();
            receive(m.$2);
          }
        } catch (_) {}
      }
    }, onDone: dropped, onError: (_) => dropped());
    ws.add(_packet(0x10, [..._str('MQTT'), 4, 2, 0, 60, ..._str('jvp${Random.secure().nextInt(1 << 32)}')]));
    await ready.future.timeout(const Duration(seconds: 6));
    ws.add(_packet(0x82, [0, 1, ..._str(down), 0, ..._str(status), 0]));
    await told.future.timeout(const Duration(seconds: 2), onTimeout: () {});
    if (away) return false;
    if (!await signIn(token, wait: const Duration(seconds: 8))) return false;
    _heard = DateTime.now();
    var beat = 0;
    _ping = Timer.periodic(const Duration(seconds: 20), (_) {
      if (DateTime.now().difference(_heard).inSeconds > 70) {
        dropped();
        return;
      }
      writeFrame({'t': 'ping'}).catchError((_) {});
      if (++beat % 2 == 0) _ws?.add([0xC0, 0]);
    });
    return true;
  }

  @override
  Future<void> writeFrame(Map<String, dynamic> obj) async {
    final ws = _ws;
    if (ws == null || ws.readyState != WebSocket.open) throw Exception('The laptop is not reachable.');
    final key = Setup.instance.key;
    ws.add(_packet(0x30, [..._str(relayTopic(key, 'up')), ...seal(key, 'up', utf8.encode('${jsonEncode(obj)}\n'))]));
  }

  @override
  Future<void> disconnect() async {
    _ping?.cancel();
    await _wsSub?.cancel();
    _wsSub = null;
    _ws?.close();
    _ws = null;
    connected = false;
    reset();
  }
}
