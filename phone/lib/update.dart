// "instead of creating a new APK for each version, update it via Wi-Fi"). The connection is the
// laptop's own, checked by its certificate; the file is checked against the laptop's fingerprint of
// it; and Android takes only one signed with the same key.
import 'dart:io';

import 'package:crypto/crypto.dart';
import 'package:flutter/services.dart';
import 'package:path_provider/path_provider.dart';

import 'api.dart';
import 'smooth.dart' show kVersion;

/// Whether version [a] is newer than [b]: "3.10.0" is newer than "3.9.2".
bool newer(String a, String b) {
  List<int>? n(String v) {
    final p = v.split('.').map(int.tryParse).toList();
    return p.length == 3 && !p.contains(null) ? p.cast<int>() : null;
  }

  final x = n(a), y = n(b);
  if (x == null || y == null) return false;
  for (var i = 0; i < 3; i++) {
    if (x[i] != y[i]) return x[i] > y[i];
  }
  return false;
}

final _said = RegExp(
    r"^(?:(?:hey|ok|okay)[ ,]+)?(?:jarvis[ ,.!]+)?(?:(?:can|could|will) you )?(?:please )?(?:(?:update|upgrade) (?:yourself|jarvis|the app|the phone app|this app|your app|the jarvis app)|(?:check for|install|get|is there|are there|any) (?:the |an? |any )?(?:new )?(?:updates?|new version))(?: (?:now|please|jarvis|sir))*[ .!?]*$",
    caseSensitive: false);

bool asksForUpdate(String text) => _said.hasMatch(text.trim());

class Update {
  Update._();
  static final Update instance = Update._();
  static const _channel = MethodChannel('jarvis/phone');
  Map<String, dynamic>? _new;
  bool _busy = false;

  /// The newer version waiting on the laptop, or ''.
  String get version => (_new?['version'] ?? '').toString();

  Future<void> check() async {
    final got = await Api.instance.newestApp();
    if (got != null) _new = newer((got['version'] ?? '').toString(), kVersion) ? got : null;
  }

  /// Fetch and install it. What is returned is said to him; [note] is shown meanwhile.
  Future<String> run(void Function(String) note) async {
    if (_busy) return 'I am already on it, sir.';
    if (!Api.instance.onWifi) return 'I can update when the laptop and the phone are on the same Wi-Fi, sir.';
    _busy = true;
    File? file;
    try {
      await check();
      final n = _new;
      if (n == null) return 'You have the newest version, sir: $kVersion.';
      note('Fetching version $version');
      final bytes = await Api.instance.fetchApp((n['size'] as num).toInt(), (p) => note('Fetching version $version: $p%'));
      if (sha256.convert(bytes).toString() != n['sha256']) return 'The update did not arrive whole, sir, so I left it. Please try again.';
      file = File('${(await getTemporaryDirectory()).path}/jarvis-update.apk');
      await file.writeAsBytes(bytes, flush: true);
      note('Installing. Open Jarvis again when he closes');
      final said = await _channel.invokeMethod<String>('install', {'text': file.path}) ?? '';
      return switch (said) {
        'ok' => 'Updated, sir.',
        'permission' => 'Switch on "Allow from this source" for Jarvis there, sir, then come back and press Update again.',
        'cancelled' => 'Left as it is, sir.',
        'blocked' => 'The phone blocked the update, sir. Nothing has changed.',
        'space' => 'The phone has no room for the update, sir.',
        'busy' => 'I am already on it, sir.',
        _ => "The phone wouldn't install it, sir. Nothing has changed.",
      };
    } catch (_) {
      return "I couldn't fetch the update, sir. Please try again on the laptop's Wi-Fi.";
    } finally {
      _busy = false;
      file?.delete().ignore();
    }
  }
}
