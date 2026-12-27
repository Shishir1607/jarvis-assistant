// api.dart — everything that talks to the laptop.
//
// The laptop is found on whatever Wi-Fi both are on, or over Bluetooth
// (link.dart); there is no fixed address and no other app. Nothing works
// without the access token, which the phone gets once by redeeming a 6-digit
// pairing code shown on the laptop, and keeps in the Android Keystore together
// with the laptop's certificate fingerprint.
import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;

import 'edge_tts.dart';
import 'link.dart';
import 'remote.dart';
import 'solo.dart';

class Unauthorised implements Exception {
  @override
  String toString() => 'This phone is not paired with Jarvis.';
}

/// The laptop could not be reached at all (restarting, Wi-Fi asleep, out of
/// range), as opposed to answering with an error.
bool isUnreachable(Object e) {
  final s = e.toString();
  return e is http.ClientException ||
      e is TimeoutException ||
      s.contains('SocketException') ||
      s.contains('timed out') ||
      s.contains('Connection refused') ||
      s.contains('Connection reset') ||
      s.contains('HandshakeException');
}

class Api {
  Api._();
  static final Api instance = Api._();

  // Encrypted with a key held in the Android Keystore (the plugin's default).
  static const _store = FlutterSecureStorage();
  String? _token;
  void Function()? onUnauthorised;
  http.Client? _client;
  String? _clientFp;

  Link get link => Link.instance;
  bool get solo => link.mode == LinkMode.solo;
  String? get token => _token;

  /// The token, but only if this phone also knows which laptop to trust. A
  /// phone paired in the Tailscale days has no fingerprint, so it pairs again.
  /// Small phone-only settings (e.g. the floating icon), kept beside the token.
  Future<String?> readSetting(String key) => _store.read(key: 'setting_$key');
  Future<void> writeSetting(String key, String value) => _store.write(key: 'setting_$key', value: value);

  Future<String?> loadToken() async {
    await link.load();
    _token ??= await _store.read(key: 'token');
    return (_token != null && link.pinnedFp != null) ? _token : null;
  }

  Future<void> forget() async {
    _token = null;
    await _store.delete(key: 'token');
    await link.forget();
  }

  http.Client get _http {
    final fp = link.pinnedFp ?? link.laptop?.fp;
    if (_client == null || _clientFp != fp) {
      _client?.close();
      _client = link.client(fp);
      _clientFp = fp;
    }
    return _client!;
  }

  Uri _u(String path) => Uri.parse('${link.base}/api$path');

  Map<String, String> get _auth => {'x-jarvis-token': _token ?? ''};

  Future<http.Response> _check(Future<http.Response> req) async {
    final res = await req.timeout(const Duration(seconds: 60));
    if (res.statusCode == 401) {
      await forget();
      onUnauthorised?.call();
      throw Unauthorised();
    }
    return res;
  }

  /// GET/POST a JSON endpoint over whichever link is up.
  Future<dynamic> _json(String kind, String path, [Map<String, dynamic>? body]) async {
    if (solo) return _alone(path);
    if (link.piped) {
      final r = await link.pipe.request(kind, '/api$path', body);
      if (r['status'] == 401) {
        await forget();
        onUnauthorised?.call();
        throw Unauthorised();
      }
      if (r['status'] is int && (r['status'] as int) >= 500) throw Exception('The laptop did not answer.');
      return r['body'];
    }
    final res = await _check(kind == 'get'
        ? _http.get(_u(path), headers: _auth)
        : _http.post(_u(path),
            headers: {..._auth, 'Content-Type': 'application/json'},
            body: jsonEncode(body ?? {})));
    return _decode(res.body);
  }

  /// What the laptop's endpoints would say, from what the phone kept.
  Future<dynamic> _alone(String path) async {
    await Solo.instance.load();
    if (path == '/history') return List.of(Solo.instance.chat);
    if (path == '/reminders') return List.of(Solo.instance.reminders);
    if (path == '/history/clear') await Solo.instance.clear();
    if (path == '/desktop/open') return {'message': '${Solo.instance.laptop}, sir.'};
    return {};
  }

  /// While together: hand over what the phone did alone, and fetch what it needs to do so again.
  Future<void> handOver() async {
    try {
      final setup = await _json('get', '/remote');
      if (setup is Map<String, dynamic> && setup['key'] != null) await Setup.instance.save(setup);
      await Solo.instance.sync((body) => _json('post', '/sync', body));
    } catch (_) {/* an older laptop, or it went away: next time */}
  }

  bool get onWifi => link.mode == LinkMode.wifi;

  /// The phone app the laptop has to offer: version, size, sha256. Null when it cannot say.
  Future<Map<String, dynamic>?> newestApp() async {
    if (!onWifi) return null;
    try {
      final r = await _json('get', '/phone/app');
      return r is Map<String, dynamic> && r['version'] != null && r['size'] is num && r['sha256'] is String ? r : null;
    } catch (_) {
      return null;
    }
  }

  /// The app itself, [size] bytes and not one more; [progress] hears each tenth.
  Future<Uint8List> fetchApp(int size, void Function(int percent) progress) async {
    if (size <= 0 || size > 200 * 1024 * 1024) throw Exception('That is no app.');
    final res = await _http.send(http.Request('GET', _u('/phone/app/file'))..headers.addAll(_auth)).timeout(const Duration(seconds: 20));
    if (res.statusCode != 200) throw Exception('The laptop did not send it (${res.statusCode}).');
    final got = BytesBuilder(copy: false);
    var told = 0;
    await for (final part in res.stream.timeout(const Duration(seconds: 20))) {
      got.add(part);
      if (got.length > size) throw Exception('That is not the file it said.');
      final p = got.length * 100 ~/ size;
      if (p >= told + 10) progress(told = p);
    }
    if (got.length != size) throw Exception('It was cut short.');
    return got.takeBytes();
  }

  /// Can the laptop see the light strip? False when it cannot say.
  Future<bool> stripInRange() async {
    try {
      final r = await _json('get', '/wled');
      return r is Map && r['in_range'] == true;
    } catch (_) {
      return false;
    }
  }

  /// Exchange a pairing code for the token, talking only to [laptop] (whose
  /// certificate fingerprint came with its announcement on this Wi-Fi).
  Future<void> pair(String code, Laptop laptop) async {
    final c = link.client(laptop.fp);
    try {
      final res = await c
          .post(Uri.parse('https://${laptop.host}:${laptop.port}/api/pair'),
              headers: {'Content-Type': 'application/json'},
              body: jsonEncode({'code': code.trim()}))
          .timeout(const Duration(seconds: 20));
      final data = _decode(res.body);
      if (res.statusCode != 200 || data is! Map || data['token'] == null) {
        throw Exception((data is Map ? data['error'] : null) ?? 'Pairing failed (${res.statusCode}).');
      }
      _token = data['token'] as String;
      await _store.write(key: 'token', value: _token);
      await link.pin(laptop.fp);
      await link.remember(laptop);
      link.mode = LinkMode.wifi;
    } finally {
      c.close();
    }
  }

  Future<Map<String, dynamic>> brief() async {
    final b = await _json('get', '/brief');
    return b is Map<String, dynamic> ? b : {};
  }

  /// Pending reminders, or null if the laptop could not be asked (so a failed
  /// fetch can never be mistaken for "no reminders" and cancel real alarms).
  Future<List<dynamic>?> reminders() async {
    try {
      final b = await _json('get', '/reminders');
      if (b is List && !solo) await Solo.instance.keep(due: List.of(b));
      return b is List ? b : null;
    } on Unauthorised {
      rethrow;
    } catch (_) {
      return null;
    }
  }

  Future<List<dynamic>> history() async {
    final b = await _json('get', '/history');
    if (b is List && !solo) await Solo.instance.keep(history: List.of(b));
    return b is List ? b : [];
  }

  Future<void> clearHistory() async {
    await _json('post', '/history/clear');
  }

  /// Which Wi-Fi the laptop is on; remembered for the "different Wi-Fi" note.
  Future<void> refreshNetinfo() async {
    try {
      final b = await _json('get', '/netinfo');
      if (b is Map && link.laptop != null && (b['wifi'] ?? '').toString().isNotEmpty) {
        final l = link.laptop!;
        await link.remember(Laptop(l.host, l.port, l.fp, l.name, b['wifi'].toString()));
      }
    } catch (_) {}
  }

  /// Phone recording -> text, transcribed on the laptop (the same Whisper on
  /// Wi-Fi and Bluetooth). [format] is 'wav' on Wi-Fi, 'm4a' on Bluetooth.
  Future<String> listen(Uint8List audio, {String format = 'wav'}) async {
    // One retry, over whichever link is up by then.
    dynamic data;
    for (var attempt = 0;; attempt++) {
      try {
        data = await _listenOnce(audio, format);
        break;
      } on Unauthorised {
        rethrow;
      } catch (e) {
        if (attempt >= 1) {
          if (!isUnreachable(e) || Setup.instance.groq.isEmpty) rethrow;
          data = await Solo.instance.transcribe(audio, format);
          break;
        }
        await Future.delayed(const Duration(seconds: 3));
      }
    }
    if (data is! Map) throw Exception("The laptop didn't understand the recording.");
    if (data['error'] != null && (data['text'] ?? '').toString().isEmpty) {
      throw Exception(data['error']);
    }
    return (data['text'] ?? '').toString().trim();
  }

  Future<dynamic> _listenOnce(Uint8List audio, String format) async {
    if (solo) return Solo.instance.transcribe(audio, format);
    if (link.piped) {
      final r = await link.pipe.listen(audio, format);
      if (r['status'] == 401) {
        await forget();
        onUnauthorised?.call();
        throw Unauthorised();
      }
      if (r['status'] is int && (r['status'] as int) >= 400) {
        throw Exception('upload failed (${r['status']})');
      }
      return r['body'];
    }
    final req = http.MultipartRequest('POST', _u('/listen'))
      ..headers.addAll(_auth)
      ..files.add(http.MultipartFile.fromBytes('audio', audio, filename: 'speech.$format'));
    final res = await _check(http.Response.fromStream(await _http.send(req)));
    if (res.statusCode >= 400) throw Exception('upload failed (${res.statusCode})');
    return _decode(res.body);
  }

  /// Text -> Jarvis's voice (mp3), synthesised on the laptop: the same voice on
  /// Wi-Fi and Bluetooth.
  Future<Uint8List?> speak(String text) async {
    if (solo) return edgeSpeak(text, voice: Setup.instance.voice);
    if (link.piped) return link.pipe.speak(text);
    final res = await _check(_http.post(_u('/speak'),
        headers: {..._auth, 'Content-Type': 'application/json'},
        body: jsonEncode({'text': text})));
    return res.statusCode == 200 ? res.bodyBytes : null;
  }

  /// "Open on laptop": raise the Jarvis window there, or open one.
  /// How smoothly this phone draws, for the laptop's log. False if it did not arrive.
  Future<bool> perf(String line) async {
    if (_token == null || link.piped || solo) return false;
    try {
      final r = await _json('perf', '/phone/perf', {'line': line});
      return r is Map && r['ok'] == true;
    } catch (_) {
      return false;
    }
  }

  Future<String> openOnLaptop() async {
    final data = await _json('post', '/desktop/open');
    if (data is! Map) return "The laptop didn't answer.";
    return (data['message'] ?? data['error'] ?? "The laptop didn't answer.").toString();
  }

  Uri socketUri() => Uri.parse(
      '${link.base.replaceFirst('https', 'wss')}/ws/chat?token=${Uri.encodeComponent(_token ?? '')}');

  static dynamic _decode(String body) {
    try {
      return jsonDecode(body);
    } catch (_) {
      return {};
    }
  }
}
