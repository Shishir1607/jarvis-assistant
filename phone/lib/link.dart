// link.dart — how the phone reaches the laptop, with no Tailscale and no cloud.
//
//   1. Wi-Fi, whichever network both are on (home, college, the phone's own
//      hotspot). The phone asks "JARVIS?" by UDP broadcast and also listens for
//      the laptop's own announcements; the answer gives the laptop's address and
//      its certificate fingerprint. Traffic is HTTPS/WSS to that laptop only:
//      the certificate fingerprint learnt at pairing is pinned, so nobody else
//      on a shared network can read the token or pretend to be Jarvis.
//   2. Bluetooth LE when they share no Wi-Fi but the laptop is in range. The
//      same requests travel over it (chat, the recording to transcribe, each
//      sentence of Jarvis's voice), so Jarvis looks and sounds the same.
//   3. Neither: say why, plainly — "Laptop is on 'Home-WiFi'; this phone is on
//      'College Wi-Fi'." — instead of an endless "connecting…".
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart' show protected, visibleForTesting;
import 'package:flutter_blue_plus/flutter_blue_plus.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;
import 'package:http/io_client.dart';
import 'package:network_info_plus/network_info_plus.dart';
import 'package:permission_handler/permission_handler.dart';

import 'remote.dart';
import 'solo.dart';

const kDiscoveryPort = 47801;
final kService = Guid('4a415256-4953-4c4e-4b00-000000000001');
final kRx = Guid('4a415256-4953-4c4e-4b00-000000000002');
final kTx = Guid('4a415256-4953-4c4e-4b00-000000000003');

enum LinkMode { none, wifi, bluetooth, internet, solo }

class Laptop {
  Laptop(this.host, this.port, this.fp, this.name, this.wifi);
  final String host;
  final int port;
  final String fp;
  final String name;
  final String wifi;

  static Laptop? fromAnnouncement(String host, List<int> data) {
    try {
      final j = jsonDecode(utf8.decode(data));
      if (j is! Map || j['jarvis'] != 1) return null;
      return Laptop(host, (j['port'] as num).toInt(), j['fp'].toString(),
          (j['name'] ?? 'laptop').toString(), (j['wifi'] ?? '').toString());
    } catch (_) {
      return null;
    }
  }
}

class Link {
  Link._();
  static final Link instance = Link._();
  static const _store = FlutterSecureStorage();

  LinkMode mode = LinkMode.none;
  Laptop? laptop;            // the laptop as last found on Wi-Fi
  String? pinnedFp;          // learnt at pairing; only this laptop is trusted
  String lastHost = '';
  String laptopWifi = '';    // the laptop's Wi-Fi when last reached
  String laptopName = '';    // its computer name, which is also its Bluetooth name
  String reason = '';        // why we are offline, in words for sir
  final ble = BleLink();
  final remote = RemoteLink();

  /// The message pipe in use when the laptop is not on this Wi-Fi.
  BleLink get pipe => mode == LinkMode.internet ? remote : ble;
  bool get piped => mode == LinkMode.internet || mode == LinkMode.bluetooth;

  Future<void> load() async {
    pinnedFp = await _store.read(key: 'fp');
    lastHost = await _store.read(key: 'host') ?? '';
    laptopWifi = await _store.read(key: 'laptop_wifi') ?? '';
    laptopName = await _store.read(key: 'laptop_name') ?? '';
    await Setup.instance.load();
  }

  Future<void> remember(Laptop l) async {
    laptop = l;
    lastHost = l.host;
    if (l.wifi.isNotEmpty) laptopWifi = l.wifi;
    await _store.write(key: 'host', value: l.host);
    if (l.wifi.isNotEmpty) await _store.write(key: 'laptop_wifi', value: l.wifi);
    if (l.name.isNotEmpty && l.name != 'laptop') {
      laptopName = l.name;
      await _store.write(key: 'laptop_name', value: l.name);
    }
  }

  Future<void> pin(String fp) async {
    pinnedFp = fp;
    await _store.write(key: 'fp', value: fp);
  }

  Future<void> forget() async {
    pinnedFp = null;
    await _store.delete(key: 'fp');
    await Setup.instance.forget();
  }

  // ── Wi-Fi ───────────────────────────────────────────────────────────────────
  /// An HttpClient that trusts exactly one certificate: the one whose SHA-256
  /// fingerprint is [fp]. No certificate authority is trusted at all.
  HttpClient pinnedClient([String? fp]) {
    final want = fp ?? pinnedFp ?? laptop?.fp ?? '';
    final c = HttpClient(context: SecurityContext(withTrustedRoots: false))
      ..connectionTimeout = const Duration(seconds: 5)
      ..badCertificateCallback =
          (X509Certificate cert, String host, int port) =>
              want.isNotEmpty && sha256.convert(cert.der).toString() == want;
    return c;
  }

  http.Client client([String? fp]) => IOClient(pinnedClient(fp));

  String get base => laptop == null ? '' : 'https://${laptop!.host}:${laptop!.port}';

  /// Find a laptop on the current Wi-Fi. With [pinned] only ours is accepted.
  Future<Laptop?> discover({bool pinned = true, Duration wait = const Duration(seconds: 3)}) async {
    if (finderForTest != null) return finderForTest!(wait);
    final want = pinned ? pinnedFp : null;
    RawDatagramSocket sock;
    try {
      sock = await RawDatagramSocket.bind(InternetAddress.anyIPv4, kDiscoveryPort,
          reuseAddress: true);
    } catch (_) {
      sock = await RawDatagramSocket.bind(InternetAddress.anyIPv4, 0);
    }
    sock.broadcastEnabled = true;
    final done = Completer<Laptop?>();
    final sub = sock.listen((ev) {
      if (ev != RawSocketEvent.read) return;
      final d = sock.receive();
      if (d == null) return;
      final l = Laptop.fromAnnouncement(d.address.address, d.data);
      if (l != null && (want == null || l.fp == want) && !done.isCompleted) done.complete(l);
    });
    final probe = utf8.encode('JARVIS?');
    final targets = <String>{'255.255.255.255'};
    try {
      final b = await NetworkInfo().getWifiBroadcast();
      if (b != null && b.isNotEmpty) targets.add(b);
    } catch (_) {}
    if (lastHost.isNotEmpty) targets.add(lastHost); // unicast to where it was last
    Timer? again;
    void send() {
      for (final t in targets) {
        try {
          sock.send(probe, InternetAddress(t), kDiscoveryPort);
        } catch (_) {}
      }
    }

    send();
    again = Timer.periodic(const Duration(milliseconds: 700), (_) => send());
    final found = await done.future.timeout(wait, onTimeout: () => null);
    again.cancel();
    await sub.cancel();
    sock.close();
    return found;
  }

  @visibleForTesting
  Future<Laptop?> Function(Duration wait)? finderForTest;

  // ── choosing a link ─────────────────────────────────────────────────────────
  bool _bleTried = false;
  DateTime _lastBle = DateTime.fromMillisecondsSinceEpoch(0);

  /// Wi-Fi first, then the internet relay, then Bluetooth; failing all, the phone on its
  /// own. Sets [mode] and [reason].
  ///
  /// The relay and Bluetooth can take half a minute to say no, so [alone] is called first: the phone
  /// answers by itself while this goes on looking. [idle] is waited for before moving, so no answer is
  /// cut off. Wi-Fi is listened to all that time too, so a laptop that wakes is noticed at once. [found]
  /// is a laptop just heard; [seen] is told the moment one is.
  Future<LinkMode> connect({required String token, void Function()? alone, Future<void> Function()? idle,
      Laptop? found, void Function()? seen}) async {
    Future<LinkMode> onWifi(Laptop l) async {
      seen?.call();
      await idle?.call();
      await remember(l);
      if (ble.connected) await ble.disconnect();
      if (remote.connected) await remote.disconnect();
      reason = '';
      return mode = LinkMode.wifi;
    }

    final l = found ?? await discover();
    if (l != null) return onWifi(l);
    if (alone != null && Setup.instance.groq.isNotEmpty) {
      Solo.instance.laptop = 'Laptop not answering, still looking for it';
      mode = LinkMode.solo;
      alone();
    }
    await _slower; // an earlier try that Wi-Fi beat may still be giving up
    var over = false;
    Future<Laptop?> listen() async {
      while (!over) {
        final heard = await discover();
        if (heard != null) return heard;
      }
      return null;
    }

    final others = _otherWays(token, () => over);
    final won = Completer<Laptop?>();
    listen().then((l) {
      if (l != null && !won.isCompleted) won.complete(l);
    }, onError: (_) {});
    others.then((_) {
      if (!won.isCompleted) won.complete(null);
    }, onError: (Object e, StackTrace s) {
      if (!won.isCompleted) won.completeError(e, s);
    });
    final Laptop? heard;
    try {
      heard = await won.future;
    } finally {
      over = true;
    }
    if (heard != null) {
      // Whatever the slower ways still reach is dropped: Wi-Fi has it.
      _slower = others.then((_) async {
        if (remote.connected) await remote.disconnect();
        if (ble.connected) await ble.disconnect();
      }).catchError((_) {});
      return onWifi(heard);
    }
    final other = await others;
    if (other == LinkMode.internet) {
      await idle?.call();
      if (ble.connected) await ble.disconnect();
      reason = '';
      return mode = other;
    }
    if (other == LinkMode.bluetooth) {
      await idle?.call();
      if (ble.laptopWifi.isNotEmpty) {
        laptopWifi = ble.laptopWifi;
        await _store.write(key: 'laptop_wifi', value: laptopWifi);
      }
      reason = await _differentWifiNote(prefix: 'On Bluetooth. ');
      return mode = other;
    }
    if (Setup.instance.groq.isNotEmpty) {
      reason = remote.state.isEmpty ? 'Laptop not reachable' : remote.says;
      Solo.instance.laptop = reason;
      return mode = LinkMode.solo;
    }
    reason = await _differentWifiNote();
    if (ble.why.isNotEmpty) reason += ' Bluetooth: ${ble.why}.';
    return mode = LinkMode.none;
  }

  Future<void> _slower = Future.value();

  /// The internet relay, then Bluetooth. [over]: Wi-Fi got there first.
  Future<LinkMode> _otherWays(String token, bool Function() over) async {
    if (remote.connected || await remote.connect(token)) return LinkMode.internet;
    if (ble.connected) return LinkMode.bluetooth;
    // Bluetooth scanning costs battery; try it at most every 20 s, and not at all when the
    // laptop has said it is asleep or off.
    if (over() || remote.away || (_bleTried && DateTime.now().difference(_lastBle).inSeconds < 20)) return LinkMode.none;
    _bleTried = true;
    _lastBle = DateTime.now();
    return await ble.connect(token, laptopName: laptopName) ? LinkMode.bluetooth : LinkMode.none;
  }

  Future<String> phoneWifi() async {
    try {
      if (!await Permission.locationWhenInUse.isGranted) {
        await Permission.locationWhenInUse.request();
      }
      final n = await NetworkInfo().getWifiName();
      return (n ?? '').replaceAll('"', '').trim();
    } catch (_) {
      return '';
    }
  }

  Future<String> _differentWifiNote({String prefix = ''}) async {
    final mine = await phoneWifi();
    final theirs = laptopWifi;
    if (mine.isEmpty && theirs.isEmpty) {
      return '${prefix}Laptop not found. Is it on, with Jarvis running?';
    }
    if (mine.isEmpty) {
      return "${prefix}This phone isn't on Wi-Fi. The laptop was last on '$theirs'.";
    }
    if (theirs.isNotEmpty && mine != theirs) {
      return "${prefix}Different Wi-Fi: the laptop is on '$theirs', this phone is on '$mine'.";
    }
    return "${prefix}Laptop not answering on '$mine'. Is it awake, with Jarvis running?";
  }
}

// ── Bluetooth LE ──────────────────────────────────────────────────────────────
// Same framing as interfaces/ble.py: JSON objects, each ended by "\n", split to
// fit the link.
class BleLink {
  BluetoothDevice? _dev;
  BluetoothCharacteristic? _rx;
  StreamSubscription? _rxSub, _stateSub;
  final _inBytes = <int>[];
  int _id = 0;
  final _pending = <int, Completer<Map<String, dynamic>>>{};
  final _chat = StreamController<String>.broadcast();
  Completer<Map<String, dynamic>>? _auth;
  bool connected = false;
  String laptopWifi = '';

  /// What the laptop's chat socket says, as raw JSON strings.
  Stream<String> get chat => _chat.stream;

  Future<bool> _permitted() async {
    final res = await [Permission.bluetoothScan, Permission.bluetoothConnect].request();
    return res.values.every((s) => s.isGranted || s.isLimited);
  }

  String why = '';   // why the last Bluetooth attempt failed, in words for sir

  /// Find the laptop: its Jarvis service in an advertisement, or its name; and failing both, the
  /// laptop this phone is already paired with (Phone Link pairs them), tried directly.
  Future<BluetoothDevice?> _find(String laptopName) async {
    final want = laptopName.toLowerCase();
    bool matches(ScanResult r) =>
        r.advertisementData.serviceUuids.contains(kService) ||
        (want.isNotEmpty &&
            (r.advertisementData.advName.toLowerCase() == want ||
                r.device.platformName.toLowerCase() == want));
    BluetoothDevice? found;
    final sub = FlutterBluePlus.onScanResults.listen((rs) {
      for (final r in rs) {
        if (found == null && matches(r)) found = r.device;
      }
    });
    await FlutterBluePlus.startScan(timeout: const Duration(seconds: 8));
    final until = DateTime.now().add(const Duration(seconds: 8));
    while (found == null && DateTime.now().isBefore(until)) {
      await Future.delayed(const Duration(milliseconds: 200));
    }
    await FlutterBluePlus.stopScan();
    await sub.cancel();
    if (found != null) return found;
    if (want.isNotEmpty && Platform.isAndroid) {
      try {
        for (final d in await FlutterBluePlus.bondedDevices) {
          if (d.platformName.toLowerCase() == want) return d;
        }
      } catch (_) {}
    }
    return null;
  }

  Future<bool> connect(String token, {String laptopName = ''}) async {
    why = '';
    try {
      if (!await FlutterBluePlus.isSupported) {
        why = 'this phone has no Bluetooth LE';
        return false;
      }
      if (!await _permitted()) {
        why = "Jarvis isn't allowed Nearby devices (phone Settings > Apps > Jarvis > Permissions)";
        return false;
      }
      // adapterStateNow is "unknown" until Android has answered once, and that
      // first check was read as "off" while Bluetooth was on. Wait for
      // the real state.
      var state = FlutterBluePlus.adapterStateNow;
      if (state == BluetoothAdapterState.unknown ||
          state == BluetoothAdapterState.turningOn) {
        try {
          state = await FlutterBluePlus.adapterState
              .where((s) => s != BluetoothAdapterState.unknown &&
                  s != BluetoothAdapterState.turningOn)
              .first
              .timeout(const Duration(seconds: 3));
        } catch (_) {}
      }
      if (state != BluetoothAdapterState.on) {
        why = state == BluetoothAdapterState.unauthorized
            ? "Jarvis isn't allowed to use Bluetooth (phone Settings > Apps > Jarvis > Permissions)"
            : 'Bluetooth is off on this phone';
        return false;
      }
      final dev = await _find(laptopName);
      if (dev == null) {
        why = laptopName.isEmpty
            ? "the laptop's Jarvis signal wasn't found nearby"
            : "'$laptopName' wasn't found nearby. Is its Bluetooth on?";
        return false;
      }
      // flutter_blue_plus is free for personal use (License.nonprofit), which
      // is what this is. connect() also asks for the 512-byte MTU itself.
      try {
        await dev.connect(
            license: License.nonprofit, timeout: const Duration(seconds: 12), autoConnect: false);
      } catch (_) {
        why = "found the laptop but couldn't connect to it";
        rethrow;
      }
      final services = await dev.discoverServices();
      final svc = services.where((s) => s.uuid == kService).firstOrNull;
      if (svc == null) {
        why = "connected, but the laptop isn't offering Jarvis over Bluetooth (restart Jarvis there)";
        await dev.disconnect();
        return false;
      }
      _rx = svc.characteristics.firstWhere((c) => c.uuid == kRx);
      final tx = svc.characteristics.firstWhere((c) => c.uuid == kTx);
      _dev = dev;
      _rxSub = tx.onValueReceived.listen(_onBytes);
      dev.cancelWhenDisconnected(_rxSub!);
      try {
        await tx.setNotifyValue(true); // the encrypted link: Android pairs here once
      } catch (_) {
        why = 'pairing with the laptop was refused or not finished. Accept the pairing request on both';
        rethrow;
      }
      _stateSub = dev.connectionState.listen((s) {
        if (s == BluetoothConnectionState.disconnected) dropped();
      });
      try {
        await signIn(token);
      } catch (_) {
        why = "the laptop didn't answer over Bluetooth";
        rethrow;
      }
      if (!connected) {
        why = "the laptop refused this phone's sign-in. Pair again on Wi-Fi";
        await disconnect();
      }
      return connected;
    } catch (_) {
      if (why.isEmpty) why = 'an unexpected Bluetooth error';
      await disconnect();
      return false;
    }
  }

  @protected
  Future<bool> signIn(String token, {Duration wait = const Duration(seconds: 15)}) async {
    _auth = Completer();
    await _send({'t': 'auth', 'token': token});
    final a = await _auth!.future.timeout(wait);
    connected = a['ok'] == true;
    laptopWifi = (a['wifi'] ?? '').toString();
    return connected;
  }

  @protected
  void receive(List<int> v) => _onBytes(v);

  /// Feed received bytes as if they came from the laptop (tests only).
  @visibleForTesting
  void receiveForTest(List<int> v) => _onBytes(v);

  /// Bytes are joined first and decoded per whole line. Decoding each Bluetooth
  /// chunk on its own corrupted any character split across two chunks ("₹" is
  /// three bytes), and with it the whole message.
  void _onBytes(List<int> v) {
    _inBytes.addAll(v);
    while (true) {
      final i = _inBytes.indexOf(10); // "\n"
      if (i < 0) break;
      final line = utf8.decode(_inBytes.sublist(0, i), allowMalformed: true);
      _inBytes.removeRange(0, i + 1);
      if (line.trim().isEmpty) continue;
      try {
        final m = jsonDecode(line) as Map<String, dynamic>;
        switch (m['t']) {
          case 'auth':
            if (_auth != null && !_auth!.isCompleted) _auth!.complete(m);
          case 'res':
            _pending.remove(m['id'])?.complete(m);
          case 'ws':
            _chat.add(jsonEncode(m['data']));
        }
      } catch (_) {}
    }
  }

  /// One message at a time. Two sends at once (a question while reminders
  /// sync, or several sentences of speech requested together) interleaved
  /// their chunks and garbled both.
  Future<void> _sendTail = Future.value();

  Future<void> _send(Map<String, dynamic> obj) {
    final next = _sendTail.then((_) => writeFrame(obj));
    _sendTail = next.catchError((_) {});
    return next;
  }

  @protected
  Future<void> writeFrame(Map<String, dynamic> obj) async {
    final rx = _rx;
    if (rx == null) throw Exception('Bluetooth is not connected.');
    final data = utf8.encode('${jsonEncode(obj)}\n');
    final size = ((_dev?.mtuNow ?? 23) - 3).clamp(20, 509);
    for (var i = 0; i < data.length; i += size) {
      await rx.write(data.sublist(i, (i + size).clamp(0, data.length)), withoutResponse: false);
    }
  }

  Future<Map<String, dynamic>> _call(Map<String, dynamic> obj,
      {Duration wait = const Duration(seconds: 60)}) async {
    final id = ++_id;
    final c = Completer<Map<String, dynamic>>();
    _pending[id] = c;
    await _send({...obj, 'id': id});
    return c.future.timeout(wait, onTimeout: () {
      _pending.remove(id);
      return {'status': 504, 'body': {}};
    });
  }

  Future<Map<String, dynamic>> request(String kind, String path, [Map? body]) =>
      _call({'t': kind, 'path': path, 'body': ?body});

  /// A recording, to the laptop's recogniser (the same one Wi-Fi uses).
  Future<Map<String, dynamic>> listen(List<int> audio, String format) =>
      _call({'t': 'listen', 'fmt': format, 'b64': base64Encode(audio)});

  /// Jarvis's voice for one sentence, from the laptop (the same voice as Wi-Fi).
  Future<Uint8List?> speak(String text) async {
    final r = await _call({'t': 'speak', 'text': text});
    final b64 = r['b64'];
    if (r['status'] != 200 || b64 is! String || b64.isEmpty) return null;
    try {
      return base64Decode(b64);
    } catch (_) {
      return null;
    }
  }

  Future<void> sendChat(Map<String, dynamic> data) => _send({'t': 'ws', 'data': data});

  void dropped() {
    if (!connected) return;
    connected = false;
    _chat.add(jsonEncode({'type': '_closed'}));
  }

  Future<void> disconnect() async {
    connected = false;
    await _rxSub?.cancel();
    await _stateSub?.cancel();
    _rxSub = _stateSub = null;
    try {
      await _dev?.disconnect();
    } catch (_) {}
    _dev = null;
    _rx = null;
    reset();
  }

  /// Forget half-received bytes and give up on questions still waiting.
  @protected
  void reset() {
    _inBytes.clear();
    _sendTail = Future.value();
    for (final c in _pending.values) {
      if (!c.isCompleted) c.complete({'status': 503, 'body': {}});
    }
    _pending.clear();
  }
}
